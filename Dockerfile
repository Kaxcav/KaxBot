FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    KAXBOT_DATA_PATH=/data

# git: Downloader cog repositories. JRE 17: managed Lavalink node for the Audio cog.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . .
RUN pip install ".[postgres,ai]" \
    && install -m 0755 docker/entrypoint.sh /usr/local/bin/kaxbot-entrypoint \
    && rm -rf /app/*

WORKDIR /data
ENTRYPOINT ["kaxbot-entrypoint"]
