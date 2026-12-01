# The citizen assistant (apps/assistant) as one container: the chat page and its API on $PORT (default 8000).
#
#   docker build -t mbn-assistant .
#   docker run --rm -p 127.0.0.1:8000:8000 --env-file .env mbn-assistant        # then http://127.0.0.1:8000
#   docker run --rm -p 127.0.0.1:8000:8000 -e ASSISTANT_PROVIDER=offline mbn-assistant   # no key needed
#
# The key is never in the image: .dockerignore leaves out .env, and the key comes in at run time (--env-file or the
# host's secret settings). The image holds the code and the published data in data/, not the raw portal downloads.

# --- build: install the locked dependencies, then the workspace (mbn, datagovma, mbn-assistant) -----------------
FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Dependencies first (cached until uv.lock or a pyproject changes).
COPY pyproject.toml uv.lock README.md ./
COPY packages/datagovma/pyproject.toml packages/datagovma/README.md packages/datagovma/
COPY apps/assistant/pyproject.toml apps/assistant/README.md apps/assistant/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mbn-assistant --no-install-workspace

# Then the code and the published data.
COPY src/ src/
COPY packages/datagovma/src/ packages/datagovma/src/
COPY apps/assistant/ apps/assistant/
COPY data/ data/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mbn-assistant

# --- run: the same files, no build tools, not as root ---------------------------------------------------------
FROM python:3.12-slim-bookworm
RUN useradd --create-home --uid 1000 app
COPY --from=build /app /app
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    ASSISTANT_PROVIDER=gemini \
    # Hosts put a proxy in front: trust its X-Forwarded-For so the rate limit sees each visitor. The server-wide limit
    # still protects the quota if someone fakes that header.
    FORWARDED_ALLOW_IPS="*"
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=4)"
CMD ["assistant", "web", "--host", "0.0.0.0"]
