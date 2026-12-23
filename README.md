# YouTube to MP3 Converter REST API (Render Persistent & Advanced Edition)

A production-ready REST API built with **Starlette**, **SQLite**, **Uvicorn**, **yt-dlp**, and **FFmpeg (`libmp3lame`)** designed for **Render Persistent Disk** deployments. Converted MP3 files stay stored on the server disk, remain accessible across restarts via SQLite persistence, and can be streamed, cached, trimmed, normalized, batched, listed, or deleted via the API.

> **Compliance & Authorization Notice:** Respect YouTube's Terms of Service, copyright restrictions, and applicable laws. Only process content that the operator or user is legally authorized to download or convert.

---

## Key Features

- **Render Persistent Server Storage (`SQLite` + `Disk`)**: Converted MP3 files are stored in `STORAGE_DIR/mp3` and tracked in `STORAGE_DIR/jobs.db`, surviving restarts and redeploys on Render Persistent Disk (`/var/data/storage`).
- **Smart Deduplication Cache & LRU Quota**: Reuses already-stored MP3s for identical requests (`cached: true`, bypassable with `fresh=true`) and automatically evicts least-recently-accessed files when disk usage reaches `MAX_STORAGE_MB` (plus optional `FILE_TTL_SECONDS` expiry).
- **Audio Trimming & Loudness Normalization**: Optional `start` / `end` timestamps (`MM:SS`, `HH:MM:SS`, or seconds) and EBU R128 loudness normalization (`normalize=true`, `-14 LUFS`).
- **Real `320kbps`, `256kbps`, `192kbps`, `128kbps` MP3 Encoding**: Verified with `ffprobe` and decoder validation before completion, with honest source-bitrate telemetry (`source_audio.quality_note`).
- **Batch Conversions & SSE Live Progress**: Queue multiple URLs via `POST /api/batch` and stream live progress via `GET /api/events/{id}` (`text/event-stream`).
- **Stored Files Library API**: Browse, search, stream (`?inline=1`), download (`Accept-Ranges: bytes`), or delete server-stored MP3s via `/api/files` and `/api/files/{id}`.
- **Render Cloud IP Support & Optional Security**: Supports `YTDLP_COOKIES_B64`, `YTDLP_PROXY`, optional `API_KEYS`, and per-IP sliding-window rate limiting.

---

## Project Structure

```text
youtube-to-mp3-api/
├── app/
│   ├── __init__.py
│   ├── auth.py            # Optional constant-time API key middleware
│   ├── config.py          # Environment, Render URL, & .env configuration loader
│   ├── docs_page.py       # Interactive HTML API docs, SSE tester, & Stored Files UI
│   ├── job_manager.py     # Persistent worker queue, SSE emitter, cache & LRU eviction
│   ├── main.py            # Starlette app factory, middleware, exception handlers
│   ├── media_engine.py    # yt-dlp info/download, cookies_b64, trim/loudnorm, ffprobe verify
│   ├── rate_limiter.py    # Sliding-window per-IP rate limiting middleware
│   ├── routes.py          # REST endpoints, batch, SSE, Stored Files API, Range downloads
│   ├── storage_db.py      # SQLite persistence repository for jobs & stored MP3s
│   └── validators.py      # YouTube URL/ID parser, bitrate/timestamp validators
├── api/
│   └── gateway.mjs        # Optional Vercel serverless API gateway forwarding /api/*
├── public/
│   └── index.html         # Static docs UI for Vercel CDN
├── examples/
│   ├── client_example.js
│   ├── client_example.php
│   ├── client_example.py
│   └── test_api.sh
├── tests/
│   ├── test_api.py
│   ├── test_media_engine.py
│   ├── test_rate_limiter.py
│   ├── test_validators.py
│   └── test_vercel_gateway.mjs
├── .env.example
├── .gitignore
├── .vercelignore
├── cookies.txt.example
├── Dockerfile
├── docker-compose.yml
├── render.yaml            # Render Docker blueprint with 10 GB Persistent Disk
├── requirements.txt
├── vercel.json
└── README.md
```

---

## Prerequisites & FFmpeg Installation

### Termux (Android)

```bash
pkg update
pkg install -y ffmpeg python-yt-dlp nodejs
```

### Ubuntu / Debian

```bash
sudo apt update
sudo apt install -y ffmpeg python3 python3-venv python3-pip nodejs
```

### macOS (Homebrew)

```bash
brew install ffmpeg python node yt-dlp
```

