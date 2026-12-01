# NexaFlow PHP worker (render-mail, render-campaigns, calc-reports).
# Build context: the repository root (app/).
FROM composer:2 AS vendor
WORKDIR /build
COPY services/worker-php/composer.json services/worker-php/composer.lock ./
RUN composer install --no-dev --no-interaction --no-progress --prefer-dist --no-scripts --optimize-autoloader

FROM php:8.3-cli
# Unprivileged service account; the container also runs with user 10001:10001.
RUN groupadd --gid 10001 svc-render \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /srv/worker --shell /usr/sbin/nologin svc-render
WORKDIR /opt/worker
COPY --from=vendor /build/vendor ./vendor
COPY services/worker-php/src ./src
COPY services/worker-php/tests ./tests
RUN chmod -R a=rX /opt/worker
ENV WORKER_STATE_DIR=/srv/worker \
    PHP_CLI_SERVER_WORKERS=4
USER 10001:10001
EXPOSE 8700
CMD ["php", "-d", "memory_limit=96M", "-d", "display_errors=0", "-d", "expose_php=0", "-d", "variables_order=EGPCS", "-S", "0.0.0.0:8700", "src/server.php"]
