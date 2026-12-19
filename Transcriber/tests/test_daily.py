from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import pytest
import catalog
from migration import preview, relocate


def test_preview_versions_and_remap(tmp_path):
    root = tmp_path/"старый"
    root.mkdir()
    audio = root/"Встреча.mp3"
    audio.write_bytes(b"corrupt")
    for n,text in enumerate(["Первый","Первый","Последний"]):
        folder = root/f"gigaam_Встреча_2026-12-19_00-00-0{n}"
        folder.mkdir()
        (folder/"Встреча_transcript.txt").write_text(text,encoding="utf8")
    db = catalog.connect(tmp_path/"data")
    try:
        assert preview(db,root)[0][-1]=="Версий: 2"
        assert not db.execute("select 1 from files").fetchone()
        with db:
            db.execute("insert into roots values(?,1,'')",(str(root),))
        catalog.scan(db,root)
        catalog.scan(db,root)
        assert db.execute("select count(*) from versions").fetchone()[0]==2
        assert catalog.current(db,1)[0][-1]=="Последний"
        assert db.execute("select probe_error from files").fetchone()[0]
        dest = tmp_path/"новый"
        root.rename(dest)
        assert relocate(db,root,dest)==1
        (dest/audio.name).write_bytes(b"wrong")
        with pytest.raises(ValueError):
            relocate(db,root,dest,True)
        assert db.execute("select path from files").fetchone()[0]==str(audio)
    finally:
        db.close()


def test_upgrade_backup(tmp_path):
    path = tmp_path/"v1.db"
    db = sqlite3.connect(path)
    db.executescript("""create table files(id integer primary key,digest,rev);
        create table jobs(id integer primary key,file integer);
        create table prefs(key,value);
        insert into files values(1,'abc',3);
        pragma user_version=1;""")
    db.close()
    db = catalog.connect(path)
    assert db.execute("pragma user_version").fetchone()[0]==2
    assert db.execute("select digest from files").fetchone()[0]=="abc"
    db.close()
    old = sqlite3.connect(next(tmp_path.glob("*.bak")))
    assert old.execute("pragma user_version").fetchone()[0]==1
    old.close()


def test_abrupt_exit_keeps_committed_stage(tmp_path):
    path = tmp_path/"crash.db"
    code = """import os,sys,catalog
db=catalog.connect(sys.argv[1])
with db:
 db.execute("insert into files(id) values(1)")
 catalog.save(db,1,[(0,1,'','Готово')],'asr',0)
 db.execute("insert into jobs(file,state) values(1,'done')")
 db.execute("insert into jobs(file,state,stage) values(1,'running','diar')")
db.execute("delete from segments")
os._exit(17)"""
    result = subprocess.run([sys.executable,"-c",code,str(path)],cwd=Path(__file__).resolve().parents[1],timeout=30)
    assert result.returncode==17
    import worker
    db=catalog.connect(path)
    worker.recover(db)
    assert catalog.current(db,1)[0][-1]=="Готово"
    assert [r[0] for r in db.execute("select state from jobs order by id")]==["done","interrupted"]
    db.close()
