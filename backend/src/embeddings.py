"""Embedding backends.

`auto` (default) tries sentence-transformers (all-MiniLM-L6-v2). If it is not installed or the model
cannot be downloaded (for example, offline demo laptop), it falls back to a deterministic hashing
encoder so retrieval, grading and plagiarism checks still run. The active encoder name is stored in
the syllabus index so the index is rebuilt automatically if the encoder changes.
"""
import logging
import os
import threading
import zlib
from typing import Callable, Optional, Sequence
from pathlib import Path

from src.paths import MODELS_DIR

import numpy as np

from src.textutils import content_terms

logger = logging.getLogger(__name__)
MINILM_NAME = "sentence-transformers/all-MiniLM-L6-v2"


def _normalize(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim != 2:
        raise ValueError("The embedding model returned an invalid vector shape.")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


class Encoder:
    name = "base"
    min_similarity = 0.2
    paraphrase_threshold = 0.6

    def encode(self, texts: Sequence[str]) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError


class HashingEncoder(Encoder):
    """Signed feature hashing over stemmed unigrams + bigrams. No downloads, fully deterministic."""

    name = "hashing-1024-v1"
    min_similarity = 0.06
    paraphrase_threshold = 0.28

    def __init__(self, dimensions: int = 1024):
        self.dimensions = dimensions

    def _vector(self, text: str) -> np.ndarray:
        vector = np.zeros(self.dimensions, dtype=np.float32)
        terms = content_terms(text)
        features = [(term, 1.0) for term in terms] + [
            (f"{a}_{b}", 0.6) for a, b in zip(terms, terms[1:])
        ]
        for feature, weight in features:
            digest = zlib.crc32(feature.encode("utf-8"))
            sign = 1.0 if (digest >> 31) & 1 else -1.0
            vector[digest % self.dimensions] += sign * weight
        return vector

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if not len(texts):
            return np.zeros((0, self.dimensions), dtype=np.float32)
        return _normalize(np.stack([self._vector(text) for text in texts]))


class SentenceTransformerEncoder(Encoder):
    min_similarity = 0.2
    paraphrase_threshold = 0.55

    def __init__(self, model_name: str = MINILM_NAME):
        from sentence_transformers import SentenceTransformer  # lazy: heavy import

        self.name = model_name
        local_path = MODELS_DIR / "minilm"
        if model_name == MINILM_NAME and (local_path / "config.json").is_file():
            self._model = SentenceTransformer(str(local_path), device="cpu", local_files_only=True)
        else:
            self._model = SentenceTransformer(model_name, device="cpu")

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if not len(texts):
            return np.zeros((0, 384), dtype=np.float32)
        return _normalize(
            self._model.encode(
                list(texts),
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
                batch_size=16,
            )
        )


class CallableEncoder(Encoder):
    """Wrap a plain function (used by tests and notebooks)."""

    min_similarity = 0.1
    paraphrase_threshold = 0.5

    def __init__(self, function: Callable, name: Optional[str] = None):
        self._function = function
        self.name = name or f"callable:{getattr(function, '__name__', 'fn')}"

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if not len(texts):
            return np.zeros((0, 1), dtype=np.float32)
        return _normalize(np.asarray(self._function(list(texts)), dtype=np.float32))


def as_encoder(value) -> Encoder:
    if isinstance(value, Encoder):
        return value
    if callable(value):
        return CallableEncoder(value)
    raise TypeError("encoder must be an Encoder or a callable")


_ENCODER: Optional[Encoder] = None
_LOCK = threading.Lock()


def get_encoder() -> Encoder:
    global _ENCODER
    if _ENCODER is not None:
        return _ENCODER
    with _LOCK:
        if _ENCODER is not None:
            return _ENCODER
        choice = os.getenv("EMBEDDING_BACKEND", "auto").lower()
        if choice == "hash":
            _ENCODER = HashingEncoder()
        else:
            try:
                _ENCODER = SentenceTransformerEncoder()
                logger.info("Using sentence-transformers embeddings (%s).", _ENCODER.name)
            except Exception as error:  # ImportError, offline, etc.
                if choice == "minilm":
                    raise RuntimeError(f"EMBEDDING_BACKEND=minilm but the model could not be loaded: {error}") from error
                logger.warning(
                    "Sentence-transformers unavailable (%s). Falling back to the offline hashing encoder.",
                    error,
                )
                _ENCODER = HashingEncoder()
        return _ENCODER


def reset_encoder_for_tests(encoder: Optional[Encoder] = None) -> None:
    global _ENCODER
    _ENCODER = encoder
