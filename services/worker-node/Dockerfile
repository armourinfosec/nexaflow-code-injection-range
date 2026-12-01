# NexaFlow evaluation worker: Node.js 22 (rules-forms, automation-runner).
#
# One container per lab. Runs as uid 10001 with a read-only root; all state lives on the tmpfs
# mounted at /srv/worker. Standard library only: no npm packages are installed.
FROM node:22-bookworm-slim

ENV NODE_ENV=production \
    WORKER_STATE_DIR=/srv/worker \
    PORT=8700

RUN groupadd --gid 10001 svc-worker \
 && useradd --uid 10001 --gid 10001 --home-dir /srv/worker --no-create-home --shell /usr/sbin/nologin svc-worker \
 && rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
           /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack

WORKDIR /opt/worker
COPY services/worker-node/package.json ./package.json
COPY services/worker-node/src ./src
COPY services/worker-node/test ./test
RUN chmod -R a-w /opt/worker

USER 10001:10001
EXPOSE 8700
CMD ["node", "src/server.js"]
