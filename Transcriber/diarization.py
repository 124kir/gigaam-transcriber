"""Independent speaker turns. No identity matching and no splitting text by guesswork."""
import json
import math
import os
from pathlib import Path
import subprocess

WEIGHTS = Path(__file__).resolve().parent/".engines"/"wespeaker.onnx"
SHA = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
REV = "f0c48c298fd835726c27956a5d617bad7115627e"
PYANNOTE = "pyannote/speaker-diarization-3.1"
LOCAL = "WeSpeaker ResNet34"
ACCESS = ("Нужен HF_TOKEN. Примите условия huggingface.co/pyannote/segmentation-3.0 "
          "и huggingface.co/pyannote/speaker-diarization-3.1, создайте токен чтения "
          "и задайте HF_TOKEN в переменных среды Windows. Перезапустите библиотеку.")


def install():
    from embedding_models import verify
    import tempfile
    if WEIGHTS.exists():
        verify(WEIGHTS,SHA)
        return
    WEIGHTS.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WEIGHTS.parent) as tmp:
        path = Path(tmp)/"speaker.onnx"
        subprocess.run(["curl.exe","--proto","=https","-fsSL","--max-time","300","-o",str(path),
            f"https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/{REV}/voxceleb_resnet34_LM.onnx"],check=True)
        verify(path,SHA)
        path.rename(WEIGHTS)


def assign(items,turns):
    """Preserve human labels. Keep overlaps separately, never invent a speaker in gaps."""
    import re
    result = []
    for a,b,old,text in items:
        if a is None or old and not re.fullmatch(r"SPEAKER_\d+",old):
            result.append((a,b,old,text))
            continue
        scores = {}
        for start,end,label in turns:
            if start>=b:
                break
            overlap = min(b,end)-max(a,start)
            if overlap>0:
                scores[label] = scores.get(label,0)+overlap
        ranked = sorted(scores,key=scores.get,reverse=True)
        label = ranked[0] if ranked and (len(ranked)==1 or scores[ranked[0]]>scores[ranked[1]]) else ""
        result.append((a,b,label,text))
    return result


def commit(db,fid,rev,digest,model,turns):
    from catalog import current, save
    if not turns or not all(isinstance(s,str) and s and 0<=a<b<math.inf for a,b,s in turns):
        raise ValueError("Нет корректных интервалов речи")
    turns = sorted(turns)
    items = current(db,fid)
    updated = assign(items,turns)
    if items!=updated:
        save(db,fid,updated,"Диаризация · "+model,rev)
    elif not db.execute("select 1 from files where id=? and rev=?",(fid,rev)).fetchone():
        raise ValueError("Текст изменился, повторите диаризацию")
    db.execute("delete from turns where file=? and digest=?",(fid,digest))
    db.executemany("insert into turns values(?,?,?,?,?,?)",[(fid,digest,model,*r) for r in turns])


def local(wav,intervals,count):
    import numpy as np
    import torch
    from torchaudio.compliance.kaldi import fbank
    import onnxruntime as rt
    from scipy.cluster.hierarchy import linkage,fcluster,cut_tree
    from embedding_models import verify
    verify(WEIGHTS,SHA)
    torch.set_num_threads(2)
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 3
    session = rt.InferenceSession(str(WEIGHTS),opts,providers=["CPUExecutionProvider"])
    spans,vectors = [],[]
    import wave
    with wave.open(str(wav),"rb") as stream:
        for a,b in intervals:
            if a is None or b-a<.35 or round(a*16000)>=stream.getnframes():
                continue
            stream.setpos(round(a*16000))
            signal = np.frombuffer(stream.readframes(round((b-a)*16000)),dtype="<i2")
            if len(signal)<5600:
                continue
            feats = fbank(torch.tensor(signal.astype("float32")).view(1,-1),num_mel_bins=80,
                          sample_frequency=16000,window_type="hamming",dither=0)
            feats -= feats.mean(dim=0)
            vec = session.run(None,{session.get_inputs()[0].name:feats.unsqueeze(0).numpy()})[0].reshape(-1)
            if np.isfinite(vec).all() and np.linalg.norm(vec)>0:
                spans.append((a,b))
                vectors.append(vec)
    if not spans:
        raise ValueError("Нет размеченных реплик длиной от 0,35 с")
    if len(spans)>12000:
        raise ValueError("Для этой длины используйте pyannote")
    labels = [0]*len(spans)
    if len(spans)>1:
        train = [i for i,(a,b) in enumerate(spans) if b-a>=1.5]
        if len(train)<max(count,2):
            train = list(range(len(spans)))
        matrix = np.stack(vectors)
        matrix /= np.linalg.norm(matrix,axis=1,keepdims=True)
        tree = linkage(matrix[train],method="average",metric="cosine")
        labels = (cut_tree(tree,n_clusters=min(count,len(spans))).ravel()
                  if count else fcluster(tree,.65,criterion="distance"))
        core = dict(zip(train,labels))
        centers = {label:matrix[[i for i in train if core[i]==label]].mean(axis=0)
                   for label in set(labels)}
        centers = {label:v/max(np.linalg.norm(v),1e-8) for label,v in centers.items()}
        labels = [core[i] if i in core else max(centers,key=lambda k:float(matrix[i]@centers[k]))
                  for i in range(len(spans))]
    ids = {}
    return [(a,b,f"SPEAKER_{ids.setdefault(int(i),len(ids)):02}") for (a,b),i in zip(spans,labels)]


def run(path,model,device,request):
    count = request["count"]
    wav = Path("input.wav")
    subprocess.run(["ffmpeg","-v","error","-nostdin","-protocol_whitelist","file,pipe","-i",path,
                    "-vn","-ac","1","-ar","16000","-c:a","pcm_s16le",str(wav)],
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
    if model==LOCAL:
        return local(wav,request["intervals"],count)
    if model!=PYANNOTE or not os.environ.get("HF_TOKEN"):
        raise ValueError(ACCESS)
    import torch
    from pyannote.audio import Pipeline
    pipeline = Pipeline.from_pretrained(PYANNOTE,use_auth_token=os.environ["HF_TOKEN"])
    if pipeline is None:
        raise ValueError(ACCESS)
    if device!="cpu" and torch.cuda.is_available():
        pipeline.to(torch.device("cuda"))
    kwargs = {"num_speakers":count} if count else {}
    output = pipeline(str(wav),**kwargs)
    return [(s.start,s.end,label) for s,_,label in output.itertracks(yield_label=True)]
