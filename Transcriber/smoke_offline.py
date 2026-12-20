"""Prepared-cache smoke in a separate interpreter. No network via Python sockets."""
import os
import socket
import tempfile
from pathlib import Path
import worker


def offline(*args,**kwargs):
    raise AssertionError("Unexpected network access")


def run():
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    socket.socket.connect = offline
    socket.create_connection = offline
    import json
    from local_vectors import encode, DEFAULT
    assert len(next(encode(DEFAULT,["пример"])))==384*4
    print("E5 OK",flush=True)
    with tempfile.TemporaryDirectory(dir=worker.HOME/".archive") as folder:
        out = Path(folder)/"result.json"
        audio = worker.HOME/".archive"/"example.wav"
        assert worker.recognize(str(audio),"v4_ctc",str(out),"cpu")=="cpu"
        rows = json.loads(out.read_text("utf8"))
        assert any("лукоморья" in r[-1].casefold() for r in rows)
        print("ASR OK",len(rows),flush=True)


if __name__=="__main__":
    run()
