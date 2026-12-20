"""Local catalog. Each worker owns a connection."""
from collections import Counter
import subprocess
import math
from migration import upgrade, digest as fingerprint
import json
import os
import re
import sqlite3
from pathlib import Path
from zipfile import BadZipFile
from exports import rows

MEDIA = set(".wav .mp3 .ogg .opus .m4a .aac .flac .wma .amr .aiff .mp4 .mov .avi .mkv .webm .m4b".split())


def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys=on")
    version = db.execute("pragma user_version").fetchone()[0]
    if version > 2:
        raise ValueError("Нужна новая версия приложения")
    if not version:
        db.execute("pragma journal_mode=wal")
        db.executescript("""
        begin;
        create table roots(path text primary key, deep integer, exclude text);
        create table files(id integer primary key,path text unique,root text,size integer,
            stamp integer,digest text,title text,state text,tags text default '',
            notes text default '',star integer default 0,pos real default 0,
            summary text default '',rev integer default 0);
        create index hashes on files(digest);
        create table versions(file integer references files,rev integer,source text,
            data text,created text default current_timestamp,primary key(file,rev));
        create table segments(id integer primary key autoincrement,file integer references files,
            a real,b real,speaker text,body text,rev integer,source text);
        create index by_file on segments(file);
        create virtual table words using fts5(content);
        create trigger erase after delete on segments begin
            delete from words where rowid=old.id;
        end;
        create trigger index_text after insert on segments begin
            insert into words(rowid,content) values(new.id,replace(replace(new.speaker||' '||new.body,'ё','е'),'Ё','Е'));
        end;
        create table marks(id integer primary key,file integer references files,pos real,label text);
        create table jobs(id integer primary key,file integer references files,model text,
            state text,error text,created text default current_timestamp);
        create unique index active on jobs(file) where state in ('queued','running');
        create table prefs(key text primary key,value text);
        pragma user_version=1;
        commit;
        """)
    if version < 2:
        upgrade(db,version)
    return db


def backup(db, path):
    with open(path, "xb"):
        pass
    dest = sqlite3.connect(path)
    try:
        db.backup(dest)
        if dest.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("Повреждение базы")
    finally:
        dest.close()


def current(db, fid):
    return [tuple(r) for r in db.execute(
        "select a,b,speaker,body from segments where file=? order by id", (fid,))]


def validate_items(items):
    if not items:
        raise ValueError("Нет текста")
    for a,b,s,t in items:
        if not isinstance(t,str) or not t.strip() or not isinstance(s,str):
            raise ValueError("Некорректная реплика")
        if (a,b) != (None,None) and not (isinstance(a,(float,int)) and isinstance(b,(float,int))
                                        and 0 <= a < b < float("inf")):
            raise ValueError("Проверьте границы сегмента")


def save(db, fid, items, source, expected):
    """Caller owns the transaction. Reject late recognition results."""
    validate_items(items)
    state = "Готово" if all(a is not None for a,_,_,_ in items) else "Без меток"
    if source=="Правка":
        previous = db.execute("select state from files where id=?",(fid,)).fetchone()
        if previous and previous[0] in ("Изменён","Недоступен","Проверить"):
            state = previous[0]
    if not db.execute("""update files set rev=rev+1,state=?,summary=''
                       where id=? and rev=?""", (state,fid,expected)).rowcount:
        raise ValueError("Версия изменилась, откройте запись заново")
    rev = expected + 1
    db.execute("insert into versions(file,rev,source,data) values(?,?,?,?)",
               (fid,rev,source,json.dumps(items,ensure_ascii=False)))
    db.execute("delete from segments where file=?", (fid,))
    db.executemany("insert into segments(file,a,b,speaker,body,rev,source) values(?,?,?,?,?,?,?)",
                   ((fid,*item,rev,source) for item in items))


def search(db, query, limit=200, morph=False, any_word=False):
    from lookup import expression
    query = query.casefold().replace("ё","е")
    tokens = re.findall(r"\w+", query)
    if any_word and not query.startswith('"'):
        ignored = set("кто кому как когда чем что какие какая какой где почему зачем при или нужно можно было они были будет это нам нам надо".split())
        tokens = [t for t in tokens if len(t)>2 and t not in ignored or t.isdigit()] or tokens
    if not tokens:
        return []
    match = '"'+' '.join(tokens)+'"' if query.startswith('"') else expression(tokens,morph,any_word)
    return db.execute("""select file,a,b,speaker,body,s.id,f.title from words
        join segments s on s.id=words.rowid join files f on f.id=s.file
        where words match ? order by rank limit ?""",(match,limit)).fetchall()


def seconds(value):
    h,m,s = value.replace(",",".").split(":")
    return int(h)*3600 + int(m)*60 + float(s)


def read_result(path):
    if path.suffix == ".docx":
        from docx import Document
        from docx.opc.exceptions import PackageNotFoundError
        from lxml.etree import XMLSyntaxError
        lines = []
        try:
            document = Document(path)
        except (PackageNotFoundError,XMLSyntaxError) as exc:
            raise ValueError("Повреждён DOCX") from exc
        for p in document.paragraphs:
            if p.text == "Краткая сводка":
                break
            if p.text not in ("Транскрипт аудио","Текст транскрипта"):
                lines.append(p.text)
        text = "\n".join(lines)
    else:
        text = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".json":
        result = []
        for item in json.loads(text)["transcript"]:
            speaker,_,body = item["text"].partition(" ")
            if not speaker.startswith("SPEAKER_"):
                speaker,body = item.get("speaker",""),item["text"]
            result.append((item.get("start"),item.get("end"),speaker,body))
    elif path.suffix in (".srt",".vtt"):
        result = []
        for block in re.split(r"\n\s*\n",text.strip()):
            if "-->" in block:
                start,stamp,body = block.partition("-->")
                end,_,content = body.strip().partition("\n")
                result.append((seconds(start.splitlines()[-1].strip()),
                               seconds(end.split()[0]),"",content.strip()))
    else:
        text = re.sub(r"\[([\d:,]+) --> ([\d:,]+)\]",
                      lambda m:f"[{seconds(m[1])}-{seconds(m[2])}]",text)
        return list(rows(text))
    # Legacy exporter manufactured these intervals. Prefer losing precision.
    if all((a,b)==(3*i,3*i+3) for i,(a,b,_,_) in enumerate(result)):
        return [(None,None,s,t) for a,b,s,t in result]
    return result


