"""Opt-in local test. No paths or transcript text in the report."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from worker import HOME, ENGINE


def probe(path):
    try:
        proc = subprocess.run(["ffprobe","-v","quiet","-show_entries","format=duration",
                               "-of","csv=p=0",str(path)],capture_output=True,timeout=12)
        return float(proc.stdout),path
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return 0,path


def benchmark(root,device):
    import ctypes
    class Memory(ctypes.Structure):
        _fields_ = [("cb",ctypes.c_ulong),("faults",ctypes.c_ulong),
                    ("peak",ctypes.c_size_t),("ws",ctypes.c_size_t),
                    ("rest",ctypes.c_size_t*8)]
    def ram():
        info = Memory()
        assert ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(info),ctypes.sizeof(info))
        return round(info.peak/2**20,1)
    with ThreadPoolExecutor(4) as pool:
        data = sorted((t,p) for t,p in pool.map(probe,root.glob("*.mp3")) if t>0)
    print("available",len(data),"max",data[-1][0],flush=True)
    sys.path.insert(0,str(ENGINE))
    import torch
    import gigaam
    weights = ENGINE.parent/"weights"
    assert all((weights/(m+".ckpt")).exists() for m in ["vad","v4_ctc"])
    gigaam._CACHE_DIR = str(weights)
    begin = time.monotonic()
    model = gigaam.load_model("v4_ctc",device=device)
    print("load",round(time.monotonic()-begin,2),flush=True)
    with tempfile.TemporaryDirectory(dir=HOME/".archive") as tmp:
        os.chdir(tmp)
        try:
            used=set()
            for length in ([60] if device=="cpu" else [60,600,1800,3600,data[-1][0]]):
                t,p = min(data,key=lambda r:abs(r[0]-length))
                if p in used or abs(t-length)>length*.25:
                    continue
                used.add(p)
                copy = Path(tmp)/"test.mp3"
                shutil.copyfile(p,copy)
                if device=="cuda":
                    torch.cuda.reset_peak_memory_stats()
                start = time.monotonic()
                result = model.transcribe_longform(str(copy))
                segments = next(iter(result.values())).segments if isinstance(result,dict) else result.segments
                elapsed = time.monotonic()-start
                assert all(0<=s.start<s.end<=t+.25 for s in segments)
                print("duration seconds RTF segments peakRAM_MiB peakVRAM_MiB",round(t,1),
                      round(elapsed,2),round(elapsed/t,4),len(segments),ram(),
                      round(torch.cuda.max_memory_allocated()/2**20,1) if device=="cuda" else 0,flush=True)
        finally:
            os.chdir(HOME)


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("device", choices=["cpu","cuda"])
    parser.add_argument("--configured-recordings",action="store_true",required=True)
    args = parser.parse_args()
    folder = Path(json.loads((HOME/"gigaam_config.json").read_text(encoding="utf8"))["files"][0]).parent
    benchmark(folder,args.device)
