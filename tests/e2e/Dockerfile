# End-to-end tests: every lab exploited through NexaFlow (via the gateway), then blocked on the patched build;
# isolation probes from inside each runtime; branding and realism checks; the solve notification, including a
# real (headless) Chromium for what the learner's browser shows. Debian 12 (bookworm): the base Playwright supports.
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright HOME=/tmp
RUN pip install --no-cache-dir pytest==8.3.4 requests==2.32.3 PyYAML==6.0.2 playwright==1.49.1 \
 && playwright install --with-deps chromium \
 && chmod -R a+rX /ms-playwright \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir defusedxml==0.7.1
COPY labs /srv/labs
COPY tests/e2e /srv/e2e
WORKDIR /srv/e2e
USER 10001:10001
ENTRYPOINT ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q", "/srv/e2e"]
