"""CPU-only inference, no remote code, no network on startup or lookup."""
from functools import lru_cache

from embedding_models import MODELS, files, verify

DEFAULT = "multilingual-e5-small"


@lru_cache(maxsize=1)
def load(name):
    import onnxruntime as rt
    from tokenizers import Tokenizer
    weights, tokens = files(name)
    for path, _, checksum in (weights,tokens):
        if not path.is_file():
            raise ValueError(f"Модель {name} ещё не установлена")
        verify(path, checksum)
    options = rt.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    session = rt.InferenceSession(str(weights[0]), options, providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(tokens[0]))
    tokenizer.enable_truncation(max_length=512 if name==DEFAULT else 128)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    return session, tokenizer


def encode(name, texts, query=False):
    import numpy as np
    session, tokenizer = load(name)
    prefix = ("query: " if query else "passage: ") if name == DEFAULT else ""
    tokens = tokenizer.encode_batch([prefix+t for t in texts])
    data = {"input_ids":np.array([t.ids for t in tokens], dtype=np.int64),
            "attention_mask":np.array([t.attention_mask for t in tokens],dtype=np.int64),
            "token_type_ids":np.array([t.type_ids for t in tokens],dtype=np.int64)}
    hidden = session.run(None,{field.name:data[field.name] for field in session.get_inputs()})[0]
    mask = data["attention_mask"][:,:,None].astype("float32")
    pooled = (hidden*mask).sum(axis=1)/mask.sum(axis=1)
    norms = np.linalg.norm(pooled,axis=1,keepdims=True)
    if not np.isfinite(norms).all() or (norms == 0).any():
        raise ValueError("Модель вернула некорректные векторы")
    for row in pooled/norms:
        yield row.astype("<f4").tobytes()
