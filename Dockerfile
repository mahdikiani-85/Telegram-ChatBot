FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install everything we need in one shot
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    cmake \
    make \
    g++ \
    libssl-dev \
    zlib1g-dev \
    libreadline-dev \
    ffmpeg \
    ca-certificates \
    git \
    && rm -rf /var/lib/apt/lists/*

# Build official Telegram Bot API Server
RUN git clone --depth 1 https://github.com/tdlib/telegram-bot-api.git /tmp/tgapi \
    && cd /tmp/tgapi \
    && mkdir -p build \
    && cd build \
    && cmake .. \
    && make -j$(nproc) \
    && cp telegram-bot-api /usr/local/bin/telegram-bot-api \
    && rm -rf /tmp/tgapi

# Clean up build tools to shrink image
RUN apt-get purge -y --auto-remove build-essential cmake make git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .
COPY start.sh .
RUN chmod +x start.sh

ENV DATA_DIR=/data \
    LOCAL_API_PORT=8081

EXPOSE 8081

CMD ["./start.sh"]
