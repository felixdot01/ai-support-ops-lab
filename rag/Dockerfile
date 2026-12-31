FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODEL_CACHE_DIR=/models \
    KB_ARTICLES_DIR=/kb/articles

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytest==9.2.0

COPY pytest.ini ./
COPY hefstai_rag ./hefstai_rag
COPY tests ./tests
COPY eval ./eval

# run as a normal user; /models holds the downloaded embedding model (a Docker volume)
RUN useradd --create-home --uid 1000 app && mkdir -p /models && chown app /models
USER app

ENTRYPOINT ["python", "-m"]
CMD ["hefstai_rag.ingest", "--dry-run"]
