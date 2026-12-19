"""Opt-in synthetic benchmark, no user DB."""
from time import perf_counter
from statistics import median
import tempfile
from pathlib import Path
import catalog as c

with tempfile.TemporaryDirectory(dir=".") as tmp:
    db = c.connect(Path(tmp)/"benchmark.db")
    start = perf_counter()
    with db:
        for i in range(2000):
            fid = db.execute("insert into files(path,title) values(?,?)",(str(i),str(i))).lastrowid
            c.save(db,fid,[(j,j+.5,"Иван",f"обсудим сроки проекта номер {i} пункт {j}") for j in range(50)],"test",0)
    print("index seconds",round(perf_counter()-start,2))
    for q in ["1500",'"сроки проекта"', "неизвестно"]:
        samples = []
        for _ in range(10):
            start = perf_counter()
            hits = c.search(db,q)
            samples.append(round((perf_counter()-start)*1000,2))
        print(q,len(hits),median(samples),max(samples))
    db.close()
