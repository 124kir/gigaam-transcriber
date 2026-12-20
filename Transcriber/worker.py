"""One ASR process at a time. Never load a model in the library process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import diarization

RESOURCE = threading.Lock()

from catalog import connect, save

HOME = Path(__file__).resolve().parent
ENGINE = HOME/".engines"/"323ca6982c2238f9a7dd728e769dce09e1bcb908"
MODELS = ("v2_rnnt","v2_ctc","v3_rnnt","v3_ctc","v3_e2e_rnnt","v3_e2e_ctc","v4_rnnt","v4_ctc")


def recognize(path, model, output, device='auto'):
    if model not in MODELS:
        raise ValueError("Неизвестная модель")
    if not model.startswith("v2") or (ENGINE.is_dir() and (ENGINE.parent/"weights"/(model+".ckpt")).exists()):
        if not ENGINE.is_dir():
            raise RuntimeError("Установите обновление GigaAM")
        sys.path.insert(0,str(ENGINE))
        import gigaam
        gigaam._CACHE_DIR = str(ENGINE.parent/"weights")
        import torch
        target = "cuda" if device!="cpu" and torch.cuda.is_available() else "cpu"
        engine = gigaam.load_model(model,device=target)
        result = engine.transcribe_longform(path)
        from main import longform_rows
        segments = [(a,b,"",text) for a,b,text in longform_rows(result) if text.strip()]
        Path(output).write_text(json.dumps(segments,ensure_ascii=False),encoding="utf8")
        return target
    import main
    from exports import rows
    if device=="cpu":
        main.device = "cpu"
    main.SELECTED_GIGAAM_MODEL = model
    text = main.run_gigaam_simple(path,output+".log",os.getenv("HF_TOKEN",""))
    Path(output).write_text(json.dumps(list(rows(text)),ensure_ascii=False),encoding="utf8")
    return main.device


def with_fallback(path,model,out,device):
    try:
        return recognize(path,model,out,device)
    except RuntimeError as err:
        if device=="cpu" or "out of memory" not in str(err).lower():
            raise
    import gc
    import torch
    if "main" in sys.modules:
        sys.modules["main"].GIGA_MODEL = None
    gc.collect()
    torch.cuda.empty_cache()
    recognize(path,model,out,"cpu")
    return "cpu (CUDA OOM)"


def enqueue(db, ids, model, device="auto", count=0):
    stage = "asr" if model in MODELS else "diar"
    if stage=="diar" and model not in (diarization.LOCAL,diarization.PYANNOTE):
        raise ValueError("Неизвестная модель")
    if model==diarization.PYANNOTE and not os.getenv("HF_TOKEN"):
        raise ValueError(diarization.ACCESS)
    if not 0<=count<=50 or device not in ("auto","cpu"):
        raise ValueError("Некорректные параметры")
    with db:
        for fid in ids:
            if model==diarization.LOCAL and not db.execute(
                "select 1 from segments where file=? and a is not null",(fid,)).fetchone():
                raise ValueError("Для WeSpeaker сначала получите текст с таймкодами")
            cur = db.execute("""insert or ignore into jobs(file,model,state,stage,device,digest,revision)
                select id,?,'queued',?,?,digest,rev from files where id=?""",(model,stage,device,fid))
            if cur.rowcount and count:
                db.execute("insert into prefs values(?,?)",(f"speakers:{cur.lastrowid}",str(count)))


def resume(db,ids):
    with db:
        for jid in ids:
            db.execute("""update or ignore jobs set state='queued',error=null
             where id=? and state in ('interrupted','error','cancelled') and
             exists(select 1 from files where id=jobs.file and digest is jobs.digest and rev=jobs.revision)""",(jid,))


def stable_files(db,previous):
    """Eligible only after two scans with unchanged metadata and no open writer."""
    snapshot = {}
    ready = []
    for fid,path,size,stamp,root,deep,exclude in db.execute("""select id,f.path,size,stamp,root,r.deep,r.exclude from files f join roots r on r.path=f.root
        where rev=0 and state='Новая' and size>0 and root in (select path from roots)
        and not exists(select 1 from jobs where file=f.id)"""):
        relative = Path(path).relative_to(root).parts[:-1]
        if (relative and not deep) or set(relative).intersection(exclude.split(";")):
            continue
        snapshot[fid] = size,stamp
        if previous.get(fid)!=(size,stamp):
            continue
        try:
            if os.name=="nt":
                import ctypes
                api = ctypes.WinDLL("kernel32",use_last_error=True)
                create = api.CreateFileW
                create.restype = ctypes.c_void_p
                handle = create(path,0x80000000,1,None,3,0,None)
                if handle==ctypes.c_void_p(-1).value:
                    continue
                api.CloseHandle(ctypes.c_void_p(handle))
            st = Path(path).stat()
            if (st.st_size,st.st_mtime_ns)==(size,stamp):
                ready.append(fid)
        except OSError:
            continue
    return snapshot,ready


def recover(db):
    with db:
        db.execute("update jobs set state='interrupted' where state='running'")


def process(db,stop,events=None):
    job = db.execute("""select j.id,j.file,j.model,f.path,f.rev,f.size,f.stamp,j.stage,j.device,j.digest,j.revision,f.digest
        from jobs j join files f on f.id=j.file where j.state='queued' order by j.priority desc,j.id limit 1""").fetchone()
    if not job:
        return False
    jid,fid,model,path,rev,size,stamp,stage,device,digest,expected,actual = job
    path = os.path.abspath(path)
    started = time.monotonic()
    with db:
        if not db.execute("update jobs set state='running' where id=? and state='queued'",(jid,)).rowcount:
            return False

    if events is not None:
        events.put(("started",None))

    def check_file():
        if expected is not None and (expected!=rev or digest!=actual):
            raise ValueError("Файл или текст изменился. Создайте новое задание")
        st = Path(path).stat()
        if (st.st_size,st.st_mtime_ns)!=(size,stamp) or not size:
            raise ValueError("Файл изменился или пуст. Повторите сканирование")

    try:
        check_file()
        with tempfile.TemporaryDirectory(dir=HOME/".archive") as tmp:
            out = Path(tmp)/"result.json"
            if stage=="diar":
                count = db.execute("select value from prefs where key=?",(f"speakers:{jid}",)).fetchone()
                intervals = [tuple(r) for r in db.execute("select a,b from segments where file=? order by id",(fid,))]
                (Path(tmp)/"diar.json").write_text(json.dumps(dict(count=int(count[0]) if count else 0,intervals=intervals)))
            with subprocess.Popen([sys.executable,__file__,path,model,device,str(out)],
                                  cwd=tmp,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as child:
                while child.poll() is None:
                    if stop.wait(.25) or db.execute("select state from jobs where id=?",(jid,)).fetchone()[0]!="running":
                        child.terminate()
                        raise InterruptedError("Остановлено")
                if child.returncode:
                    raise RuntimeError(out.with_suffix(".error").read_text(encoding="utf8")
                                       if out.with_suffix(".error").exists() else "Сбой процесса GigaAM")
            result = json.loads(out.read_text(encoding="utf8"))
            engine = (Path(tmp)/"device.txt").read_text(encoding="utf8") if stage=="asr" else model
        check_file()
        with db:
            if not db.execute("update jobs set state='done' where id=? and state='running'",(jid,)).rowcount:
                return True
            if not db.execute("select 1 from files where id=? and digest is ? and rev=?", (fid,actual,rev)).fetchone():
                raise ValueError("Исходник или версия изменились во время обработки")
            if stage=="diar":
                diarization.commit(db,fid,rev,actual,model,result)
            else:
                save(db,fid,result,model,rev)
            db.execute("insert or replace into prefs values(?,?)",(f"engine:{jid}",engine))
            db.execute("update jobs set elapsed=? where id=?",(time.monotonic()-started,jid))
    except Exception as exc:
        with db:
            db.execute("update jobs set state=?,error=? where id=? and state='running'",
                       ("interrupted" if stop.is_set() else "error",str(exc),jid))
    return True


def run(database,stop,paused,events):
    db = connect(database)
    try:
        while not stop.wait(.4):
            with RESOURCE:
                if not stop.is_set() and not paused.is_set() and process(db,stop,events):
                    events.put(("changed",None))
    finally:
        db.close()


if __name__=="__main__":
    try:
        path,model,device,out = sys.argv[1:]
        if model in MODELS:
            actual = with_fallback(path,model,out,device)
            Path("device.txt").write_text(actual,encoding="utf8")
        else:
            result = diarization.run(path,model,device,json.loads(Path("diar.json").read_text()))
            Path(out).write_text(json.dumps(result),encoding="utf8")
    except Exception as exc:
        msg = type(exc).__name__ + ". Проверьте модель, память и доступ к весам."
        if model==diarization.PYANNOTE:
            msg = type(exc).__name__+". "+diarization.ACCESS
        elif model==diarization.LOCAL:
            msg = type(exc).__name__+". Проверьте WeSpeaker, FFmpeg и метки реплик длиной от 0,35 с"
        elif "HF_TOKEN" in str(exc):
            msg = "Для v2 требуется HF_TOKEN и доступ к pyannote"
        Path(sys.argv[-1]).with_suffix(".error").write_text(msg,encoding="utf8")
        sys.exit(1)
