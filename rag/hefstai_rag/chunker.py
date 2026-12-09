"""Split Markdown help-center articles into retrieval chunks.

Strategy (structure-aware):
1. Parse YAML front matter (id, title, category, tags, sensitive; translations add lang and translation_of).
2. Split the body on `##` headings: one section = one topic.
3. Sections longer than `max_chars` are split on paragraph boundaries
   (tables and lists stay whole when possible), with a small overlap.
4. Every chunk carries a header "Article title > Section heading" so the
   embedding knows the context even for short sections.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

FRONT_MATTER = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.S)
H2 = re.compile(r"^## +(.+)$", re.M)


@dataclass
class Article:
    id: str
    title: str
    category: str
    tags: list[str]
    sensitive: bool
    last_reviewed: str | None
    source_path: str
    body: str
    content_hash: str
    lang: str = "en"
    translation_of: str | None = None  # a translation carries the id of the English original


@dataclass
class Chunk:
    article_id: str
    chunk_index: int
    heading: str
    content: str  # section text shown to the LLM and cited
    embed_text: str = field(repr=False, default="")  # header + content, used for the embedding


TRANSLATIONS = {"pt": "pt"}  # language code -> sub-directory of the articles directory


def load_article(path: Path, source_path: str | None = None) -> Article:
    raw = path.read_text(encoding="utf-8")
    m = FRONT_MATTER.match(raw)
    if not m:
        raise ValueError(f"{path.name}: missing YAML front matter")
    meta = yaml.safe_load(m.group(1)) or {}
    for key in ("id", "title", "category"):
        if not meta.get(key):
            raise ValueError(f"{path.name}: front matter needs '{key}'")
    return Article(
        id=str(meta["id"]),
        title=str(meta["title"]),
        category=str(meta["category"]),
        tags=[str(t) for t in meta.get("tags", [])],
        sensitive=bool(meta.get("sensitive", False)),
        last_reviewed=str(meta["last_reviewed"]) if meta.get("last_reviewed") else None,
        source_path=source_path or path.name,
        body=m.group(2).strip(),
        content_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        lang=str(meta.get("lang", "en")),
        translation_of=str(meta["translation_of"]) if meta.get("translation_of") else None,
    )


def load_articles(directory: str | Path) -> list[Article]:
    """The English articles in `directory` and the translations in its language sub-directories (`pt/`).

    A translation must name an English original (translation_of), use the id `<original>-<lang>` and keep the
    original's sensitive flag, so a translated sensitive topic still goes to a person."""
    directory = Path(directory)
    articles = [load_article(p) for p in sorted(directory.glob("*.md"))]
    originals = {a.id: a for a in articles}
    for lang, sub in TRANSLATIONS.items():
        for p in sorted((directory / sub).glob("*.md")):
            t = load_article(p, f"{sub}/{p.name}")
            o = originals.get(t.translation_of or "")
            if t.lang != lang or o is None:
                raise ValueError(f"{sub}/{p.name}: needs lang: {lang} and translation_of an English article id")
            if t.id != f"{o.id}-{lang}":
                raise ValueError(f"{sub}/{p.name}: id must be {o.id}-{lang}")
            if t.sensitive != o.sensitive:
                raise ValueError(f"{sub}/{p.name}: sensitive must match {o.id}")
            articles.append(t)
    ids = [a.id for a in articles]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate article ids: {sorted(dupes)}")
    return articles


def original_id(article_id: str) -> str:
    """The English article a citation stands for: `plans-and-pricing-pt` -> `plans-and-pricing`."""
    for lang in TRANSLATIONS:
        if article_id.endswith(f"-{lang}"):
            return article_id[: -len(lang) - 1]
    return article_id


OVERVIEW = {"en": "Overview", "pt": "Visão geral"}


def _sections(body: str, lang: str = "en") -> list[tuple[str, str]]:
    """Return (heading, text) pairs. Text before the first ## is 'Overview' (in the article's language)."""
    body = re.sub(r"^# .+\n", "", body, count=1).strip()  # drop the H1, the title is in the header
    parts = H2.split(body)
    sections = []
    intro = parts[0].strip()
    if intro:
        sections.append((OVERVIEW.get(lang, "Overview"), intro))
    for heading, text in zip(parts[1::2], parts[2::2]):
        if text.strip():
            sections.append((heading.strip(), text.strip()))
    return sections


def _split_long(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    """Split on blank lines; keep blocks (tables, lists) together; overlap the last block."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    pieces: list[str] = []
    current: list[str] = []
    for block in blocks:
        candidate = "\n\n".join(current + [block])
        if current and len(candidate) > max_chars:
            pieces.append("\n\n".join(current))
            tail = current[-1]
            current = [tail, block] if len(tail) <= overlap_chars else [block]
        else:
            current.append(block)
    if current:
        pieces.append("\n\n".join(current))
    # a single block larger than max_chars (e.g. a big table) is kept whole on purpose
    return pieces


def chunk_article(article: Article, max_chars: int = 1200, overlap_chars: int = 200) -> list[Chunk]:
    chunks: list[Chunk] = []
    for heading, text in _sections(article.body, article.lang):
        for piece in _split_long(text, max_chars, overlap_chars):
            header = f"{article.title} > {heading}"
            chunks.append(
                Chunk(
                    article_id=article.id,
                    chunk_index=len(chunks),
                    heading=heading,
                    content=piece,
                    embed_text=f"{header}\n\n{piece}",
                )
            )
    return chunks
