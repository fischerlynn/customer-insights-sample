# syntax=docker/dockerfile:1
# Single-page app served by unprivileged nginx, which also proxies /api to the API.

FROM node:24-bookworm-slim AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# Stable (even-numbered) nginx line. Runs as uid 101 and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.30.6-alpine
# The stock site would otherwise be served alongside ours.
USER root
RUN rm -f /etc/nginx/conf.d/default.conf
USER 101
# Rendered by the image's entrypoint (envsubst) into /etc/nginx/conf.d at start-up.
# The filter keeps envsubst away from nginx's own $variables.
ENV NGINX_ENVSUBST_FILTER="^(API_UPSTREAM|OIDC_AUTHORITY|OIDC_CLIENT_ID|OIDC_AUTHORITY_ORIGIN|BUILD_COMMIT|DEMO_GUIDE_JSON)$" \
    API_UPSTREAM=http://api:8000 \
    OIDC_AUTHORITY=http://localhost:9000 \
    OIDC_CLIENT_ID=insights-web \
    BUILD_COMMIT=local \
    DEMO_GUIDE=off
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
# Sourced by the entrypoint before the templates are rendered.
COPY --chmod=0755 nginx/15-check-web-env.envsh /docker-entrypoint.d/15-check-web-env.envsh
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --start-interval=1s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
