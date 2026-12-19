import json
from types import SimpleNamespace
import pytest
import catalog as c
from exports import export_srt, export_json, export_vtt, format_srt_time, rows
from main import timed


@pytest.fixture
def db(tmp_path):
    connection = c.connect(tmp_path/"data.db")
    yield connection
    connection.close()


def test_import_versions(tmp_path,db):
    audio = tmp_path/"Встреча №1.mp3"
    audio.write_bytes(b"abc")
    folder = tmp_path/"gigaam_Встреча №1_2026-01-02_10-10-10"
    folder.mkdir()
    (folder/"Встреча №1_transcript.json").write_text("bad")
    (folder/"Встреча №1_transcript.txt").write_text("SPEAKER_01 [3.1-9s] Ёлка",encoding="utf8")
    c.scan(db,tmp_path)
    c.scan(db,tmp_path)
    assert len(c.search(db,"елка"))==1
    assert c.current(db,1)==[(3.1,9,"SPEAKER_01","Ёлка")]
    with db:
        c.save(db,1,[(None,None,"Я","Ветер")],"edit",1)
    with pytest.raises(ValueError),db:
        c.save(db,1,[(None,None,"","abc")],"late",1)
    assert not c.search(db,"Ёлка") and len(c.search(db,"ветер"))==1
    assert db.execute("select count(*) from versions").fetchone()[0]==2
    audio.write_bytes(b"abcd")
    c.scan(db,tmp_path)
    assert db.execute("select state from files").fetchone()[0]=="Изменён"
    c.backup(db,tmp_path/"copy")
    copy = c.connect(tmp_path/"copy")
    assert c.current(copy,1)==c.current(db,1)
    copy.close()


@pytest.mark.parametrize("export",[export_srt,export_vtt])
def test_no_guesses(tmp_path,export):
    path = tmp_path/"out"
    assert not export("[1-2] текст\nдругое",path)
    assert not path.exists()
    assert export_json("слова",path)
    assert json.loads(path.read_text(encoding="utf8"))["transcript"][0]["start"] is None


def test_formats():
    assert format_srt_time(3599.9999)=="01:00:00,000"
    old = [{"transcription":"да","boundaries":[2.222,5]}]
    new = SimpleNamespace(segments=[SimpleNamespace(text="да",start=2.222,end=5)])
    assert timed(old)==timed(new)=="[2.222-5.000s] да"
    assert list(rows("текст"))==[(None,None,"","текст")]


@pytest.mark.parametrize("ext",[".vtt",".srt"])
def test_legacy(tmp_path,ext):
    file = tmp_path/("a"+ext)
    file.write_text("1\n00:00:00,000 --> 00:00:03,000\nabc",encoding="utf8")
    assert c.read_result(file)==[(None,None,"","abc")]


def test_duplicates(tmp_path,db):
    for name in ("a.wav","b.mp4"):
        (tmp_path/name).write_bytes(b"abc")
    c.scan(db,tmp_path)
    assert db.execute("select count(distinct digest),count(*) from files").fetchone()[:]==(1,2)


def test_queue(tmp_path,db):
    import worker
    (tmp_path/"a.mp3").write_bytes(b"abc")
    c.scan(db,tmp_path)
    worker.enqueue(db,[1,1],"v4_ctc")
    assert db.execute("select count(*) from jobs").fetchone()[0]==1
    db.execute("update jobs set state='running'")
    worker.recover(db)
    assert db.execute("select state from jobs").fetchone()[0]=="interrupted"
    result = SimpleNamespace(segments=[SimpleNamespace(text="да",start=1,end=2)])
    assert timed({"e2e":result}) == "[1.000-2.000s] да"


def test_sync():
    from player import active
    items=[(None,None,"","a"),(0,1,"","b"),(1,2,"","c")]
    assert active(items,0)==1
    assert active(items,1)==2
    assert active(items,2) is None


def test_lookup(tmp_path,db):
    from lookup import lookup
    (tmp_path/"a.mp3").write_bytes(b"abc")
    c.scan(db,tmp_path)
    with db:
        c.save(db,1,[(1,2,"Нина","Сроки отчёта")],"test",0)
        db.execute("insert into marks(file,pos,label) values(1,2,'Метка')")
    assert lookup(db,'"сроки отчета"',False)[0][1]==1
    assert lookup(db,"метка",False)[0][1]==2
    assert not lookup(db,"нет",False)
    assert c.search(db,"Нина сроки")


