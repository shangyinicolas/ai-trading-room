# One image for every ai-trader process; compose picks the process with
# `command` (docs/docker.md). CI builds it and starts the sim profile.
#
# Build:  docker compose --profile sim build
# Never in the image: .env, config/local, data, .git, .venv, node_modules
# (.dockerignore enforces it; the build only copies the folders listed below).

# ---- Stage 1: the web page (web/dist) ------------------------------------
FROM node:24.13.0-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
# Not `npm ci`: the lock file lacks two optional packages Linux wants, so it is
# refused. `npm install` keeps every locked version and adds only those.
RUN npm install --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- Stage 2: Python runtime ---------------------------------------------
FROM python:3.12.10-slim-bookworm AS runtime

LABEL org.opencontainers.image.title="ai-trader" \
      org.opencontainers.image.description="Multi-agent trading meeting room: backend, broker gateway and guard from one image" \
      org.opencontainers.image.base.name="python:3.12.10-slim-bookworm"

# The scheduler works in America/New_York internally; TZ is set explicitly so
# logs and any naive local-time call agree with the host's expectation.
ENV TZ=America/New_York \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend ./backend
COPY core ./core
COPY guard ./guard
COPY mcp_servers ./mcp_servers
COPY meeting ./meeting
COPY newswatch ./newswatch
COPY notify ./notify
COPY reflection ./reflection
COPY trackrecord ./trackrecord
COPY strategylab ./strategylab
COPY scheduler ./scheduler
COPY sim ./sim
COPY sizing ./sizing
COPY universe ./universe
COPY prompts ./prompts
COPY skills ./skills
COPY config ./config
COPY --from=web /web/dist ./web/dist

# /app/data is the only writable data path; a named volume mounted there
# inherits this ownership. config/local is mounted at run time.
RUN mkdir -p /app/data /app/config/local \
    && chown -R app:app /app/data /app/config

USER app

EXPOSE 8000

CMD ["python", "-m", "backend"]
