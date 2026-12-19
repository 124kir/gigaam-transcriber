"""Pinned ONNX weights. Downloads only on explicit CLI invocation."""
from pathlib import Path
import hashlib
import tempfile

ROOT = Path(__file__).resolve().parent / ".engines" / "semantic"
MODELS = {
    "multilingual-e5-small": (
        "761b726dd34fb83930e26aab4e9ac3899aa1fa78",
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
    "paraphrase-multilingual-MiniLM-L12-v2": (
        "2c4055b12046f11709e9df2c122e59ffbdc2f900",
        "66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc",
        "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",
    ),
}


def files(name):
    rev, weights, tokens = MODELS[name]
    folder = ROOT / rev
    return [(folder / "model_quantized.onnx", "onnx/model_quantized.onnx", weights),
            (folder / "tokenizer.json", "tokenizer.json", tokens)]


def verify(path, expected):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024**2), b""):
            digest.update(part)
    if digest.hexdigest() != expected:
        raise ValueError(f"Ошибка проверки SHA-256 файла {path.name}")


def install(name):
    import subprocess
    for target, remote, sha in files(name):
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            verify(target, sha)
            continue
        url = f"https://huggingface.co/Xenova/{name}/resolve/{MODELS[name][0]}/{remote}"
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            part = Path(tmp) / target.name
            subprocess.run(["curl.exe", "--proto", "=https", "-fsSL", "--retry", "2",
                            "--max-time", "600", "-o", str(part), url], check=True)
            verify(part, sha)
            part.rename(target)
        print(name, target.name, target.stat().st_size, flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("name", choices=MODELS)
    install(parser.parse_args().name)
