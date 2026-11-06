"""BGE-M3 dense vectors, with immutable model revision and checked real output."""

import hashlib
import importlib.metadata
import json
import re
from dataclasses import asdict, dataclass

import numpy as np

MODEL_ID = "BAAI/bge-m3"
DIMENSION = 1024
# Revision used for the recorded STEP 1 corpus run (README). Default for CLI and BgeM3 so that
# omitting --revision reproduces the same model instead of resolving the moving "main" branch.
PINNED_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def validate_vectors(vectors, count: int) -> np.ndarray:
    with np.errstate(over="ignore", invalid="ignore"):
        array = np.asarray(vectors, dtype=np.float32)
    if array.shape != (count, DIMENSION) or not np.isfinite(array).all():
        raise ValueError(f"Expected {count} finite VECTOR(1024) rows; got {array.shape}")
    if count and np.any(np.linalg.norm(array, axis=1) == 0):
        raise ValueError("Zero embedding is not usable for cosine similarity")
    return array


@dataclass(frozen=True)
class EmbeddingSpec:
    revision: str
    device: str = "cpu"
    batch_size: int = 8
    max_tokens: int = 8192
    normalize: bool = True
    dtype: str = "float32"
    model_id: str = MODEL_ID
    dimension: int = DIMENSION
    sentence_transformers_version: str = ""
    transformers_version: str = ""
    torch_version: str = ""

    def __post_init__(self):
        if not re.fullmatch(r"[0-9a-f]{40}", self.revision):
            raise ValueError("Use an immutable 40-character Hugging Face commit SHA")
        if self.model_id != MODEL_ID or self.dimension != DIMENSION or self.dtype != "float32":
            raise ValueError("STEP 1 requires BAAI/bge-m3 dense float32 / 1024 dimensions")
        if not 1 <= self.max_tokens <= 8192 or self.batch_size < 1 or not self.normalize:
            raise ValueError("Invalid embedding settings")

    @property
    def model_tag(self) -> str:
        digest = hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:16]
        return f"{self.model_id}@{self.revision}:{digest}"


class BgeM3:
    def __init__(self, revision: str = PINNED_REVISION, device: str | None = None, batch_size: int = 8,
                 max_tokens: int = 8192, cache_folder: str | None = None):
        import torch
        from huggingface_hub import HfApi
        from sentence_transformers import SentenceTransformer

        resolved = revision if re.fullmatch(r"[0-9a-f]{40}", revision) else HfApi().model_info(MODEL_ID, revision=revision).sha
        self.spec = EmbeddingSpec(
            revision=resolved, device=device or ("cuda" if torch.cuda.is_available() else "cpu"),
            batch_size=batch_size, max_tokens=max_tokens,
            **{f"{name.replace('-', '_')}_version": importlib.metadata.version(name)
               for name in ("sentence-transformers", "transformers", "torch")},
        )
        self.model = SentenceTransformer(MODEL_ID, revision=resolved, device=self.spec.device,
                                         cache_folder=cache_folder, trust_remote_code=False)
        self.model.float()
        self.model.max_seq_length = max_tokens
        # Do not rely on model card/config dimensions: run actual inference.
        self.encode(["문서 임베딩 출력 차원 확인"])

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, DIMENSION), dtype=np.float32)
        if any(not isinstance(t, str) or not t.strip() for t in texts):
            raise ValueError("Empty index_text cannot be embedded")
        lengths = self.model.tokenizer(texts, truncation=False, padding=False)["input_ids"]
        if any(len(tokens) > self.spec.max_tokens for tokens in lengths):
            raise ValueError("index_text exceeds max_tokens; refusing silent truncation")
        vectors = self.model.encode(texts, batch_size=self.spec.batch_size, normalize_embeddings=True,
                                    precision="float32", convert_to_numpy=True, show_progress_bar=False)
        return validate_vectors(vectors, len(texts))
