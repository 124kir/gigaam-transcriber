"""Controlled two-voice montage. Not natural conversation."""
import csv
import io
import tarfile
import tempfile
from pathlib import Path
import diarization
from bench_quality import ROOT


def montage():
    import soundfile as sf
    import numpy as np
    with (ROOT/"ru20.tsv").open(encoding="utf8") as f:
        labels = {r[1]:r[-1] for r in csv.reader(f,delimiter="\t",quoting=csv.QUOTE_NONE)}
    voices = {}
    with tarfile.open(ROOT/"ru20.tar.gz") as tar:
        for entry in tar:
            key = Path(entry.name).name
            if key in labels and labels[key] not in voices:
                data,sr = sf.read(io.BytesIO(tar.extractfile(entry).read()))
                if sr==16000 and len(data)>9*sr:
                    voices[labels[key]] = data
            if len(voices)==2:
                break
    a,b = voices.values()
    mix = np.zeros(17*sr)
    refs = []
    for i,(start,length) in enumerate([(0,3),(3,3),(6,2),(8,2),(10,.25),(10.25,.6),(11,3),(13,3)]):
        offset = [1,1,4,4,6,6,6,6][i]
        signal = (a,b)[i%2][offset*sr:offset*sr+round(length*sr)]
        mix[round(start*sr):round(start*sr)+len(signal)] += signal*.45
        refs.append((start,start+length,i%2))
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        wav = Path(folder)/"mix.wav"
        sf.write(wav,mix,sr)
        intervals = [(a,b) for a,b,_ in refs[:6]]+[(11,16)]
        for count in (0,2):
            print(count,diarization.local(wav,intervals,count),flush=True)


if __name__=="__main__":
    montage()
