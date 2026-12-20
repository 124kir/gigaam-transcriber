"""Optional local embeddings. Invalidate by segment identity and model digest."""
from array import array
import math
import heapq
from assistant import api, models
from embedding_models import MODELS
from local_vectors import encode


def encoder(name):
    if name in MODELS:
        return name+"@"+MODELS[name][0]+":mean-v1"
    if name not in models():
        raise ValueError("Нужна установленная локальная embedding-модель Ollama")
    digest = next(m["digest"] for m in api("tags")["models"] if m["name"]==name)
    return name+"@"+digest


def embed(name,texts):
    if name in MODELS:
        yield from encode(name,texts)
        return
    response = api("embed",{"model":name,"input":texts,"truncate":False,"keep_alive":"30s"})
    vectors = response["embeddings"]
    if len(vectors)!=len(texts):
        raise ValueError("Неполный ответ модели")
    for vector in vectors:
        norm = math.sqrt(sum(x*x for x in vector))
        if not math.isfinite(norm) or norm<=0:
            raise ValueError("Некорректный вектор")
        yield array("f",(x/norm for x in vector)).tobytes()


def build(db,name,stop=None,progress=None):
    key = encoder(name)
    db.execute("""create table if not exists vectors(
        segment integer references segments(id) on delete cascade,
        model text, data blob, primary key(segment,model))""")
    cursor = indexed = 0
    while True:
        if stop and stop.is_set():
            raise InterruptedError("Индексация остановлена")
        batch = db.execute("""select id,body from segments s where s.id>? and not exists
            (select 1 from vectors v where v.segment=s.id and v.model=?) order by s.id limit 16""",(cursor,key)).fetchall()
        if not batch:
            break
        cursor = batch[-1][0]
        indexed += len(batch)
        if progress:
            progress(f"Индексация · {indexed} реплик")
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
    encoded = encode(name,[query],query=True) if name in MODELS else embed(name,[query])
    vector = np.frombuffer(next(encoded),dtype="<f4")
    def scores():
        cursor = db.execute("select segment,data from vectors where model=?",(key,))
        while batch := cursor.fetchmany(1024):
            matrix = np.frombuffer(b"".join(row[1] for row in batch),dtype="<f4").reshape(len(batch),-1)
            if matrix.shape[1]!=vector.size:
                raise ValueError("Размерность индекса изменилась")
            values = np.einsum("ij,j->i",matrix,vector)
            for i in np.argsort(values)[-limit:]:
                yield float(values[i]),batch[i][0]
    nearest = heapq.nlargest(limit,scores())
    if not nearest:
        raise ValueError("Нет индекса для этой версии модели")
    rank = {h["id"]:1/(8+i) for i,h in enumerate(hits)}
    for i,(_,sid) in enumerate(nearest):
        rank[sid] = rank.get(sid,0)+1.4/(8+i)
    result = []
    for sid in sorted(rank,key=rank.get,reverse=True)[:limit]:
        row = db.execute("select s.*,title from segments s join files f on f.id=s.file where s.id=?",(sid,)).fetchone()
        if row:
            result.append(row)
    return result
