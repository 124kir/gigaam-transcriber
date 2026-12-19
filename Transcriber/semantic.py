"""Optional local embeddings. Invalidate by segment identity and model digest."""
from array import array
import math
import heapq
from assistant import api, models


def encoder(name):
    if name not in models():
        raise ValueError("Нужна установленная локальная embedding-модель Ollama")
    digest = next(m["digest"] for m in api("tags")["models"] if m["name"]==name)
    return name+"@"+digest


def embed(name,texts):
    response = api("embed",{"model":name,"input":texts,"truncate":False,"keep_alive":"30s"})
    vectors = response["embeddings"]
    if len(vectors)!=len(texts):
        raise ValueError("Неполный ответ модели")
    for vector in vectors:
        norm = math.sqrt(sum(x*x for x in vector))
        if not math.isfinite(norm) or norm<=0:
            raise ValueError("Некорректный вектор")
        yield array("f",(x/norm for x in vector)).tobytes()


def build(db,name):
    key = encoder(name)
    db.execute("""create table if not exists vectors(
        segment integer references segments(id) on delete cascade,
        model text, data blob, primary key(segment,model))""")
    while True:
        batch = db.execute("""select id,body from segments s where not exists
            (select 1 from vectors v where v.segment=s.id and v.model=?) limit 16""",(key,)).fetchall()
        if not batch:
            break
        vectors = list(embed(name,[r[1] for r in batch]))
        with db:
            db.executemany("""insert or ignore into vectors select id,?,? from segments where id=?""",
                           [(key,v,r[0]) for v,r in zip(vectors,batch)])
    return "Смысловой индекс готов"


def hybrid(db,query,hits,name,limit):
    import numpy as np
    key = encoder(name)
    if not db.execute("select 1 from sqlite_master where name='vectors'").fetchone():
        raise ValueError("Сначала постройте смысловой индекс")
    vector = np.frombuffer(next(embed(name,[query])),dtype="float32")
    def scores():
        for sid,blob in db.execute("select segment,data from vectors where model=?",(key,)):
            yield float(vector @ np.frombuffer(blob,dtype="float32")),sid
    nearest = heapq.nlargest(limit,scores())
    if not nearest:
        raise ValueError("Нет индекса для этой версии модели")
    rank = {h["id"]:1/(60+i) for i,h in enumerate(hits)}
    for i,(_,sid) in enumerate(nearest):
        rank[sid] = rank.get(sid,0)+1/(60+i)
    result = []
    for sid in sorted(rank,key=rank.get,reverse=True)[:limit]:
        row = db.execute("select s.*,title from segments s join files f on f.id=s.file where s.id=?",(sid,)).fetchone()
        if row:
            result.append(row)
    return result
