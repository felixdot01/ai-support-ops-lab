# Lab 2: Knowledge base, RAG and AI agent

Status: done (December 2026). The knowledge base, retrieval and the support agent run on the VPS and answer in the Chatwoot widget; the agent was evaluated on 70 cases ([agent guide](lab-02-agent.md), [evaluation](lab-02-evaluation.md)).

| Step | Status |
|---|---|
| 1. Knowledge base: 20 fictional help-center articles | Done |
| 2. RAG: chunking, local embeddings, pgvector | Done, running on the VPS |
| 3. Agent service: Chatwoot webhook, retrieval, cited answer | Done, live in the widget ([details](lab-02-agent.md)) |
| 4. Escalation to a human with a summary | Done, live |
| 5. Evaluation: accuracy, hallucinations, escalations | Done: 38/38 required hand-offs, 28/30 correct answers, 0/4 invented answers, USD 0.0095 per run ([results](lab-02-evaluation.md)) |
| 6. README and runbook with costs and limitations | Done ([README](../README.md), [runbook](runbook.md)) |

## Problem

An AI agent that answers customers must answer from the company's own policies, not from the model's general knowledge, and must show where the answer came from. That needs a knowledge base and a way to find the right part of it for each question, in English and Portuguese, at almost no cost.

## Decision

- Write the help center as Markdown files in the repository: versioned, reviewable, easy to index ([kb/](../kb/README.md)).
- Split articles by section, embed them locally and store them in pgvector inside the existing Postgres ([Decision 002](decisions/002-local-embeddings.md)).

## Architecture

```mermaid
flowchart LR
    MD[kb/articles/*.md] -->|chunk by ## section| CH[Chunks + header<br/>Article > Section]
    CH -->|embeddinggemma-300m<br/>local, CPU| EMB[768-dim vectors]
    EMB --> PG[(Postgres + pgvector<br/>database hefstai_kb)]
    Q[Customer question<br/>EN or PT] -->|same model| QV[Query vector]
    QV -->|cosine, HNSW| PG
    PG --> HITS[Top-k sections<br/>with article id for citation]
    HITS -.->|step 3| AGENT[Agent service]
```

## Step 1: Knowledge base

20 articles for Hefstai, a fictional AI writing and document assistant for small teams: 8 FAQ, 6 policy, 2 plans and 4 troubleshooting articles (full list in [kb/README.md](../kb/README.md)).

Design choices:

- **Concrete, checkable facts** (prices, limits, time windows, error codes), so the evaluation in step 5 can tell a correct answer from a hallucination.
- **One topic per `##` section**, so a section is a natural chunk.
- **`sensitive: true`** in the front matter of billing, refunds, 2FA recovery, security and account deletion. Step 4 uses it as one escalation signal.
- **The articles describe their own limits** ("the AI assistant cannot approve refunds"), so a grounded answer naturally points to a human.
- Cross-links between articles, and a few deliberate near-duplicates (password reset appears in two articles) to test retrieval.

## Step 2: Retrieval (RAG)

Code in [`rag/`](../rag/).

### Chunking

`hefstai_rag/chunker.py`:

1. Parse the YAML front matter.
2. Split the body on `##` headings. Text before the first heading becomes the "Overview" section.
3. Split sections longer than 1,200 characters on paragraph boundaries, repeating the last paragraph (up to 200 characters) as overlap. Tables are never cut.
4. Prefix every chunk with `Article title > Section heading` before embedding, so short sections keep their context.

Result: 113 chunks, 90 to 720 characters each (median 283). No section currently needs splitting; the rule is there for longer articles.

### Embeddings

Local model through fastembed (ONNX on CPU), default `google/embeddinggemma-300m`, with the query and document prefixes the model was trained with. No API key and no cost per query. Customers can ask in Portuguese and still match English articles because the model is multilingual.

### Storage

Database `hefstai_kb` (owner `kb_app`) in the Chatwoot Postgres container:

| Table | Content |
|---|---|
| `kb_articles` | id, title, category, tags, `sensitive`, source file, content hash |
| `kb_chunks` | article id, section heading, text, `vector(768)`, model name; HNSW index on cosine distance |

### Ingest

`python -m hefstai_rag.ingest` is idempotent: an article is embedded again only when its file, the model or the chunk settings change, and articles deleted from disk are removed from the index. Each article is replaced in one transaction. `--dry-run` shows the chunks without a model or database; `--rebuild` drops the tables (needed after a model change).

### Search

`python -m hefstai_rag.search "question"` prints the top sections with cosine similarity and a `[sensitive]` flag. The same `retrieve()` function will be used by the agent in step 3.

## Tests

