FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install build tools, ffmpeg, and git
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake make g++ gperf \
    libssl-dev zlib1g-dev libreadline-dev \
    ffmpeg ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

# Clone with --recursive to get submodules (td/)
RUN git clone --recursive --depth 1 \
    https://github.com/tdlib/telegram-bot-api.git /tmp/tgapi

# Build
RUN cd /tmp/tgapi \
    && mkdir -p build \
    && cd build \
    && cmake -DCMAKE_BUILD_TYPE=Release .. \
    && make -j$(nproc) \
    && cp telegram-bot-api /usr/local/bin/telegram-bot-api

# Clean up source and build tools
RUN rm -rf /tmp/tgapi \
    && apt-get purge -y --auto-remove build-essential cmake make git \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .
COPY start.sh .
RUN chmod +x start.sh

ENV DATA_DIR=/data \
    LOCAL_API_PORT=8081

EXPOSE 8081

CMD ["./start.sh"]
