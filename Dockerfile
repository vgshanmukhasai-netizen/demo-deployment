# syntax=docker/dockerfile:1.7
# Build context = repository root:  docker build -t campus-ai .

# ---------- build stage: install deps + AWS DocumentDB TLS CA + prebuild index ----------
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY app/requirements-aws.txt ./requirements.txt
RUN pip install --prefix=/install -r requirements.txt && \
    python -c "import urllib.request; urllib.request.urlretrieve('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem', '/srv/global-bundle.pem')"

ENV PYTHONPATH=/install/lib/python3.12/site-packages:/srv/app \
    DATA_DIR=/srv/data/kl_university_datasets \
    INDEX_DIR=/srv/artifacts/seed_index \
    EMBEDDINGS_PROVIDER=tfidf
COPY data/ /srv/data/
COPY app/ /srv/app/
RUN python app/scripts/build_index.py

# ---------- runtime stage ----------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/app \
    DATA_DIR=/srv/data/kl_university_datasets \
    INDEX_DIR=/srv/artifacts/index \
    PLATFORM_DB_PATH=/srv/artifacts/platform.db \
    TENANTS_ROOT_DIR=/srv/artifacts/tenants \
    PORT=8000
RUN useradd --create-home --uid 10001 appuser && mkdir -p /srv/artifacts && chown -R appuser:appuser /srv/artifacts
WORKDIR /srv
COPY --from=build /install /usr/local
COPY --from=build /srv/global-bundle.pem /etc/ssl/certs/global-bundle.pem
COPY --from=build --chown=appuser /srv/data /srv/data
COPY --from=build --chown=appuser /srv/app/campus_ai /srv/app/campus_ai
COPY --from=build --chown=appuser /srv/app/scripts /srv/app/scripts
COPY --from=build --chown=appuser /srv/artifacts/seed_index /srv/seed_index
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4)"
CMD ["sh", "-c", "uvicorn campus_ai.api:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY:-2} --proxy-headers --forwarded-allow-ips='*'"]
