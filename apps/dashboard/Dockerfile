# Operator dashboard image (design decision 6). Build context: apps/dashboard.
#   docker build -t fleet-dashboard apps/dashboard
# Stage 1 compiles the SPA; stage 2 only serves static files and proxies /v1/ to fleet-api.

ARG NODE_IMAGE=node:24.22.2-alpine
ARG NGINX_IMAGE=nginx:1.27-alpine
ARG PNPM_VERSION=12.26.0

FROM ${NODE_IMAGE} AS build
ARG PNPM_VERSION
RUN npm install --global pnpm@${PNPM_VERSION}
WORKDIR /app
# Manifests first so the dependency layer is cached until the lockfile changes.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM ${NGINX_IMAGE} AS serve
# Replaces the stock configuration: no `user` directive, pid and temp paths under /tmp (a tmpfs
# writable by uid 101), port 8080 (an unprivileged user cannot bind 80).
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /app/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