| Test | Result |
|---|---|
| Unit tests: all 20 articles parse, unique ids, sensitive flags, section chunking, overlap, tables kept whole | 5 passed |
| End to end against `pgvector/pgvector:pg16` as the non-superuser role `kb_app`: ingest, search, re-run with no changes, edit one article, delete one article, HNSW index present | Passed |
| Changing to a model with another vector size without `--rebuild` | Refused with a clear message |
| `create-kb-database.sh` run twice | Idempotent |
| Docker image build and `ingest --dry-run` in the container | 20 articles, 113 chunks |

The end-to-end test uses a fake bag-of-words embedder so it runs without downloading a model. Retrieval quality with the real model is measured on the VPS with `compare_models` (40 questions, 24 English and 16 Portuguese, in [`rag/eval/retrieval_queries.jsonl`](../rag/eval/retrieval_queries.jsonl)). Results are in [Results on the VPS](#results-on-the-vps).

## Results on the VPS

Measured on the Hostinger KVM 2 (2 vCPU, no GPU) with `compare_models`, article-level retrieval over 113 chunks:

| | `embeddinggemma-300m` (chosen) | `paraphrase-multilingual-mpnet-base-v2` (fallback) |
|---|---|---|
| Right article ranked 1st, all 40 questions | **39 (98%)** | 34 (85%) |
| Right article in the top 3 | **40 (100%)** | 39 (98%) |
| English, ranked 1st | 23 of 24 | 21 of 24 |
| Portuguese, ranked 1st | **16 of 16** | 13 of 16 |
| Peak memory | **1,160 MB** | 1,918 MB |
| Model load / indexing 113 chunks | 34 s / 24 s | 39 s / 21 s |
| Time per query | 29 ms | 18 ms |
| Download size | 1.26 GB | 1.13 GB |

The only `embeddinggemma` miss was "Do viewers count as paid seats?", which ranked `team-workspaces-and-roles` third, behind plan and pricing articles that also talk about seats. The fallback missed five more, mostly Portuguese questions and refund questions that it sent to the billing article.

Full ingest on the VPS: 20 articles, 113 chunks, 19.5 s.

### What a real search showed

`search -k 3 "quero meu dinheiro de volta, assinei há 5 dias"` returned three sections of the right article (`Refund policy`, all flagged `[sensitive]`), but not the section that answers the question best (`14-day refund on your first payment`). Cosine similarities were only 0.36 to 0.39.

Lessons for step 3:

- Article-level hit rate is high; **section-level** ranking is weaker. The agent should retrieve about 5 sections, not 3.
- Similarity values from this model are low in absolute terms, so a fixed threshold such as 0.5 would mark everything as low confidence. The confidence threshold for escalation must be calibrated on the evaluation set (step 5), not guessed.

## Deployment on the VPS

Run from the repository copy on the server, for example `~/lab/ai-support-ops-lab`. Commands are also in the [runbook](runbook.md#knowledge-base-and-rag-lab-2).

```bash
cd ~/lab/ai-support-ops-lab/rag
cp .env.example .env && chmod 600 .env
sed -i "s|^KB_DB_PASSWORD=.*|KB_DB_PASSWORD=$(openssl rand -hex 24)|" .env

# create role, database and extension in the Chatwoot Postgres
cd ~/lab/chatwoot && bash ~/lab/ai-support-ops-lab/rag/scripts/create-kb-database.sh ~/lab/ai-support-ops-lab/rag/.env

cd ~/lab/ai-support-ops-lab/rag
docker compose build
docker compose run --rm rag hefstai_rag.compare_models google/embeddinggemma-300m sentence-transformers/paraphrase-multilingual-mpnet-base-v2
docker compose run --rm rag hefstai_rag.ingest
docker compose run --rm rag hefstai_rag.search "quanto custa o plano pro?"
```

## Limitations

- Pure vector search. In the evaluation, error-code questions (`E103`, `429`) still found the right article, but keyword or hybrid search would make exact terms safer. [Lab 4](lab-04-rag-agent.md#hybrid-retrieval) added hybrid search.
- The knowledge base is small (20 articles), so retrieval is easier than in a real help center.
- English-only articles; Portuguese questions rely on the multilingual model and score lower (one Portuguese question in the evaluation was handed off for low confidence although the right article was found).
- The embedding model adds about 1.5 GB of RAM while loaded.
- `hefstai_kb` is not in the existing Chatwoot backup command (it can be rebuilt from the Markdown files). The backup script added later includes it ([runbook](runbook.md#backup)).
- Section-level ranking is weaker than article-level ranking (see the refund example above).
- The retrieval question set was written by the same author as the articles, so it is easier than real customer questions.
