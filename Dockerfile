FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Build deps for telegram-bot-api server + ffmpeg for yt-dlp HD merges
RUN apt-get update && apt-get install -y --no-install-recommends \
    g++ cmake libssl-dev zlib1g-dev libreadline-dev \
    ffmpeg ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

# Build official Telegram Bot API Server (local, up to 2GB upload)
RUN git clone --depth 1 https://github.com/tdlib/telegram-bot-api.git /tmp/tgapi \
    && cd /tmp/tgapi \
    && cmake -B build \
    && cmake --build build -j$(nproc) \
    && cp build/telegram-bot-api /usr/local/bin/telegram-bot-api \
    && rm -rf /tmp/tgapi

RUN apt-get purge -y --auto-remove g++ cmake git \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .
COPY start.sh .
RUN chmod +x start.sh

ENV DATA_DIR=/data \
    LOCAL_API_PORT=8081

EXPOSE ${LOCAL_API_PORT}

CMD ["./start.sh"]
