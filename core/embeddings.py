import threading

import numpy as np

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
ENABLED = True

_model = None
_failed = False
_lock = threading.Lock()


def _get_model():
    global _model, _failed
    if not ENABLED or _failed:
        return None
    with _lock:
        if _model is None and not _failed:
            try:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer(MODEL_NAME)
            except Exception as e:
                print(f"[embeddings] unavailable, using keyword matching only: {e}")
                _failed = True
    return _model


def embed(texts: list[str]):
    model = _get_model()
    if model is None:
        return None
    return model.encode(texts, normalize_embeddings=True).astype(np.float32)


def to_blob(vec) -> bytes:
    return vec.astype(np.float32).tobytes()


def from_blob(blob: bytes):
    return np.frombuffer(blob, dtype=np.float32)
