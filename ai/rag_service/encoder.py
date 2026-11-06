"""Query encoders for the search runtime (contracts §5-A). CPU BGE-M3 at a pinned revision.

- ``QueryEncoder`` is the interface the search runtime depends on: ``spec`` (an ``EmbeddingSpec``),
  ``encode_query(text)`` and ``encode_texts(texts)`` (used by the compatibility probe, ``compat.py``).
- ``BgeM3QueryEncoder`` wraps the existing ``rag_step1.embedding.BgeM3`` on **CPU** with an immutable 40-character
  revision (default ``PINNED_REVISION``). ``EmbeddingSpec`` and the ``model_tag`` rule are reused unchanged.
- Every output is checked (shape, finite, L2-normalized). Any model failure raises ``EncoderError``; no guessed
  or partial vector is ever returned. Invalid input (blank text) raises ``ValueError``.

This module does not decide whether the encoder may serve a stored corpus: that is ``compat.check_compatibility``.
"""

from collections.abc import Callable, Sequence
import re
from typing import Protocol

import numpy as np

from rag_step1.embedding import DIMENSION, PINNED_REVISION, EmbeddingSpec, validate_vectors

NORM_TOLERANCE = 1e-3  # normalize_embeddings=True output; a larger deviation means a wrong pipeline


class EncoderError(RuntimeError):
    """The encoder could not produce a valid vector. Callers fail closed (search unavailable)."""


class QueryEncoder(Protocol):
    spec: EmbeddingSpec

    def encode_query(self, text: str) -> np.ndarray: ...

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray: ...


def checked_vectors(vectors, count: int, dimension: int = DIMENSION) -> np.ndarray:
    """(count, dimension) finite, non-zero, L2-normalized float32 rows, or ``EncoderError``."""
    try:
        array = validate_vectors(vectors, count) if dimension == DIMENSION else np.asarray(vectors, dtype=np.float32)
    except (ValueError, TypeError) as exc:
        raise EncoderError(f"Invalid encoder output: {exc}") from exc
    if array.shape != (count, dimension) or not np.isfinite(array).all():
        raise EncoderError(f"Invalid encoder output shape {array.shape}; expected {(count, dimension)}")
    norms = np.linalg.norm(array, axis=1)
    if count and not np.allclose(norms, 1.0, atol=NORM_TOLERANCE):
        raise EncoderError("Encoder output is not L2-normalized")
    return array


def _texts(texts: Sequence[str]) -> list[str]:
    texts = list(texts)
    if not texts or any(not isinstance(t, str) or not t.strip() for t in texts):
        raise ValueError("Texts to encode must be non-blank strings")
    return texts


class BgeM3QueryEncoder:
    """BGE-M3 dense query encoder on CPU. ``model_factory`` is injectable for tests (default: ``BgeM3``)."""

    def __init__(self, revision: str = PINNED_REVISION, cache_folder: str | None = None, *,
                 model_factory: Callable | None = None):
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Use an immutable 40-character Hugging Face commit SHA as the revision")
        if model_factory is None:
            from rag_step1.embedding import BgeM3  # imports torch / sentence-transformers lazily
            model_factory = BgeM3
        try:
            self._model = model_factory(revision, "cpu", cache_folder=cache_folder)
        except Exception as exc:
            raise EncoderError(f"BGE-M3 could not be loaded: {type(exc).__name__}: {exc}") from exc
        spec = getattr(self._model, "spec", None)
        if not isinstance(spec, EmbeddingSpec):
            raise EncoderError("Loaded model has no EmbeddingSpec")
        if spec.device != "cpu" or spec.revision != revision:
            raise EncoderError(f"Loaded model is {spec.device}@{spec.revision}; expected cpu@{revision}")
        self.spec = spec

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray:
        texts = _texts(texts)
        try:
            vectors = self._model.encode(texts)
        except Exception as exc:  # includes over-long input: never truncate silently, never guess
            raise EncoderError(f"BGE-M3 encode failed: {type(exc).__name__}: {exc}") from exc
        return checked_vectors(vectors, len(texts), self.spec.dimension)

    def encode_query(self, text: str) -> np.ndarray:
        return self.encode_texts([text])[0]
