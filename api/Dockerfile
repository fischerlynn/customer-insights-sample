# syntax=docker/dockerfile:1
# Insights API. The same image runs the API and the one-shot migrate job.

FROM ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
# Third-party dependencies first: this layer only changes when the lock does.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --frozen --no-dev --extra anthropic --extra azure --no-install-project
# README.md is the package's declared readme, which the build backend reads.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# --no-editable installs the package into the venv, so the runtime stage needs
# only the venv and never sees the build context.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra anthropic --extra azure --no-editable

# The uv image above is built on this one, so the venv's interpreter path
# (/usr/local/bin/python3) is identical. No compilers or uv in this stage.
FROM python:3.13-slim-bookworm
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
# Liveness only (/readyz also checks the database). Python's urllib, because
# the slim image has no curl and adding it would only widen the attack surface.
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s --start-interval=1s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["uvicorn", "insights_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
