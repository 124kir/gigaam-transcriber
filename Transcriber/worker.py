"""One ASR process at a time. Never load a model in the library process."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

RESOURCE = threading.Lock()

from catalog import connect, save

HOME = Path(__file__).resolve().parent
ENGINE = HOME/".engines"/"323ca6982c2238f9a7dd728e769dce09e1bcb908"
MODELS = ("v2_rnnt","v2_ctc","v3_rnnt","v3_ctc","v3_e2e_rnnt","v3_e2e_ctc","v4_rnnt","v4_ctc")


def recognize(path, model, output):
    if model not in MODELS:
        raise ValueError("Неизвестная модель")
    if not model.startswith("v2"):
        if not ENGINE.is_dir():
            raise RuntimeError("Установите обновление GigaAM")
        sys.path.insert(0,str(ENGINE))
        import gigaam
        gigaam._CACHE_DIR = str(ENGINE.parent/"weights")
    import main
    from exports import rows
    main.SELECTED_GIGAAM_MODEL = model
    text = main.run_gigaam_simple(path,output+".log",os.getenv("HF_TOKEN",""))
    Path(output).write_text(json.dumps(list(rows(text)),ensure_ascii=False),encoding="utf8")


def enqueue(db, ids, model):
    if model not in MODELS:
        raise ValueError("Неизвестная модель")
    with db:
        db.executemany("insert or ignore into jobs(file,model,state) values(?,?,'queued')",
                       [(fid,model) for fid in ids])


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
    job = db.execute("""select j.id,j.file,j.model,f.path,f.rev,f.size,f.stamp
        from jobs j join files f on f.id=j.file where j.state='queued' order by j.id limit 1""").fetchone()
    if not job:
        return False
    jid,fid,model,path,rev,size,stamp = job
    with db:
        if not db.execute("update jobs set state='running' where id=? and state='queued'",(jid,)).rowcount:
            return False

    if events is not None:
        events.put(("started",None))

    def check_file():
        st = Path(path).stat()
        if (st.st_size,st.st_mtime_ns)!=(size,stamp) or not size:
            raise ValueError("Файл изменился или пуст. Повторите сканирование")

    try:
        check_file()
        with tempfile.TemporaryDirectory(dir=HOME/".archive") as tmp:
            out = Path(tmp)/"result.json"
            with subprocess.Popen([sys.executable,__file__,path,model,str(out)],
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
        check_file()
        with db:
            if not db.execute("update jobs set state='done' where id=? and state='running'",(jid,)).rowcount:
                return True
            save(db,fid,result,model,rev)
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
        recognize(*sys.argv[1:])
    except Exception as exc:
        msg = type(exc).__name__ + ". Проверьте модель, память и доступ к весам."
        if "HF_TOKEN" in str(exc):
            msg = "Для v2 требуется HF_TOKEN и доступ к pyannote"
        Path(sys.argv[-1]).with_suffix(".error").write_text(msg,encoding="utf8")
        sys.exit(1)
