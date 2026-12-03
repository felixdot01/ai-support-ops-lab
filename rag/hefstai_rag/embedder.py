"""Local embeddings with fastembed (ONNX on CPU). No API key and no per-call cost.

fastembed does not add model-specific prefixes by itself, so the prefixes each
model was trained with are applied here.
"""
from __future__ import annotations

from functools import lru_cache

from fastembed import TextEmbedding

DEFAULT_MODEL = "google/embeddinggemma-300m"

# (query prefix, document template). The template gets {title} and {text}.
PREFIXES: dict[str, tuple[str, str]] = {
    "google/embeddinggemma-300m": ("task: search result | query: ", "title: {title} | text: {text}"),
    "intfloat/multilingual-e5-large": ("query: ", "passage: {text}"),
    "BAAI/bge-small-en-v1.5": ("Represent this sentence for searching relevant passages: ", "{text}"),
    "BAAI/bge-base-en-v1.5": ("Represent this sentence for searching relevant passages: ", "{text}"),
}


class Embedder:
    def __init__(self, model_name: str = DEFAULT_MODEL, cache_dir: str | None = None):
        if not model_name or model_name == "DEFAULT":
            model_name = DEFAULT_MODEL
        self.model_name = model_name
        self._query_prefix, self._doc_template = PREFIXES.get(model_name, ("", "{text}"))
        self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)
        self.dim = len(next(iter(self._model.embed(["dimension probe"]))))

    def embed_documents(self, docs: list[tuple[str, str]], batch_size: int = 16) -> list[list[float]]:
        """docs: list of (title, text) pairs."""
        texts = [self._doc_template.format(title=t or "none", text=x) for t, x in docs]
        return [v.tolist() for v in self._model.embed(texts, batch_size=batch_size)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.embed([self._query_prefix + text]))).tolist()


@lru_cache(maxsize=2)
def get_embedder(model_name: str = DEFAULT_MODEL, cache_dir: str | None = None) -> Embedder:
    return Embedder(model_name, cache_dir)