def import_old(db, fid, path, folders):
    name = path.stem.strip(" ._") or "audio"
    pattern = re.compile(re.escape("gigaam_"+name+"_")+r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$")
    unique = {}
    for folder in sorted((p for p in folders if pattern.fullmatch(p.name))):
        base = folder/(name+"_transcript")
        for ext in (".json",".txt",".srt",".vtt",".docx","_raw.txt"):
            src = Path(str(base)+ext)
            if not src.is_file():
                continue
            try:
                items = read_result(src)
                summary = folder/(name+"_summary.txt")
                try:
                    brief = summary.read_text(encoding="utf-8-sig") if summary.is_file() else ""
                except (OSError,UnicodeError):
                    brief = ""
                validate_items(items)
                key = json.dumps(items,ensure_ascii=False)
                unique.pop(key,None)
                unique[key] = (src,items,brief)
            except (BadZipFile,OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
                continue
            break
    for rev,(src,items,brief) in enumerate(unique.values()):
        save(db,fid,items,str(src),rev)
        if brief:
            db.execute("insert into analyses(file,rev,payload) values(?,?,?)",
                       (fid,rev+1,json.dumps({"summary":brief,"source":str(src),"items":[]},ensure_ascii=False)))
        db.execute("update files set summary=? where id=?",(brief,fid))
        if not any(a is not None for a,*_ in items):
            db.execute("update files set state='Без меток' where id=?",(fid,))


def duration(path):
    try:
        proc = subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file,pipe",
            "-select_streams","a:0","-show_entries","stream=index:format=duration",
            "-of","json",str(path)],capture_output=True,timeout=20,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        data = json.loads(proc.stdout)
        value = float(data["format"]["duration"])
        if proc.returncode or not data["streams"] or not math.isfinite(value) or value<=0:
            raise ValueError()
        return value,None
    except FileNotFoundError:
        return None,"Не найден ffprobe"
    except (OSError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired):
        return None,"Не удалось прочитать аудиодорожку"


def scan(db, root, deep=True, exclude="", probe=True, progress=None, stop=None):
    def fail(error):
        raise error
    seen = set()
    if not Path(root).is_dir():
        with db:
            db.execute("update files set state='Недоступен' where root=?",(str(root),))
        raise OSError(f"Недоступна папка {root}")
    for parent,dirs,names in os.walk(root,onerror=fail):
        directory = Path(parent)
        folders = [directory/d for d in dirs if d.startswith("gigaam_")]
        dirs[:] = [d for d in dirs if deep and d not in exclude.split(";") and
                   not d.startswith("gigaam_") and d != ".archive"]
        media = [directory/n for n in names if Path(n).suffix.lower() in MEDIA]
        stems = Counter(p.stem.casefold() for p in media)
        for path in media:
            if stop and stop.is_set():
                raise InterruptedError("Сканирование остановлено")
            key = str(path)
            seen.add(key)
            if progress and (len(seen)==1 or len(seen)%10==0):
                progress(f"Проверка аудиофайлов · {len(seen)}")
            st = path.stat()
            meta = st.st_size,st.st_mtime_ns
            old = db.execute("select * from files where path=?",(key,)).fetchone()
            unchanged = old and meta==(old["size"],old["stamp"])
            need_probe = probe and (not unchanged or (old["duration"] is None and not old["probe_error"]))
            info = duration(path) if need_probe else None
            if unchanged and not need_probe and old["rev"] and old["state"]!="Недоступен":
                continue
            if old and meta == (old["size"],old["stamp"]):
                digest = old["digest"]
            else:
                digest = fingerprint(path)
                after = path.stat()
                if meta != (after.st_size,after.st_mtime_ns):
                    continue
            with db:
                if not old:
                    fid = db.execute("""insert into files(path,root,size,stamp,digest,title,state)
                        values(?,?,?,?,?,?,'Новая')""",(key,str(root),*meta,digest,path.stem)).lastrowid
                else:
                    fid = old["id"]
                    state = old["state"]
                    if old["digest"] != digest:
                        state = "Изменён" if old["rev"] else "Новая"
                    elif state=="Недоступен":
                        state = "Проверить" if old["rev"] else "Новая"
                    db.execute("update files set size=?,stamp=?,digest=?,state=? where id=?",
                               (*meta,digest,state,fid))
                if info:
                    db.execute("update files set duration=?,probe_error=? where id=?",(*info,fid))
                if not old or not old["rev"]:
                    if stems[path.stem.casefold()]==1:
                        import_old(db,fid,path,folders)
                    elif any(f.name.startswith("gigaam_"+path.stem+"_") for f in folders):
                        db.execute("update files set state='Неоднозначно' where id=?",(fid,))
    with db:
        db.executemany("update files set state='Недоступен' where path=?",
                       [(r[0],) for r in db.execute("select path from files where root=?",(str(root),))
                        if r[0] not in seen and not Path(r[0]).exists()])
