FROM ghcr.io/astral-sh/uv:0.13.16 AS uv
FROM node:26.13.1-bookworm-slim AS admin-ui
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY admin-ui ./admin-ui
COPY contracts/api.d.ts ./contracts/api.d.ts
RUN npm run admin:build

FROM python:3.12.14-slim-trixie AS python-base
WORKDIR /app

FROM python-base AS builder
COPY --from=uv /uv /bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

FROM python-base

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --with-new-pkgs --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --yes --no-cache-dir --disable-pip-version-check --root-user-action=ignore pip

ENV PYTHONUNBUFFERED=1
COPY --from=builder /app/.venv /app/.venv
COPY app ./app
COPY --from=admin-ui /build/app/admin_dist ./app/admin_dist
COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini ./
COPY LICENSE README.md ./
RUN useradd --uid 10001 --create-home miroven && mkdir -p /data/blobs && chown miroven:miroven /data/blobs
USER miroven
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["python", "-m", "app.server"]
