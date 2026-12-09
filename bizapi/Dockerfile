# Simulated business API. Build from this directory: docker compose build
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    BIZAPI_DB_PATH=/data/bizapi.sqlite3

WORKDIR /app
COPY requirements.txt .
# pytest and httpx2 (FastAPI's test client) only run the tests inside the image
RUN pip install --no-cache-dir -r requirements.txt pytest==9.2.0 httpx2==2.17.1

COPY pytest.ini ./
COPY hefstai_bizapi ./hefstai_bizapi
COPY tests ./tests

# normal user; /data is a Docker volume holding the SQLite file with the refund requests
RUN useradd --create-home --uid 1000 app && mkdir -p /data && chown app /data
USER app

EXPOSE 8200
# 0.0.0.0 inside the container only; compose publishes the port on the host's 127.0.0.1
CMD ["python", "-m", "uvicorn", "hefstai_bizapi.app:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8200", "--no-server-header", "--no-access-log"]
