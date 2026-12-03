# Build from the repository root: docker compose -f agent/docker-compose.yml build
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    MODEL_CACHE_DIR=/models

WORKDIR /app
COPY rag/requirements.txt /tmp/rag-requirements.txt
COPY agent/requirements.txt /tmp/agent-requirements.txt
RUN pip install --no-cache-dir -r /tmp/rag-requirements.txt -r /tmp/agent-requirements.txt pytest==9.2.0

COPY rag/hefstai_rag ./hefstai_rag
COPY rag/eval ./eval
COPY agent/eval/out_of_scope.jsonl ./eval/out_of_scope.jsonl
COPY agent/hefstai_agent ./hefstai_agent
COPY agent/tests ./tests
COPY agent/pytest.ini ./

RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8100
CMD ["python", "-m", "uvicorn", "hefstai_agent.app:build_app", "--factory", \
     "--host", "127.0.0.1", "--port", "8100", "--no-server-header", "--no-access-log"]
