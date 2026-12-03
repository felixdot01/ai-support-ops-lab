"""Settings read from environment variables. No secrets have defaults."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    articles_dir: str
    embedding_model: str
    chunk_max_chars: int
    chunk_overlap_chars: int
    model_cache_dir: str | None


def load_settings() -> Settings:
    database_url = os.environ.get("KB_DATABASE_URL", "")
    if not database_url:
        raise SystemExit("KB_DATABASE_URL is not set. See .env.example.")
    return Settings(
        database_url=database_url,
        articles_dir=os.environ.get("KB_ARTICLES_DIR", "../kb/articles"),
        embedding_model=os.environ.get("EMBEDDING_MODEL", "DEFAULT"),
        chunk_max_chars=int(os.environ.get("CHUNK_MAX_CHARS", "1200")),
        chunk_overlap_chars=int(os.environ.get("CHUNK_OVERLAP_CHARS", "200")),
        model_cache_dir=os.environ.get("MODEL_CACHE_DIR") or None,
    )
