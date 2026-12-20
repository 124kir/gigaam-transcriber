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


def test_overlaps_short_and_untimed():
    from diarization import assign
    items=[(0,.1,"","Да"),(.1,2,"","оба"),(2,3,"Ирина","имя"),(None,None,"","нет")]
    turns=[(0,2,"SPEAKER_00"),(.1,3,"SPEAKER_01")]
    assert [r[2] for r in assign(items,turns)]==["SPEAKER_00","","Ирина",""]
    assert [r[3] for r in assign(items,turns)]==[r[3] for r in items]


def test_retry_diar_only(tmp_path,monkeypatch):
    import worker,diarization
    monkeypatch.delenv("HF_TOKEN",raising=False)
    db=catalog.connect(tmp_path/"data")
    with db:
        db.execute("insert into files(id,path,digest) values(1,'example','d')")
        catalog.save(db,1,[(0,1,"","Правка")],"edit",0)
        db.execute("insert into jobs(file,state) values(1,'done')")
    with pytest.raises(ValueError,match="HF_TOKEN"):
        worker.enqueue(db,[1],diarization.PYANNOTE)
    worker.enqueue(db,[1],diarization.LOCAL,count=2)
    with db:
        db.execute("update jobs set state='running' where stage='diar'")
    worker.recover(db)
    worker.resume(db,[1,2])
    assert [tuple(r) for r in db.execute("select stage,state from jobs order by id")]==[("asr","done"),("diar","queued")]
    with db:
        diarization.commit(db,1,1,"d",diarization.LOCAL,[(0,.9,"SPEAKER_00")])
    assert catalog.current(db,1)==[(0,1,"SPEAKER_00","Правка")]
    db.close()


def test_complete_analysis_and_review(tmp_path,monkeypatch):
    import assistant as ai
    from register import records
    import json
    db=catalog.connect(tmp_path/"ai")
    with db:
        db.execute("insert into files(id,title) values(1,'Демо')")
        catalog.save(db,1,[(0,1,"","Задача"),(1,2,"","Факт")],"test",0)
    monkeypatch.setattr(ai,"models",lambda:["demo"])
    monkeypatch.setattr(ai,"extract",lambda model,task,sources:
        [dict(kind="Поручение",id=1,quote="Задача",owner="",due="")] if 1 in sources else [])
    result=ai.analyze(db,"demo","обзор",1)
    assert result[1][-2:]==("Без классификации","Факт")
    key=next(records(db))[0]
    with db:
        db.execute("insert into prefs values(?,?)",(key,json.dumps(["Важное","","","Готово",""])))
    monkeypatch.setattr(ai,"extract",lambda *a:[])
    ai.analyze(db,"demo","новый",1)
    assert db.execute("select count(*) from analyses").fetchone()[0]==2
    assert next(records(db))[3][3]=="Готово"
    with db:
        catalog.save(db,1,[(0,2,"","Изменённый текст")],"edit",1)
    assert next(records(db))[2] is None
    with pytest.raises(ValueError):
        ai.verified(db,[{"id":1,"quote":"Задача"}],{1:{}})
    db.close()


def test_stale_query_and_phrase(tmp_path):
    from lookup import lookup
    db=catalog.connect(tmp_path/"search")
    with db:
        db.execute("insert into files(id,title) values(1,'Демо')")
        catalog.save(db,1,[(1,2,"","Привет мир")],"fixture",0)
    assert lookup(db,'"Привет мир"',False,"not-installed")[0][1]==1
    db.close()


def test_paging_filter_eta(tmp_path):
    import browse
    db=catalog.connect(tmp_path/"paged")
    try:
        with db:
            db.executemany("insert into files(id,title,duration,size,stamp,state,root,tags) values(?,?,60,100,0,'Новая','дом','важно')",
                           [(i,f"Тест {i}") for i in range(1,151)])
            catalog.save(db,1,[(0,1,"Елена","Текст")],"test",0)
            db.execute("insert into jobs(file,state,elapsed,model) values(1,'done',12,'v4_ctc')")
            db.execute("insert into jobs(file,state,model) values(2,'queued','v4_ctc')")
        assert len(browse.page(db,{},"Тест","title",1)[0])==50
        assert browse.page(db,{"Спикер":"лена","Папка":"ДОМ","Тег":"важно","Минут от":"1"},"","stamp desc",0)[0][0]["id"]==1
        assert len(browse.page(db,{"Статус":"очереди"},"","duration",0)[0])==1
        ordered = browse.page(db,{},"","state",0)[0]
        assert ordered[0]["id"]==2
        assert not any(row["copies"] for row in ordered)
        with db:
            db.execute("update files set digest='shared' where id in (1,2)")
        assert browse.page(db,{},"","state",0)[0][0]["copies"]==2
        assert "00:00:12" in browse.statistics(db)
        with pytest.raises(ValueError):
            browse.page(db,{},"","invalid",0)
    finally:
        db.close()


def test_oom_cpu_fallback(monkeypatch):
    import worker
    calls=[]
    def recognize(path,model,out,device):
        calls.append(device)
        if device=="auto":
            raise RuntimeError("CUDA out of memory")
    from unittest.mock import Mock
    monkeypatch.setitem(sys.modules,"torch",Mock())
    monkeypatch.setattr(worker,"recognize",recognize)
    assert worker.with_fallback("a","v4_ctc","out","auto")=="cpu (CUDA OOM)"
    assert calls==["auto","cpu"]
