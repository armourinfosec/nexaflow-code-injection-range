# NexaFlow web application and background job runner.
# Build context: repository root (app/).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --gid 10001 nexaflow \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin nexaflow

COPY services/web/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /srv/web
COPY services/web/nexaflow ./nexaflow
COPY services/web/tests ./tests
COPY services/db/init ./db
RUN python -m compileall -q nexaflow && chmod -R a-w /srv/web

USER 10001:10001
EXPOSE 8000 9000

# Port 8000 serves NexaFlow; port 9000 serves only /internal/* and is never published.
CMD ["gunicorn", "-w", "2", "--threads", "8", "-b", "0.0.0.0:8000", "-b", "0.0.0.0:9000", "--timeout", "90", \
     "--graceful-timeout", "10", "--worker-tmp-dir", "/tmp", "--access-logfile", "-", "nexaflow.wsgi:app"]
