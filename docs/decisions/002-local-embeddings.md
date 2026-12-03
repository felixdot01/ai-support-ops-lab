# Decision 002: Local embeddings and pgvector in the existing Postgres

Status: accepted (Lab 2), model choice confirmed on the VPS

## Context

The AI agent needs to find the right help-center section for a customer question. Customers write in English and Portuguese; the knowledge base is in English. The budget for AI APIs is EUR 3 to 4 per month, and no AI provider key exists yet when the index is built. The VPS has 8 GB RAM, of which Chatwoot uses roughly 3 GB.

## Options considered

| Option | Outcome |
|---|---|
| Hosted embedding API (OpenAI, Voyage, Cohere) | Good quality, but needs another account and key, sends every question to a third party, and adds a cost per query |
| `paraphrase-multilingual-MiniLM-L12-v2` (local) | Small (0.2 GB) and multilingual, but truncates input at 128 tokens, too short for some sections |
| `paraphrase-multilingual-mpnet-base-v2` (local) | Multilingual, 512 tokens, 768 dims, 1 GB. Older (2019). **Fallback** |
| **`google/embeddinggemma-300m` (local)** | **Chosen.** Multilingual (100+ languages), 2048 tokens, 768 dims, 1.2 GB, released 2025, strong on multilingual retrieval benchmarks for its size. Gemma license |
| `intfloat/multilingual-e5-large` (local) | Strong but 2.2 GB, heavy for this VPS |
| Separate vector database (Qdrant, Chroma) | Another service to run and back up |
| **pgvector in the Chatwoot Postgres** | **Chosen.** Chatwoot's official compose file already uses the `pgvector/pgvector:pg16` image, so the extension is available with no new container |

## Decision

- Embeddings run locally with [fastembed](https://github.com/qdrant/fastembed) (ONNX on CPU, no PyTorch). Default model `google/embeddinggemma-300m`, configurable with `EMBEDDING_MODEL`.
- Vectors live in a separate database, `hefstai_kb`, owned by a separate role, `kb_app`, inside the existing Postgres. Chatwoot's database and user are not touched.
- Cosine distance with an HNSW index.

## Consequences

- Zero cost per query and no API key for retrieval; customer questions stay on the server for this step.
- About 1.5 GB of extra RAM while the model is loaded. The container is capped at 3 GB.
- A model change means re-embedding everything (`ingest --rebuild`); the code refuses to mix vector sizes.
- The Chatwoot `pg_dump` backup does not include `hefstai_kb`; it needs its own dump (it can also be rebuilt from the Markdown files at any time).
- Confirmed on the VPS with `compare_models` (40 English and Portuguese questions): `embeddinggemma-300m` ranked the right article first for 39 of 40 questions (all 16 in Portuguese) against 34 of 40 for the fallback, and used 1.2 GB of memory against 1.9 GB. Details in [Lab 2](../lab-02-knowledge-base-rag.md#results-on-the-vps).
