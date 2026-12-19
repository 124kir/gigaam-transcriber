"""Non-destructive previews, catalog upgrade and verified root changes."""
from pathlib import Path
import hashlib
import sqlite3
import time


def upgrade(db, previous):
    if previous == 1:
        path = db.execute("pragma database_list").fetchone()[2]
        if path:
            from catalog import backup
            backup(db, path + f".v1-{time.time_ns()}.bak")
    try:
        db.executescript("""
        begin immediate;
        alter table files add column duration real;
        alter table files add column probe_error text;
        alter table jobs add column priority integer not null default 0;
        alter table jobs add column stage text not null default 'asr';
        alter table jobs add column elapsed real;
        alter table jobs add column device text not null default 'auto';
        alter table jobs add column digest text;
        alter table jobs add column revision integer;
        update jobs set digest=(select digest from files where id=jobs.file),
                        revision=(select rev from files where id=jobs.file);
        create index job_history on jobs(file,id);
        create table turns(file integer references files,digest text,model text,
                           start real,end real,speaker text);
        create index turn_source on turns(file,digest);
        create table analyses(id integer primary key,file integer,rev integer,
                               payload text,created text default current_timestamp);
        insert into analyses(file,rev,payload)
            select f.id,f.rev,p.value from files f join prefs p on p.key='analysis:'||f.id;
        pragma user_version=2;
        commit;
        """)
    except Exception:
        db.rollback()
        raise


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def preview(db, root):
    import catalog
    trial = sqlite3.connect(":memory:")
    trial.row_factory = sqlite3.Row
    try:
        db.backup(trial)
        before = {r[0]:r[1] for r in trial.execute("select id,rev from files")}
        catalog.scan(trial,root,probe=False)
        return [(Path(r["path"]).name,r["state"],
                 "Дубликат" if r["copies"]>1 else "",
                 "Сохранить версию" if before.get(r["id"]) else
                 f"Версий: {r['rev']}" if r["rev"] else "Только карточка")
                for r in trial.execute("""select * from (select id,path,root,state,rev,
                    count(*) over(partition by digest) copies from files) where root=?""",(str(root),))]
    finally:
        trial.close()


def relocate(db, old, new, apply=False):
    old,new = Path(old),Path(new)
    if not new.is_dir() or old==new:
        raise ValueError("Укажите другой доступный корень")
    if db.execute("select 1 from roots where path=?",(str(new),)).fetchone():
        raise ValueError("Эта папка уже добавлена")
    records = db.execute("select id,path,digest from files where root=?",(str(old),)).fetchall()
    changes = []
    for fid,path,expected in records:
        target = new / Path(path).relative_to(old)
        if not target.resolve().is_relative_to(new.resolve()) or not target.is_file():
            raise ValueError(f"Файл отсутствует в новом корне: {target.name}")
        st = target.stat()
        if not expected or digest(target)!=expected or target.stat().st_mtime_ns!=st.st_mtime_ns:
            raise ValueError(f"Содержимое отличается: {target.name}")
        changes.append((str(target),str(new),st.st_mtime_ns,fid,path,expected))
    if apply:
        with db:
            db.execute("begin immediate")
            if db.execute("""select 1 from jobs join files on file=files.id
                where root=? and jobs.state in ('queued','running')""",(str(old),)).fetchone():
                raise ValueError("Сначала завершите очередь этой папки")
            if db.execute("select count(*) from files where root=?",(str(old),)).fetchone()[0]!=len(records):
                raise ValueError("Состав папки изменился")
            for change in changes:
                if not db.execute("""update files set path=?,root=?,stamp=?,
                        state=case when state='Недоступен' then
                        case when rev=0 then 'Новая' else 'Проверить' end else state end
                        where id=? and path=? and digest=?""",change).rowcount:
                    raise ValueError("Запись изменилась во время переноса")
            if not db.execute("update roots set path=? where path=?",(str(new),str(old))).rowcount:
                raise ValueError("Корень уже удалён из наблюдения")
    return len(changes)
