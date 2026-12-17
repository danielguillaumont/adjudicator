# Build context: repository root (needs catalogs/ and fixtures/ next to the API).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ADJ_DATA_DIR=/data

RUN groupadd --system --gid 10001 adj \
 && useradd --system --uid 10001 --gid adj --home-dir /srv/adjudicator --shell /usr/sbin/nologin adj \
 && mkdir -p /data /srv/adjudicator/apps/api \
 && chown adj:adj /data

WORKDIR /srv/adjudicator/apps/api
COPY apps/api/requirements.txt ./
RUN pip install -r requirements.txt

COPY apps/api/pyproject.toml apps/api/alembic.ini ./
COPY apps/api/adjudicator ./adjudicator
COPY apps/api/migrations ./migrations
COPY fixtures/harbourline /srv/adjudicator/fixtures/harbourline
COPY fixtures/harbourline-identity /srv/adjudicator/fixtures/harbourline-identity
COPY fixtures/harbourline-requests /srv/adjudicator/fixtures/harbourline-requests
COPY fixtures/harbourline-ca /srv/adjudicator/fixtures/harbourline-ca
COPY fixtures/harbourline-posture /srv/adjudicator/fixtures/harbourline-posture
COPY fixtures/harbourline-policy /srv/adjudicator/fixtures/harbourline-policy
COPY fixtures/harbourline-documents /srv/adjudicator/fixtures/harbourline-documents
COPY catalogs /srv/adjudicator/catalogs
COPY apps/api/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN pip install --no-deps -e . && chmod 0755 /usr/local/bin/docker-entrypoint.sh

USER adj
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
