import json
import pytest
import assistant
import catalog
import timeline
from bench_quality import score


def sample():
    db = catalog.connect(":memory:")
    with db:
        for i in range(1,4):
            db.execute("insert into files(id,title,path,tags) values(?,?,?,?)",
                       (i,str(i),f"projects/a/{i}.mp3","ремонт, Дом"))
            catalog.save(db,i,[(j,j+1,"Иван",f"Договор {i} срок {j}") for j in range(85)],"fixture",0)
        db.executemany("insert into prefs values(?,?)",[("recorded:1","2025-03-01"),("recorded:2","2024-12-10")])
    return db


def test_timeline():
    db = sample()
    rows = timeline.sources(db,"договор",folder="projects/a",speaker="иван",tag="дом")
    assert len(rows)==255 and rows[0]["file"]==2 and rows[-1]["file"]==3
    assert len(timeline.sources(db,end="2024-12-10"))==85
    assert not timeline.sources(db,folder="projects/ab")
    assert not timeline.sources(db,tag="до")
    with pytest.raises(ValueError):
        timeline.sources(db,start="2024-02-31")
    with pytest.raises(ValueError):
        timeline.sources(db,start="2025-02-01",end="2024-01-01")


def test_review_second_pass_and_scope(monkeypatch):
    db = sample()
    monkeypatch.setattr(assistant,"models",lambda:["demo"])
    def extract(model,task,sources):
        return [dict(id=i,kind="Факт",quote=t.split(" | ")[-1],owner="",due="")
                for i,t in sources.items() if i%2 or task.startswith("Перепроверь")]
    monkeypatch.setattr(assistant,"extract",extract)
    report = []
    hits = assistant.analyze(db,"demo","Договор",scope={"start":"2025-01-01"},report=report)
    assert len(hits)==85 and hits[-1][:2]==(1,84)
    assert "записей 1" in report[0]
    assert json.loads(db.execute("select payload from analyses").fetchone()[0])["summary"]==report[0]
    assert len(assistant.analyze(db,"demo","Договор"))<=20


def test_asr_metrics():
    row = score("Ёлка, дом!", "елка!")
    assert row["words"]==2 and row["deleted"]==row["errors"]==1
    assert row["correct"]==0 and row["punct"]==2
    assert score("Число 12.","число 12.")["correct"]==1


def test_dual_output():
    from types import SimpleNamespace
    from bench_quality import transcript
    plain = SimpleNamespace(text="слово")
    assert transcript(plain)=="слово"
    assert transcript({"ctc":plain,"e2e":SimpleNamespace(text="Слово.")})=="Слово."
