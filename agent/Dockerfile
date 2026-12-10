# Build from the repository root: docker compose -f agent/docker-compose.yml build
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    LANGSMITH_TRACING=false \
    MODEL_CACHE_DIR=/models \
    KB_ARTICLES_DIR=/app/kb/articles

WORKDIR /app
COPY rag/requirements.txt /tmp/rag-requirements.txt
COPY agent/requirements.txt /tmp/agent-requirements.txt
RUN pip install --no-cache-dir -r /tmp/rag-requirements.txt -r /tmp/agent-requirements.txt pytest==9.2.0

COPY rag/hefstai_rag ./hefstai_rag
COPY rag/eval ./eval
COPY agent/eval/*.jsonl ./eval/
COPY kb/articles ./kb/articles
COPY agent/hefstai_agent ./hefstai_agent
COPY agent/tests ./tests
COPY agent/pytest.ini ./

# /data is a Docker volume holding the support events (Lab 9), written by the normal user
RUN useradd --create-home --uid 1000 app && mkdir -p /data && chown app /data
USER app

EXPOSE 8100
CMD ["python", "-m", "uvicorn", "hefstai_agent.app:build_app", "--factory", \
     "--host", "127.0.0.1", "--port", "8100", "--no-server-header", "--no-access-log"]
