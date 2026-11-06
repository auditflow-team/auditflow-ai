"""Can this query encoder serve that stored corpus? Fail-closed compatibility check (search runtime STEP 2).

Background (PR #73, 2026-11-06): the stored STEP 1 embeddings were built on CUDA. A CPU encoder of the same model
and revision gives a different ``model_tag`` only because ``EmbeddingSpec`` includes the device and library builds,
while its vectors match the stored ones (cosine >= 0.9999996 over 1,393 chunks) and Gold dev results are identical.
Decision: reuse the stored GPU embeddings; do not re-index; do not change the ``model_tag`` rule.

So the corpus and the encoder are identified separately:
- ``CorpusConfig`` names the **stored** corpus: its ``model_tag`` (kept exactly as stored) and ``chunker_version``.
  The tag must be in ``KNOWN_CORPORA``, a reviewed registry of the indexing run's ``EmbeddingSpec`` whose
  ``model_tag`` reproduces the tag (checked at import). Unknown tags are refused.
- ``check_compatibility`` compares the running encoder's spec with the stored spec on ``COMPARED_FIELDS`` only.
  ``IGNORED_FIELDS`` (device, batch size, library builds) never fail the check by themselves; instead a probe
  re-embeds a deterministic sample of stored chunks (``index_text``) and requires cosine >= threshold for every
  one, and the query path (``encode_query``) must agree with the batch path.
- Missing settings, unknown corpus, corpus/config mismatch, model mismatch, encoder errors or a failed probe raise
  ``EncoderIncompatible`` (the search runtime will report 503 ``SEARCH_UNAVAILABLE``; wiring is a later STEP).

``COSINE_THRESHOLD_CANDIDATE`` (0.9999) is a **candidate** value from PR #73, not an adopted team policy.
"""

from collections.abc import Mapping
from dataclasses import dataclass, fields
import os

import numpy as np

from rag_step1.embedding import EmbeddingSpec
from rag_step1.store import EXPERIMENTS
from rag_service.encoder import EncoderError, QueryEncoder, checked_vectors

COSINE_THRESHOLD_CANDIDATE = 0.9999  # PR #73: measured minimum 0.9999996 (1,393 chunks). Candidate, not adopted
DEFAULT_PROBE_SIZE = 8

# Fields that change the vectors -> must be equal. Everything else in EmbeddingSpec is execution environment.
COMPARED_FIELDS = ("model_id", "revision", "dimension", "normalize", "dtype", "max_tokens")
IGNORED_FIELDS = ("device", "batch_size", "sentence_transformers_version", "transformers_version", "torch_version")

ENV_MODEL_TAG = "SEARCH_CORPUS_MODEL_TAG"
ENV_CHUNKER_VERSION = "SEARCH_CORPUS_CHUNKER_VERSION"

# The STEP 1 indexing run (both experiment corpora), as recorded in its run report ``embedding_spec``.
STEP1_INDEXING_SPEC = EmbeddingSpec(
    revision="5617a9f61b028005a4858fdac845db406aefb181", device="cuda", batch_size=8, max_tokens=8192,
    normalize=True, dtype="float32", model_id="BAAI/bge-m3", dimension=1024,
    sentence_transformers_version="5.7.0", transformers_version="5.22.1", torch_version="2.11.0+cu128",
)
STEP1_MODEL_TAG = "BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181:a294c9f1611c0820"


def _registry(*specs: EmbeddingSpec) -> dict[str, EmbeddingSpec]:
    return {spec.model_tag: spec for spec in specs}


KNOWN_CORPORA: Mapping[str, EmbeddingSpec] = _registry(STEP1_INDEXING_SPEC)
KNOWN_CHUNKER_VERSIONS = frozenset(EXPERIMENTS.values())

if STEP1_MODEL_TAG not in KNOWN_CORPORA:  # the model_tag rule changed: stored tags would no longer be found
    raise RuntimeError("STEP 1 indexing spec no longer reproduces the stored model tag")
# A new EmbeddingSpec field must be classified on purpose, never silently ignored (not an assert: -O strips those).
if set(COMPARED_FIELDS) & set(IGNORED_FIELDS) or \
        set(COMPARED_FIELDS) | set(IGNORED_FIELDS) != {f.name for f in fields(EmbeddingSpec)}:
    raise RuntimeError("Every EmbeddingSpec field must be classified as compared or ignored, exactly once")


class EncoderIncompatible(RuntimeError):
    """reason: CONFIG_MISSING · UNKNOWN_CORPUS · CORPUS_MISMATCH · MODEL_MISMATCH · ENCODER_ERROR · PROBE_FAILED"""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class CorpusConfig:
    model_tag: str
    chunker_version: str

    def __post_init__(self):
        missing = [n for n in ("model_tag", "chunker_version")
                   if not isinstance(getattr(self, n), str) or not getattr(self, n).strip()]
        if missing:
            raise EncoderIncompatible("CONFIG_MISSING", f"Search corpus setting missing: {', '.join(missing)}")
        if self.model_tag not in KNOWN_CORPORA:
            raise EncoderIncompatible("UNKNOWN_CORPUS", f"Unknown stored corpus model tag: {self.model_tag!r}")
        if self.chunker_version not in KNOWN_CHUNKER_VERSIONS:
            raise EncoderIncompatible("UNKNOWN_CORPUS", f"Unknown chunker version: {self.chunker_version!r}")

    @property
    def stored_spec(self) -> EmbeddingSpec:
        return KNOWN_CORPORA[self.model_tag]

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "CorpusConfig":
        env = os.environ if environ is None else environ
        values = {name: (env.get(name) or "").strip() for name in (ENV_MODEL_TAG, ENV_CHUNKER_VERSION)}
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise EncoderIncompatible("CONFIG_MISSING", f"Search corpus setting missing: {', '.join(missing)}")
        return cls(values[ENV_MODEL_TAG], values[ENV_CHUNKER_VERSION])


