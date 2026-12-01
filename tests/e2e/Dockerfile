# End-to-end tests: every lab exploited through NexaFlow (via the gateway), then blocked on the
# patched build; isolation probes from inside each runtime; branding and realism checks.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir pytest==8.3.4 requests==2.32.3 PyYAML==6.0.2
COPY labs /srv/labs
COPY tests/e2e /srv/e2e
WORKDIR /srv/e2e
USER 10001:10001
ENTRYPOINT ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q", "/srv/e2e"]
