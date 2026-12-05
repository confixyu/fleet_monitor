# Backend image for the four processes (ADR-018). Build context: the repository root.
#   docker build -f services/backend/Dockerfile --target service  -t fleet-backend .
#   docker build -f services/backend/Dockerfile --target migrator -t fleet-migrator .
#
# `service` carries only src/ and the runtime dependencies. `migrator` adds the `migrate`
# dependency group (Alembic, SQLAlchemy) and infra/db/. Neither carries scripts/, so the
# device signing key tooling can never ship inside a service image (ADR-017, control I3).

ARG PYTHON_IMAGE=python:3.13.18-slim-trixie
ARG UV_VERSION=0.13.7
ARG APP_UID=10001

# uv comes from its official image (tag checked to exist: ghcr.io/astral-sh/uv:0.13.7), not from
# `pip install`, which would pull a wheel and its resolver at build time without a hash.
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# ---------------------------------------------------------------------------
# Build stages: dependencies resolved from the lockfile; build tools stay here.
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS builder-base
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY services/backend/pyproject.toml services/backend/uv.lock ./

FROM builder-base AS builder-service
RUN uv sync --frozen --no-dev --no-group migrate --no-install-project

FROM builder-base AS builder-migrator
RUN uv sync --frozen --no-dev --group migrate --no-install-project

# ---------------------------------------------------------------------------
# Runtime base: non-root user with a fixed UID.
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime-base
ARG APP_UID
RUN useradd --system --uid ${APP_UID} --no-create-home --shell /usr/sbin/nologin fleet
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
USER ${APP_UID}

FROM runtime-base AS service
ENV PYTHONPATH=/app/src
COPY --from=builder-service --chown=${APP_UID} /app/.venv /app/.venv
COPY --chown=${APP_UID} services/backend/src /app/src

FROM runtime-base AS migrator
COPY --from=builder-migrator --chown=${APP_UID} /app/.venv /app/.venv
COPY --chown=${APP_UID} infra/db /app/infra/db
CMD ["alembic", "-c", "infra/db/alembic.ini", "upgrade", "head"]
