"""Opt-in CUDA series on temporary copies only."""
import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from bench_holdout import peak
from bench_recordings import probe, ENGINE, HOME
from catalog import connect, fingerprint, save, search


def run(n):
    source = Path(json.loads((HOME/"gigaam_config.json").read_text("utf8"))["files"][0]).parent
    with ThreadPoolExecutor(4) as pool:
        data = sorted(pool.map(probe, source.glob("*.mp3")))
    assert 2 <= n <= len(data) and data[0][0] > 0
    print(len(data), sum(t for t,_ in data), flush=True)
    sys.path.insert(0,str(ENGINE))
    start = time.perf_counter()
    import torch
    import gigaam
    from main import longform_rows
    gigaam._CACHE_DIR = str(ENGINE.parent/"weights")
    model = gigaam.load_model("v4_ctc",device="cuda")
    print("startup", time.perf_counter()-start,flush=True)
    db = connect(":memory:")
    with tempfile.TemporaryDirectory(dir=HOME/".archive") as tmp:
        path = Path(tmp)/"copy.mp3"
        for i in range(n):
            duration, original = data[round(i*(len(data)-1)/(n-1))]
            before = fingerprint(original)
            shutil.copyfile(original,path)
            assert fingerprint(path)==before
            torch.cuda.reset_peak_memory_stats()
            start = time.perf_counter()
            rows = [(a,b,"",s) for a,b,s in longform_rows(model.transcribe_longform(str(path))) if s.strip()]
            torch.cuda.synchronize()
            elapsed = time.perf_counter()-start
            assert fingerprint(original)==before==fingerprint(path)
            if rows:
                with db:
                    db.execute("insert into files(id,title) values(?,?)",(i,str(i)))
                    save(db,i,rows,"test",0)
                assert any(h["file"]==i for h in search(db,rows[0][-1],limit=-1))
            print(i,round(duration,2),round(elapsed,3),len(rows),
                  round(torch.cuda.memory_allocated()/2**20),round(torch.cuda.max_memory_allocated()/2**20),
                  round(torch.cuda.memory_reserved()/2**20),peak(),flush=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--copies",type=int,required=True)
    run(parser.parse_args().copies)
