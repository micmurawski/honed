"""Text to vectors, on this computer. No text is sent anywhere."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any

import numpy as np

MODEL = "sentence-transformers/paraphrase-mpnet-base-v2"  # Global CoT's own default
Embedder = Callable[[list[str]], np.ndarray]


@lru_cache(maxsize=2)
def _model(name: str) -> Any:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as e:
        raise ImportError("this method needs the local text model: pip install 'honed[representations]'") from e
    return SentenceTransformer(name, device="cpu")


def embed(texts: list[str], model: str = MODEL) -> np.ndarray:
    """Unit-length vectors. Repeated texts are embedded once."""
    unique = list(dict.fromkeys(texts))
    vectors = _model(model).encode(unique, normalize_embeddings=True, show_progress_bar=False)
    at = {t: i for i, t in enumerate(unique)}
    return np.asarray(vectors, np.float32)[[at[t] for t in texts]]