def test_reject_invented():
    from assistant import validate
    item=dict(id=1,kind="Поручение",owner="Пётр",due="май",quote="сдать отчёт")
    assert validate({"items":[item]},{1:"Нужно сдать отчёт"})[0]["owner"]==""
    for sources in ({2:"сдать отчёт"},{1:"другое"}):
        with pytest.raises(ValueError):
            validate({"items":[item]},sources)


def test_vectors_removed_on_edit(tmp_path,db,monkeypatch):
    import semantic
    from array import array
    monkeypatch.setattr(semantic,"encoder",lambda n:n)
    monkeypatch.setattr(semantic,"embed",lambda n,ts:[array("f",[1,0]).tobytes() for t in ts])
    (tmp_path/"a.mp3").write_bytes(b"abc")
    c.scan(db,tmp_path)
    with db:
        c.save(db,1,[(1,2,"","Первый")],"test",0)
    semantic.build(db,"demo")
    semantic.build(db,"demo")
    assert db.execute("select count(*) from vectors").fetchone()[0]==1
    with db:
        c.save(db,1,[(1,2,"","Второй")],"edit",1)
    assert db.execute("select count(*) from vectors").fetchone()[0]==0


def test_stability(db,tmp_path):
    import worker
    p=tmp_path/"аудио.mp3"
    p.write_bytes(b"abc")
    with db:
        db.execute("insert into roots values(?,1,'')",(str(tmp_path),))
    c.scan(db,tmp_path)
    snapshot,ready=worker.stable_files(db,{})
    assert not ready
    p.write_bytes(b"more")
    assert not worker.stable_files(db,snapshot)[1]
    c.scan(db,tmp_path)
    snapshot,ready=worker.stable_files(db,snapshot)
    assert not ready
    assert worker.stable_files(db,snapshot)[1]==[1]


def test_safe_csv(tmp_path):
    from register import export_table
    out = tmp_path/"итог.csv"
    export_table(out,["Поле"],[[" =SUM(A1)"],["+cmd"],["текст"]])
    assert out.read_text(encoding="utf-8-sig").splitlines()==["Поле","' =SUM(A1)","'+cmd","текст"]


def test_rebuild_restore(tmp_path,db):
    from maintenance import restore,rebuild
    (tmp_path/"a.wav").write_bytes(b"abc")
    c.scan(db,tmp_path)
    with db:
        c.save(db,1,[(0,1,"","Ёжик")],"test",0)
        db.execute("delete from words")
    assert not c.search(db,"ежик")
    rebuild(db)
    assert c.search(db,"ежик")
    dest = tmp_path/"резерв.db"
    restore(tmp_path/"data.db",dest)
    with pytest.raises(FileExistsError):
        restore(tmp_path/"data.db",dest)
    copy = c.connect(dest)
    assert c.search(copy,"ежик")
    copy.close()


def test_exclusion_and_offline(tmp_path,db):
    root = tmp_path/"диск"
    sub = root/"копии"
    sub.mkdir(parents=True)
    file = sub/"a.wav"
    file.write_bytes(b"abc")
    c.scan(db,root,exclude="копии")
    assert db.execute("select count(*) from files").fetchone()[0]==0
    c.scan(db,root)
    c.scan(db,root,False)
    assert db.execute("select state from files").fetchone()[0]=="Новая"
    root.rename(tmp_path/"переезд")
    with pytest.raises(OSError):
        c.scan(db,root)
    assert db.execute("select state from files").fetchone()[0]=="Недоступен"


def test_model_without_embed(monkeypatch):
    import assistant
    from unittest.mock import Mock
    connection=Mock()
    connection.getresponse.return_value.status=501
    monkeypatch.setattr(assistant.http.client,"HTTPConnection",lambda *a,**kw:connection)
    with pytest.raises(ValueError,match="embedding"):
        assistant.api("embed",{"model":"test"})
    connection.close.assert_called_once()
