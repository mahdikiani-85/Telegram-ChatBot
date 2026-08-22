#!/usr/bin/env bash
set -euo pipefail

DATA="${DATA_DIR:-/data}"
mkdir -p "$DATA"

# Restore secrets from base64 env vars into the persistent volume
if [ -n "${TG_SESSION_B64:-}" ] && [ ! -f "$DATA/${TG_SESSION_NAME:-yt_uploader}.session" ]; then
    echo "[start.sh] Restoring Pyrogram session from TG_SESSION_B64..."
    echo "$TG_SESSION_B64" | base64 -d > "$DATA/${TG_SESSION_NAME:-yt_uploader}.session"
    chmod 600 "$DATA/${TG_SESSION_NAME:-yt_uploader}.session"
fi

if [ -n "${IG_COOKIES_B64:-}" ] && [ -z "${INSTAGRAM_COOKIES_FILE:-}" ]; then
    echo "[start.sh] Restoring Instagram cookies from IG_COOKIES_B64..."
    echo "$IG_COOKIES_B64" | base64 -d > "$DATA/ig_cookies.txt"
    export INSTAGRAM_COOKIES_FILE="$DATA/ig_cookies.txt"
fi

# Start Telegram Local Bot API Server in background
PORT="${LOCAL_API_PORT:-8081}"
API_ID="${TELEGRAM_BOT_API_ID:-}"
API_HASH="${TELEGRAM_BOT_API_HASH:-}"
DBDIR="$DATA/tgapi_db"
mkdir -p "$DBDIR"

echo "[start.sh] Starting Local Bot API Server on port $PORT..."
telegram-bot-api \
    --phone=$TELEGRAM_TOKEN \
    --api-id=${API_ID:-6} \
    --api-hash=${API_HASH:-7} \
    --http-port="$PORT" \
    --dir="$DBDIR" &
TGAPI_PID=$!

# Wait for the server to be ready
echo "[start.sh] Waiting for Bot API Server to start..."
for i in $(seq 1 30); do
    if curl -sf "http://localhost:$PORT/" > /dev/null 2>&1; then
        echo "[start.sh] Bot API Server is ready ✅"
        break
    fi
    sleep 1
done

# Launch the bot
echo "[start.sh] Launching bot.py..."
exec python /app/bot.py
