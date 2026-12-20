"""Evaluate short utterances against the Russian FLEURS test TSV."""
from collections import Counter
import csv
import hashlib
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import time
from bench_holdout import peak
from worker import ENGINE, HOME, MODELS

ROOT = HOME/".archive"


def edits(ref,hyp):
    # Minimum edit cost, break ties by fewer deletions.
    row = [(j,0) for j in range(len(hyp)+1)]
    for i,x in enumerate(ref,1):
        prev,row = row,[(i,i)]
        for j,y in enumerate(hyp,1):
            row.append(min((prev[j-1][0]+(x!=y),prev[j-1][1]),
                           (prev[j][0]+1,prev[j][1]+1),(row[-1][0]+1,row[-1][1])))
    return row[-1]


def score(ref,hyp):
    def tokens(s):
        return re.findall(r"\w+",s.casefold().replace("ё","е"))
    a,b = tokens(ref),tokens(hyp)
    w,d = edits(a,b)
    x,y = " ".join(a)," ".join(b)
    def marks(s):
        return Counter((len(tokens(s[:m.start()])),m.group()) for m in re.finditer(r"[.,?!:;]",s))
    p,q = marks(ref),marks(hyp)
    return Counter(words=len(a),errors=w,deleted=d,chars=len(x),cer=edits(x,y)[0],
                   punct=sum(p.values()),pred=sum(q.values()),correct=sum((p&q).values()),
                   empty=int(not b),number_errors=edits(re.findall(r"\d+",ref),re.findall(r"\d+",hyp))[0],digits=len(re.findall(r"\d+",ref)))


def transcript(result):
    if isinstance(result,dict):
        result = next(result[k] for k in ("e2e","rnnt","ctc") if k in result)
    return result.text


def run(name,count,numbers=False):
    assert name in MODELS and count>0
    sys.path.insert(0,str(ENGINE))
    import soundfile as sf
    import torch
    import gigaam
    weights = ROOT if name.endswith("rnnt") else ENGINE.parent/"weights"
    path = weights/(name+".ckpt")
    assert hashlib.md5(path.read_bytes()).hexdigest()==gigaam._MODEL_HASHES[name]
    gigaam._CACHE_DIR = str(weights)
    model = gigaam.load_model(name,device="cuda")
    with (ROOT/"ru20.tsv").open(encoding="utf8") as f:
        refs = {r[1]:r[2] for r in csv.reader(f,delimiter="\t",quoting=csv.QUOTE_NONE)}
    total = Counter()
    seconds = 0
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=ROOT) as folder, tarfile.open(ROOT/"ru20.tar.gz") as tar:
        wav = Path(folder)/"test.wav"
        n = 0
        torch.cuda.reset_peak_memory_stats()
        for entry in tar:
            key = Path(entry.name).name
            if key not in refs or not entry.isfile():
                continue
            data = tar.extractfile(entry).read()
            wav.write_bytes(data)
            if sf.info(wav).duration>29.9:
                continue
            digest.update(data+refs[key].encode())
            n += 1
            if numbers and not re.search(r"\d",refs[key]):
                if n==count:
                    break
                continue
            start = time.perf_counter()
            text = model.transcribe(str(wav))
            torch.cuda.synchronize()
            seconds += time.perf_counter()-start
            total.update(score(refs[key],transcript(text)))
            if numbers:
                print(n,transcript(text),flush=True)
            if n==count:
                break
    assert n==count
    print(name,n,digest.hexdigest(),total,seconds,peak(),torch.cuda.max_memory_allocated()/2**20,flush=True)


if __name__=="__main__":
    run(sys.argv[1],int(sys.argv[2]),"--numbers" in sys.argv)