@dataclass(frozen=True)
class CompatibilityReport:
    model_tag: str
    chunker_version: str
    running_model_tag: str
    ignored_differences: dict  # field -> (stored, running); informational only
    probe_chunks: tuple  # (doc_key, chunk_index) of the re-embedded sample
    min_cosine: float
    threshold: float


_MISSING = object()


def spec_mismatches(stored: EmbeddingSpec, running) -> list[str]:
    """Compared fields whose values differ (a missing attribute counts as different)."""
    return [f for f in COMPARED_FIELDS if getattr(running, f, _MISSING) != getattr(stored, f)]


def probe_positions(count: int, size: int) -> list[int]:
    """Deterministic, evenly spread chunk positions (first and last included)."""
    if count < 1:
        return []
    return sorted({int(round(x)) for x in np.linspace(0, count - 1, num=min(size, count))})


def _cosines(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", a, b) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))


def check_compatibility(config: CorpusConfig | None, encoder: QueryEncoder, corpus, *,
                        threshold: float = COSINE_THRESHOLD_CANDIDATE,
                        probe_size: int = DEFAULT_PROBE_SIZE) -> CompatibilityReport:
    """Return a report if ``encoder`` may serve ``corpus`` (a ``rag_step2.corpus.Corpus``); else raise."""
    if not 0 < threshold <= 1 or probe_size < 1:
        raise ValueError("threshold must be in (0, 1] and probe_size >= 1")
    if config is None:
        raise EncoderIncompatible("CONFIG_MISSING", "Search corpus is not configured")
    if corpus is None or corpus.model_tag != config.model_tag or corpus.chunker_version != config.chunker_version:
        raise EncoderIncompatible("CORPUS_MISMATCH", "Loaded corpus does not match the configured model tag / chunker")
    stored = config.stored_spec
    running = getattr(encoder, "spec", None)
    if running is None:
        raise EncoderIncompatible("ENCODER_ERROR", "Encoder has no EmbeddingSpec")
    mismatched = spec_mismatches(stored, running)
    if mismatched:
        detail = ", ".join(f"{f}: stored={getattr(stored, f)!r} running={getattr(running, f, None)!r}" for f in mismatched)
        raise EncoderIncompatible("MODEL_MISMATCH", f"Encoder does not match the stored corpus ({detail})")
    if not corpus.chunks or corpus.vectors.shape != (len(corpus.chunks), stored.dimension):
        raise EncoderIncompatible("CORPUS_MISMATCH", "Corpus has no chunks or vectors of the stored dimension")

    positions = probe_positions(len(corpus.chunks), probe_size)
    texts = [corpus.chunks[i].index_text for i in positions]
    try:
        fresh = checked_vectors(encoder.encode_texts(texts), len(texts), stored.dimension)
        query = checked_vectors(np.asarray([encoder.encode_query(texts[0])]), 1, stored.dimension)
    except (EncoderError, ValueError) as exc:
        raise EncoderIncompatible("ENCODER_ERROR", f"Encoder failed during the probe: {exc}") from exc
    except Exception as exc:  # any encoder failure fails closed
        raise EncoderIncompatible("ENCODER_ERROR", f"Encoder failed during the probe: {type(exc).__name__}") from exc

    cosines = _cosines(fresh, corpus.vectors[positions])
    worst = int(np.argmin(cosines))
    if not np.isfinite(cosines).all() or cosines[worst] < threshold:
        chunk = corpus.chunks[positions[worst]]
        raise EncoderIncompatible(
            "PROBE_FAILED", f"Re-embedded stored chunk {chunk.document.doc_key}#{chunk.chunk_index}: cosine "
                            f"{float(cosines[worst]):.7f} < {threshold}")
    query_agreement = float(_cosines(query, fresh[:1])[0])
    if not np.isfinite(query_agreement) or query_agreement < threshold:
        raise EncoderIncompatible("PROBE_FAILED", f"encode_query disagrees with encode_texts (cosine {query_agreement:.7f})")

    running_tag = running.model_tag if isinstance(running, EmbeddingSpec) else "<not an EmbeddingSpec>"
    ignored = {f: (getattr(stored, f), getattr(running, f, None)) for f in IGNORED_FIELDS
               if getattr(running, f, None) != getattr(stored, f)}
    return CompatibilityReport(config.model_tag, config.chunker_version, running_tag, ignored,
                               tuple((corpus.chunks[i].document.doc_key, corpus.chunks[i].chunk_index) for i in positions),
                               float(cosines[worst]), threshold)
