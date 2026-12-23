FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    HOST=0.0.0.0 \
    STORAGE_DIR=/app/storage \
    YTDLP_JS_RUNTIME=auto \
    DENO_INSTALL=/usr/local \
    PATH="/usr/local/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    unzip \
    ca-certificates \
    curl \
    && curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y \
    && deno --version \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade -r requirements.txt \
    && yt-dlp --version \
    && python3 -c "import yt_dlp, curl_cffi; print('yt-dlp:', yt_dlp.version.__version__, 'curl_cffi:', curl_cffi.__version__)"

COPY app ./app
COPY .env.example ./.env.example
# Copies cookies.txt into /app/cookies.txt if present in repo without failing if omitted
COPY cookies.tx[t] ./

RUN mkdir -p /app/storage/tmp /app/storage/mp3

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD sh -c "curl -fsS http://127.0.0.1:${PORT:-8000}/api/health || exit 1"

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
