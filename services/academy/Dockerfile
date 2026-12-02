# syntax=docker/dockerfile:1
# Code Injection Range: NexaFlow Security Academy (training dashboard).
# Build context: app/ (lab manifests, walkthroughs, docs and the lab workers' sources are baked in so the
# dashboard can show objectives, walkthroughs and the vulnerable / secure implementations).
#   docker build -f services/academy/Dockerfile -t nexaflow-codeinj-range/academy:1.0 .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY services/academy/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt \
 && groupadd -g 10001 academy && useradd -u 10001 -g 10001 -M -d /srv/academy -s /usr/sbin/nologin academy

WORKDIR /srv/academy
COPY services/academy/academy /srv/academy/academy
COPY services/academy/tests /srv/academy/tests
# Lab manifests, docs and worker sources (read-only text for the code view; never executed here). Copied
# through a bind mount so the build works while a folder is still missing; vendor/, node_modules/ and
# target/ are left out.
RUN --mount=type=bind,source=.,target=/mnt/ctx \
    mkdir -p /srv/labs /srv/docs /srv/sources /data && \
    if [ -d /mnt/ctx/labs ]; then cp -r /mnt/ctx/labs/. /srv/labs/; fi && \
    if [ -d /mnt/ctx/docs ]; then cp -r /mnt/ctx/docs/. /srv/docs/; fi && \
    cd /mnt/ctx && for d in services/worker-python services/worker-php services/worker-java services/worker-node; do \
      [ -d "$d" ] || continue; \
      find "$d" -type f \( -name '*.py' -o -name '*.php' -o -name '*.java' -o -name '*.js' -o -name '*.cjs' \
        -o -name '*.mjs' -o -name '*.twig' -o -name '*.ftl' -o -name '*.ftlh' -o -name '*.html' \) \
        -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/target/*' \
        -not -path '*/__pycache__/*' -exec cp --parents {} /srv/sources/ \; ; \
    done && \
    chown 10001:10001 /data && chmod -R a+rX /srv/academy /srv/labs /srv/docs /srv/sources

ENV LABS_DIR=/srv/labs \
    DOCS_DIR=/srv/docs \
    SOURCES_DIR=/srv/sources \
    DATABASE_PATH=/data/academy.db

USER 10001:10001
EXPOSE 8100
VOLUME ["/data"]
# Threaded workers: every open academy or NexaFlow page keeps one /__solve/events stream open.
CMD ["gunicorn", "--bind", "0.0.0.0:8100", "--workers", "2", "--threads", "32", "--timeout", "120", \
     "--worker-tmp-dir", "/tmp", "--access-logfile", "-", "academy.wsgi:app"]
