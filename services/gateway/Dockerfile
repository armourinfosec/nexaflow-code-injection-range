# Gateway for NexaFlow (8080) and the Academy (8090). The configuration is baked into the image,
# so the range needs no bind mounts. Runs as the unprivileged nginx user (uid 101).
FROM nginx:1.27-alpine
COPY services/gateway/nginx.conf /etc/nginx/nginx.conf
RUN nginx -t -c /etc/nginx/nginx.conf 2>&1 | grep -v "host not found" || true
USER 101:101
EXPOSE 8080 8090
ENTRYPOINT ["nginx", "-g", "daemon off;"]
