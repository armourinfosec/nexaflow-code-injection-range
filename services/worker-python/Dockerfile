# NexaFlow rendering and rules worker (Python 3.12: Jinja2, Django templates, rule evaluation).
# One container per lab; LAB_MODULE selects the lab. Runs as uid 10001 on a read-only root.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    WORKER_STATE_DIR=/srv/worker

RUN groupadd -g 10001 svc-worker \
 && useradd -u 10001 -g 10001 -M -d /srv/worker -s /usr/sbin/nologin svc-worker

COPY services/worker-python/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm -f /tmp/requirements.txt

WORKDIR /opt/worker
COPY services/worker-python/nexaflow_worker ./nexaflow_worker
COPY services/worker-python/tests ./tests
RUN python -m compileall -q nexaflow_worker

USER 10001:10001
EXPOSE 8700
CMD ["python", "-m", "nexaflow_worker"]
