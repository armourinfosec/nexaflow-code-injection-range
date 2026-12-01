# syntax=docker/dockerfile:1
# NexaFlow Code Injection Range: validator (lab state, completion rules, worker seeding, resets).
# Build context: app/ (the lab manifests are baked in).
#   docker build -f services/validator/Dockerfile -t nexaflow-codeinj-range/validator:1.0 .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY services/validator/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt \
 && groupadd -g 10001 validator && useradd -u 10001 -g 10001 -M -d /srv/validator -s /usr/sbin/nologin validator

WORKDIR /srv/validator
COPY services/validator/validator /srv/validator/validator
COPY services/validator/tests /srv/validator/tests
# Lab manifests (copied through a bind mount so the build works before labs/ exists).
RUN --mount=type=bind,source=.,target=/mnt/ctx \
    mkdir -p /srv/labs /data && \
    if [ -d /mnt/ctx/labs ]; then cp -r /mnt/ctx/labs/. /srv/labs/; fi && \
    chown 10001:10001 /data && chmod -R a+rX /srv/validator /srv/labs

ENV LABS_DIR=/srv/labs \
    DATABASE_PATH=/data/validator.db

USER 10001:10001
EXPOSE 7100
VOLUME ["/data"]
CMD ["gunicorn", "--bind", "0.0.0.0:7100", "--workers", "1", "--threads", "8", "--timeout", "120", \
     "--worker-tmp-dir", "/tmp", "--access-logfile", "-", "validator.wsgi:app"]
