"""[FAKE — tests only] Deterministic stand-in for ``QueryEncoder``. Never use it to serve searches.

It returns the vectors it was given **without** checking them, so tests can feed wrong shapes, NaN, unnormalized
or rotated vectors into the compatibility check (``compat.check_compatibility``) and see it fail closed.
"""

from collections.abc import Callable, Mapping, Sequence

import numpy as np

from rag_step1.embedding import EmbeddingSpec


class FakeQueryEncoder:
    """``vectors``: text -> vector, or a function of the text. ``error``: raised on every encode call."""

    is_fake = True  # marker for the later runtime wiring STEP, which must refuse an encoder that has it

    def __init__(self, spec: EmbeddingSpec, vectors: Mapping[str, Sequence[float]] | Callable[[str], Sequence[float]],
                 error: BaseException | None = None):
        self.spec = spec
        self._vectors = vectors
        self.error = error
        self.calls: list[list[str]] = []

    def _one(self, text: str):
        return self._vectors(text) if callable(self._vectors) else self._vectors[text]

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray:
        texts = list(texts)
        self.calls.append(texts)
        if self.error is not None:
            raise self.error
        return np.asarray([self._one(t) for t in texts], dtype=np.float32)

    def encode_query(self, text: str) -> np.ndarray:
        return self.encode_texts([text])[0]