### Windows

```powershell
winget install Gyan.FFmpeg
winget install yt-dlp.yt-dlp
```

---

## Quick Start (Local Setup)

```bash
cd youtube-to-mp3-api
cp .env.example .env

# Standard Linux / macOS:
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Termux (inherits pkg-installed python-yt-dlp):
python3 -m venv --system-site-packages .venv
.venv/bin/pip install starlette uvicorn python-dotenv httpx pytest

# Run server:
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Open `http://127.0.0.1:8000/` for the interactive API docs, SSE progress tester, and Stored MP3 Files library.

---

## API Endpoints Overview

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` or `/docs` | Interactive API Docs, SSE Tester, & Server Stored Files UI |
| `GET` | `/api/health` | Service health, FFmpeg/yt-dlp checks, Render disk usage |
| `GET` | `/api/info?url=...` | Video metadata and available audio formats |
| `GET` / `POST` | `/api/convert` | Convert & store MP3 (`url`, `quality`, `async`, `start`, `end`, `normalize`, `fresh`) |
| `POST` | `/api/batch` | Queue multiple conversions in one JSON request |
| `GET` | `/api/batch/{id}` | Poll combined batch progress and item results |
| `GET` | `/api/status/{id}` | Check conversion status (`pending`, `processing`, `completed`, `failed`) |
| `GET` | `/api/events/{id}` | Live Server-Sent Events (`text/event-stream`) job progress |
| `GET` | `/api/download/{id}` | Download MP3 (`?inline=1` streams inline, supports HTTP `Range` `206`) |
| `GET` | `/api/files` | List/search MP3 files stored on server (`?q=`, `?quality=`, `?limit=`, `?offset=`) |
| `GET` / `DELETE` | `/api/files/{id}` | Inspect or delete a stored MP3 from server disk |
| `GET` | `/api/jobs` | List recent and active jobs from SQLite |

---

## Deploying to Render (Recommended)

`render.yaml` is pre-configured for **Render Starter** using Docker + a **10 GB Persistent Disk** mounted at `/var/data/storage`, **Deno** JS runtime, and `yt-dlp[default,curl-cffi]`:

1. Push this repository to GitHub/GitLab.
2. In the **Render Dashboard**, choose **New → Blueprint** and select your repository (Render reads `render.yaml` automatically).
3. If updating an existing Render service, click **Manual Deploy → Clear Build Cache & Deploy** so Docker installs `Deno` + `yt-dlp[default,curl-cffi]`.
4. Render automatically exposes your HTTPS URL (for example `https://youtube-to-mp3-api.onrender.com`) and sets `RENDER_EXTERNAL_URL` so `direct_url` in JSON responses points directly to your Render server.
5. **YouTube `cookies.txt` for Cloud / Render IPs:**
   Render datacenter IPs often require YouTube session cookies to avoid `"Failed to extract any player response"` or bot checks. You can provide Netscape-format cookies in **any** of three ways (auto-detected by the server):
   - **Recommended (Secure):** In **Render → Environment → Secret Files**, create `/etc/secrets/cookies.txt` with your exported Netscape cookies (see `cookies.txt.example` for format). Never commit real cookies to a **public** GitHub repo!
   - **Environment Variable:** Base64-encode your `cookies.txt` (`base64 -w 0 cookies.txt`) and set `YTDLP_COOKIES_B64` in **Render → Environment**.
   - **Private GitHub Repo:** If your repo is private and you remove `cookies.txt` from `.gitignore`, placing `cookies.txt` in the repo root automatically copies it into `/app/cookies.txt` during Docker build.
   - Verify active status via `GET /api/health` (`"cookies_configured": true`, `"js_runtime": "deno"`).
6. **Optional API Protection:** Set `API_KEYS=your-secret-key` in Render Environment Variables to require `X-API-Key`, `Authorization: Bearer ...`, or `?api_key=...` on `/api/*` endpoints (leaving `/api/health` and `/` accessible).

> **Note on Render Free vs Starter:** Render Free tier does not support Persistent Disks (its local storage resets whenever the instance spins down). For permanent server-side MP3 storage across restarts, use Render Starter (or higher) with the `disk:` mount already defined in `render.yaml`. Also keep `--workers 1` so SSE subscribers and rate limiting stay consistent within one ASGI process.

---

## Testing

```bash
.venv/bin/pytest -v
node --test tests/test_vercel_gateway.mjs
```
