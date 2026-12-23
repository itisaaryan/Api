"""Self-contained HTML API documentation page, SSE tester, and Render Stored Files UI."""

from __future__ import annotations

from html import escape


def render_docs_html(base_url: str = "http://localhost:8000") -> str:
    """Render the API documentation and server library HTML page."""
    safe_base = escape(base_url, quote=True)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>YouTube to MP3 Converter REST API — Render Persistent &amp; Advanced Docs</title>
  <style>
    :root {{
      --bg: #0b0f17;
      --surface: #121826;
      --surface-2: #192234;
      --border: #25324a;
      --text: #e6edf7;
      --muted: #93a4bf;
      --accent: #3b82f6;
      --accent-2: #10b981;
      --warn: #f59e0b;
      --danger: #ef4444;
      --code-bg: #090d14;
      --radius: 10px;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.6;
    }}
    header {{
      border-bottom: 1px solid var(--border);
      background: linear-gradient(180deg, #101725 0%, var(--bg) 100%);
      padding: 2.2rem 1.5rem 1.8rem;
    }}
    .container {{ max-width: 1080px; margin: 0 auto; padding: 0 1rem; }}
    .badge-row {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.85rem; }}
    .badge {{
      display: inline-block;
      font-size: 0.78rem;
      font-weight: 600;
      padding: 0.2rem 0.6rem;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--muted);
    }}
    .badge.ok {{ border-color: rgba(16,185,129,0.45); color: #34d399; }}
    .badge.accent {{ border-color: rgba(59,130,246,0.45); color: #60a5fa; }}
    h1 {{ margin: 0 0 0.5rem; font-size: clamp(1.7rem, 3vw, 2.25rem); letter-spacing: -0.02em; }}
    h2 {{ margin: 2.2rem 0 0.85rem; font-size: 1.32rem; border-bottom: 1px solid var(--border); padding-bottom: 0.45rem; }}
    h3 {{ margin: 1.15rem 0 0.45rem; font-size: 1.02rem; color: #c7d6ec; }}
    p, li {{ color: var(--muted); }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      background: var(--code-bg);
      border: 1px solid var(--border);
      padding: 0.1rem 0.38rem;
      border-radius: 5px;
      font-size: 0.88em;
      color: #dbeafe;
    }}
    pre {{
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1rem;
      overflow-x: auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.85rem;
      line-height: 1.5;
      color: #d6e4ff;
      margin: 0.5rem 0 1rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 1.2rem;
      margin-bottom: 1rem;
    }}
    .notice {{
      background: rgba(245, 158, 11, 0.08);
      border: 1px solid rgba(245, 158, 11, 0.35);
      border-radius: var(--radius);
      padding: 0.85rem 1.05rem;
      margin-top: 1rem;
      color: #fde68a;
      font-size: 0.92rem;
    }}
    .endpoint-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.6rem;
      margin-bottom: 0.6rem;
    }}
    .method {{
      background: rgba(16, 185, 129, 0.16);
      color: #34d399;
      border: 1px solid rgba(16, 185, 129, 0.4);
      padding: 0.18rem 0.55rem;
      border-radius: 6px;
      font-weight: 700;
      font-size: 0.78rem;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .method.post {{
      background: rgba(59, 130, 246, 0.16);
      color: #60a5fa;
      border-color: rgba(59, 130, 246, 0.4);
    }}
    .method.delete {{
      background: rgba(239, 68, 68, 0.16);
      color: #f87171;
      border-color: rgba(239, 68, 68, 0.4);
    }}
    .path {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 1rem;
      font-weight: 600;
      color: var(--text);
    }}
    table {{ width: 100%; border-collapse: collapse; margin: 0.6rem 0 1rem; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.6rem 0.75rem; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ color: var(--text); font-weight: 600; background: var(--surface-2); }}
    td {{ color: var(--muted); }}
    .tabs {{ display: flex; gap: 0.5rem; margin-bottom: 0.5rem; flex-wrap: wrap; }}
    .tab-btn {{
      background: var(--surface-2);
      color: var(--muted);
      border: 1px solid var(--border);
      padding: 0.45rem 0.9rem;
      border-radius: 8px;
      cursor: pointer;
      font-weight: 600;
      font-size: 0.88rem;
    }}
    .tab-btn.active {{
      background: var(--accent);
      color: #fff;
      border-color: var(--accent);
    }}
    .tab-panel {{ display: none; }}
    .tab-panel.active {{ display: block; }}
    .tester-grid {{ display: grid; grid-template-columns: 2fr 1fr 1fr 1fr; gap: 0.65rem; align-items: end; }}
    .tester-options {{ display: flex; flex-wrap: wrap; gap: 1rem; align-items: center; margin-top: 0.75rem; }}
    @media (max-width: 780px) {{ .tester-grid {{ grid-template-columns: 1fr; }} }}
    label {{ display: block; font-size: 0.84rem; color: var(--muted); margin-bottom: 0.28rem; }}
    .inline-check {{ display: inline-flex; align-items: center; gap: 0.4rem; margin: 0; font-size: 0.88rem; color: var(--text); cursor: pointer; }}
    .inline-check input {{ width: auto; }}
    input, select {{
      width: 100%;
      padding: 0.58rem 0.72rem;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--code-bg);
      color: var(--text);
      font-size: 0.92rem;
    }}
    button.primary {{
      background: var(--accent);
      color: #fff;
      border: none;
      padding: 0.62rem 1rem;
      border-radius: 8px;
      font-weight: 600;
      cursor: pointer;
    }}
    button.secondary {{
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 0.62rem 1rem;
      border-radius: 8px;
      font-weight: 600;
      cursor: pointer;
    }}
    button.danger {{
      background: rgba(239, 68, 68, 0.16);
      color: #fca5a5;
      border: 1px solid rgba(239, 68, 68, 0.4);
      padding: 0.42rem 0.75rem;
      border-radius: 7px;
      font-weight: 600;
      cursor: pointer;
      font-size: 0.84rem;
    }}
    .progress-track {{
      height: 8px;
      border-radius: 999px;
      background: var(--code-bg);
      border: 1px solid var(--border);
      overflow: hidden;
      margin: 0.5rem 0;
    }}
    .progress-bar {{
      height: 100%;
      width: 0%;
      background: linear-gradient(90deg, var(--accent), var(--accent-2));
      transition: width 0.25s ease;
    }}
    .result-box {{ margin-top: 1rem; display: none; }}
    .result-box.visible {{ display: block; }}
    .download-link {{
      display: inline-block;
      background: var(--accent-2);
      color: #06281e;
      font-weight: 700;
      padding: 0.48rem 0.9rem;
      border-radius: 8px;
      text-decoration: none;
      font-size: 0.88rem;
    }}
    .file-item {{
      border: 1px solid var(--border);
      background: var(--surface-2);
      border-radius: 8px;
      padding: 0.85rem;
      margin-top: 0.65rem;
    }}
    .file-item-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.5rem;
    }}
    .file-actions {{ display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin-top: 0.55rem; }}
    footer {{
      margin: 3rem 0 2rem;
      padding-top: 1rem;
      border-top: 1px solid var(--border);
      color: var(--muted);
      font-size: 0.86rem;
    }}
  </style>
</head>
<body>
  <header>
    <div class="container">
      <div class="badge-row">
        <span class="badge ok">Render Persistent Storage</span>
        <span class="badge accent">FFmpeg libmp3lame · Up to 320kbps</span>
        <span class="badge">SQLite · Smart Cache · SSE · Batch · Trim &amp; Normalize</span>
      </div>
      <h1>YouTube to MP3 Converter REST API</h1>
      <p>
        Production-ready API for Render &amp; Docker that converts YouTube URLs or video IDs into verified MP3 files,
        stores them on the server disk with SQLite metadata tracking, and serves direct Range-capable download links.
        Base URL: <code class="base-url-text">{safe_base}</code>
      </p>
      <div class="notice">
        <strong>Usage &amp; Compliance Notice:</strong> Only process content that you own or are legally authorized to download and convert under YouTube&apos;s Terms of Service and applicable copyright law.
      </div>
    </div>
  </header>

  <main class="container">
    <h2>Interactive API Tester (SSE Live Progress)</h2>
    <div class="card">
      <div class="tester-grid">
        <div>
          <label for="api-url-input">YouTube URL or Video ID</label>
          <input id="api-url-input" type="text" placeholder="https://www.youtube.com/watch?v=jNQXAC9IVRw or jNQXAC9IVRw" />
        </div>
        <div>
          <label for="api-quality-select">Bitrate</label>
          <select id="api-quality-select">
            <option value="320" selected>320 kbps</option>
            <option value="256">256 kbps</option>
            <option value="192">192 kbps</option>
            <option value="128">128 kbps</option>
          </select>
        </div>
        <div>
          <label for="api-start-input">Trim Start (optional)</label>
          <input id="api-start-input" type="text" placeholder="00:00 or 10" />
        </div>
        <div>
          <label for="api-end-input">Trim End (optional)</label>
          <input id="api-end-input" type="text" placeholder="00:30 or 45" />
        </div>
      </div>
      <div class="tester-options">
        <label class="inline-check"><input id="opt-normalize" type="checkbox" /> Normalize (-14 LUFS)</label>
        <label class="inline-check"><input id="opt-fresh" type="checkbox" /> Bypass Cache (fresh)</label>
        <div style="flex:1; min-width:180px;">
          <input id="api-key-input" type="password" placeholder="Optional X-API-Key (if enabled on server)" />
        </div>
        <div style="display:flex; gap:0.5rem;">
          <button class="secondary" type="button" id="btn-info">Fetch Info</button>
          <button class="primary" type="button" id="btn-convert">Convert &amp; Store MP3</button>
        </div>
      </div>
      <div id="tester-result" class="result-box">
        <div id="tester-status" style="font-size:0.92rem; color:#93c5fd;"></div>
        <div class="progress-track"><div id="tester-progress" class="progress-bar"></div></div>
        <div id="tester-download-area"></div>
        <pre id="tester-json"></pre>
      </div>
    </div>

    <h2>Stored MP3 Files on Server</h2>
    <div class="card">
      <div style="display:flex; flex-wrap:wrap; gap:0.65rem; align-items:center; justify-content:space-between;">
        <div id="library-summary" style="color:var(--muted); font-size:0.92rem;">Loading server library...</div>
        <div style="display:flex; gap:0.5rem; flex:1; max-width:420px;">
          <input id="library-search" type="text" placeholder="Search title, channel, or video ID..." />
          <button class="secondary" type="button" id="btn-refresh-library">Refresh</button>
        </div>
      </div>
      <div id="library-list"></div>
    </div>

    <h2>API Endpoints</h2>

    <div class="card">
      <div class="endpoint-head">
        <span class="method">GET</span>
        <span class="method post">POST</span>
        <span class="path">/api/convert</span>
      </div>
      <p>Extract source audio, encode to MP3 (with optional trimming and EBU R128 loudness normalization), store permanently on the server disk, and return a direct download URL.</p>
      <table>
        <thead>
          <tr><th>Parameter</th><th>Type</th><th>Required</th><th>Description</th></tr>
        </thead>
        <tbody>
          <tr><td><code>url</code></td><td>string</td><td>Yes</td><td>YouTube URL or 11-character video ID.</td></tr>
          <tr><td><code>quality</code></td><td>string | int</td><td>No</td><td>Bitrate: <code>320</code> (default), <code>256</code>, <code>192</code>, or <code>128</code>.</td></tr>
          <tr><td><code>async</code></td><td>boolean</td><td>No</td><td>Default <code>false</code>. Set <code>true</code> for immediate <code>202 Accepted</code> + <code>job_id</code>.</td></tr>
          <tr><td><code>start</code> / <code>end</code></td><td>string | number</td><td>No</td><td>Optional trim timestamps in seconds, <code>MM:SS</code>, or <code>HH:MM:SS</code>.</td></tr>
          <tr><td><code>normalize</code></td><td>boolean</td><td>No</td><td>Apply FFmpeg <code>loudnorm</code> (-14 LUFS) normalization.</td></tr>
          <tr><td><code>fresh</code></td><td>boolean</td><td>No</td><td>Set <code>true</code> to bypass stored server cache and re-encode.</td></tr>
        </tbody>
      </table>
      <h3>Example Request</h3>
      <pre>GET <span class="base-url-text">{safe_base}</span>/api/convert?url=https://www.youtube.com/watch?v=jNQXAC9IVRw&amp;quality=320</pre>
      <h3>Success Response (200 OK)</h3>
      <pre>{{
  "status": "success",
  "message": "Audio converted successfully",
  "data": {{
    "job_id": "aB3dEf7GhI9j",
    "title": "Me at the zoo",
    "video_id": "jNQXAC9IVRw",
    "channel": "jawed",
    "duration_seconds": 19,
    "thumbnail": "https://i.ytimg.com/vi/jNQXAC9IVRw/hqdefault.jpg",
    "format": "mp3",
    "quality": "320kbps",
    "filesize": "744.5 KB",
    "filesize_bytes": 762366,
    "download_url": "/api/download/aB3dEf7GhI9j",
    "stream_url": "/api/download/aB3dEf7GhI9j?inline=1",
    "direct_url": "{safe_base}/api/download/aB3dEf7GhI9j",
    "status_url": "/api/status/aB3dEf7GhI9j",
    "stored_on_server": true,
    "cached": false,
    "download_count": 0
  }}
}}</pre>
    </div>

    <div class="card">
      <div class="endpoint-head">
        <span class="method post">POST</span>
        <span class="path">/api/batch</span>
        <span class="method">GET</span>
        <span class="path">/api/batch/{{id}}</span>
      </div>
      <p>Queue up to <code>MAX_BATCH_SIZE</code> (default 10) YouTube conversions in one JSON request and track combined batch progress.</p>
      <pre>POST <span class="base-url-text">{safe_base}</span>/api/batch
Content-Type: application/json

{{
  "quality": 320,
  "normalize": false,
  "items": [
    {{ "url": "jNQXAC9IVRw" }},
    {{ "url": "https://www.youtube.com/watch?v=JgDNFQ2RaLQ", "quality": 256, "start": "0:10", "end": "0:40" }}
  ]
}}</pre>
    </div>

    <div class="card">
      <div class="endpoint-head">
        <span class="method">GET</span>
        <span class="path">/api/files</span>
        <span class="method">GET</span>
        <span class="method delete">DELETE</span>
        <span class="path">/api/files/{{id}}</span>
      </div>
      <p>Browse, search (<code>?q=</code>, <code>?quality=</code>, <code>?limit=</code>, <code>?offset=</code>), inspect, or delete converted MP3 files stored on the Render server.</p>
    </div>

    <div class="card">
      <div class="endpoint-head">
        <span class="method">GET</span>
        <span class="path">/api/info</span>
        <span class="method">GET</span>
        <span class="path">/api/status/{{id}}</span>
        <span class="method">GET</span>
        <span class="path">/api/events/{{id}}</span>
        <span class="method">GET</span>
        <span class="path">/api/download/{{id}}</span>
        <span class="method">GET</span>
        <span class="path">/api/jobs</span>
        <span class="method">GET</span>
        <span class="path">/api/health</span>
      </div>
      <p>
        <code>/api/info?url=...</code> fetches video metadata &amp; audio streams;
        <code>/api/status/{{id}}</code> returns job status;
        <code>/api/events/{{id}}</code> streams live Server-Sent Events (SSE);
        <code>/api/download/{{id}}</code> serves MP3 with HTTP <code>Range</code> (<code>206</code>) seeking (add <code>?inline=1</code> for browser playback);
        <code>/api/jobs</code> lists persisted jobs;
        <code>/api/health</code> reports FFmpeg/yt-dlp health and Render disk usage.
      </p>
    </div>

    <h2>Error Codes</h2>
    <table>
      <thead>
        <tr><th>HTTP Status</th><th>Error Code</th><th>Meaning</th></tr>
      </thead>
      <tbody>
        <tr><td><code>400</code></td><td><code>MISSING_URL</code> / <code>INVALID_URL</code> / <code>INVALID_QUALITY</code> / <code>INVALID_TIMESTAMP</code></td><td>Invalid input URL, bitrate, trim range, or JSON payload.</td></tr>
        <tr><td><code>401</code></td><td><code>UNAUTHORIZED</code></td><td>Missing or invalid API key (only when <code>API_KEYS</code> is configured).</td></tr>
        <tr><td><code>404</code></td><td><code>JOB_NOT_FOUND</code> / <code>VIDEO_UNAVAILABLE</code></td><td>Unknown job/batch ID or unavailable YouTube video.</td></tr>
        <tr><td><code>409</code></td><td><code>JOB_NOT_READY</code> / <code>JOB_IN_PROGRESS</code></td><td>Requested download or deletion while job is still running.</td></tr>
        <tr><td><code>410</code></td><td><code>FILE_EXPIRED</code></td><td>MP3 was removed by TTL expiry or LRU disk eviction.</td></tr>
        <tr><td><code>413</code></td><td><code>FILE_TOO_LARGE</code></td><td>Source or encoded MP3 exceeded configured size limit.</td></tr>
        <tr><td><code>422</code></td><td><code>LIVE_STREAM_UNSUPPORTED</code> / <code>DURATION_EXCEEDED</code> / <code>UPSTREAM_VERIFICATION_REQUIRED</code></td><td>Live stream, overly long video, or upstream bot check without cookies.</td></tr>
        <tr><td><code>429</code></td><td><code>RATE_LIMIT_EXCEEDED</code></td><td>Per-IP rate limit exceeded; respect <code>Retry-After</code> header.</td></tr>
        <tr><td><code>502</code> / <code>504</code></td><td><code>UPSTREAM_ERROR</code> / <code>REQUEST_TIMEOUT</code></td><td>Upstream error or operation timeout.</td></tr>
      </tbody>
    </table>

    <h2>Code Examples</h2>
    <div class="tabs">
      <button class="tab-btn active" type="button" data-tab="js">JavaScript</button>
      <button class="tab-btn" type="button" data-tab="python">Python</button>
      <button class="tab-btn" type="button" data-tab="php">PHP</button>
    </div>

    <div id="tab-js" class="tab-panel active">
      <pre>const baseUrl = "<span class="base-url-text">{safe_base}</span>";
const videoUrl = "https://www.youtube.com/watch?v=jNQXAC9IVRw";

async function convertAndDownload(url, quality = 320) {{
  const res = await fetch(`${{baseUrl}}/api/convert`, {{
    method: "POST",
    headers: {{ "Content-Type": "application/json" }},
    body: JSON.stringify({{ url, quality }}),
  }});
  const payload = await res.json();
  if (payload.status !== "success") {{
    throw new Error(`${{payload.code}}: ${{payload.message}}`);
  }}
  console.log("Stored MP3:", payload.data.direct_url);
  return payload.data;
}}

convertAndDownload(videoUrl, 320).catch(console.error);</pre>
    </div>

    <div id="tab-python" class="tab-panel">
      <pre>import requests

BASE_URL = "<span class="base-url-text">{safe_base}</span>"
VIDEO_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"

resp = requests.post(
    f"{{BASE_URL}}/api/convert",
    json={{"url": VIDEO_URL, "quality": 320, "normalize": False}},
    timeout=360,
)
payload = resp.json()
if payload["status"] != "success":
    raise RuntimeError(f"{{payload.get('code')}}: {{payload['message']}}")

data = payload["data"]
mp3_resp = requests.get(f"{{BASE_URL}}{{data['download_url']}}", timeout=120)
mp3_resp.raise_for_status()
with open(f"{{data['video_id']}}.mp3", "wb") as f:
    f.write(mp3_resp.content)
print("Saved:", data["title"], data["filesize"], "Cached:", data["cached"])</pre>
    </div>

    <div id="tab-php" class="tab-panel">
      <pre>&lt;?php
$baseUrl = "<span class="base-url-text">{safe_base}</span>";
$videoUrl = "https://www.youtube.com/watch?v=jNQXAC9IVRw";
$apiUrl = $baseUrl . "/api/convert?url=" . urlencode($videoUrl) . "&amp;quality=320";

$ch = curl_init($apiUrl);
curl_setopt_array($ch, [CURLOPT_RETURNTRANSFER =&gt; true, CURLOPT_TIMEOUT =&gt; 360]);
$response = curl_exec($ch);
curl_close($ch);

$payload = json_decode($response, true);
if (($payload["status"] ?? "") !== "success") {{
    exit("Error: " . ($payload["message"] ?? "Unknown error") . PHP_EOL);
}}

$downloadUrl = $baseUrl . $payload["data"]["download_url"];
file_put_contents($payload["data"]["video_id"] . ".mp3", file_get_contents($downloadUrl));
echo "Downloaded: " . $payload["data"]["title"] . " (" . $payload["data"]["filesize"] . ")" . PHP_EOL;</pre>
    </div>

    <footer>
      YouTube to MP3 Converter REST API · Starlette + SQLite + yt-dlp + FFmpeg (libmp3lame).
    </footer>
  </main>

  <script>
    if (window.location.origin && window.location.origin !== "null") {{
      document.querySelectorAll(".base-url-text").forEach((el) => {{
        el.textContent = window.location.origin;
      }});
    }}

    const tabButtons = document.querySelectorAll(".tab-btn");
    const tabPanels = document.querySelectorAll(".tab-panel");
    tabButtons.forEach((btn) => {{
      btn.addEventListener("click", () => {{
        tabButtons.forEach((b) => b.classList.remove("active"));
        tabPanels.forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
      }});
    }});

    const urlInput = document.getElementById("api-url-input");
    const qualitySelect = document.getElementById("api-quality-select");
    const startInput = document.getElementById("api-start-input");
    const endInput = document.getElementById("api-end-input");
    const normCheck = document.getElementById("opt-normalize");
    const freshCheck = document.getElementById("opt-fresh");
    const apiKeyInput = document.getElementById("api-key-input");

    const resultBox = document.getElementById("tester-result");
    const statusEl = document.getElementById("tester-status");
    const progressEl = document.getElementById("tester-progress");
    const downloadArea = document.getElementById("tester-download-area");
    const jsonEl = document.getElementById("tester-json");
    const librarySummary = document.getElementById("library-summary");
    const libraryList = document.getElementById("library-list");
    const librarySearch = document.getElementById("library-search");

    function authHeaders(extra = {{}}) {{
      const h = {{ ...extra }};
      const key = apiKeyInput.value.trim();
      if (key) h["X-API-Key"] = key;
      return h;
    }}

    function withKeyQuery(path) {{
      const key = apiKeyInput.value.trim();
      if (!key) return path;
      const sep = path.includes("?") ? "&" : "?";
      return path + sep + "api_key=" + encodeURIComponent(key);
    }}

    function showResult(statusText, payload, downloadUrl = null, progressPct = null) {{
      resultBox.classList.add("visible");
      statusEl.textContent = statusText;
      if (progressPct !== null) {{
        progressEl.style.width = Math.max(0, Math.min(100, progressPct)) + "%";
      }}
      jsonEl.textContent = JSON.stringify(payload, null, 2);
      downloadArea.replaceChildren();
      if (downloadUrl) {{
        const dlHref = withKeyQuery(downloadUrl);
        const streamHref = withKeyQuery(downloadUrl + "?inline=1");
        const link = document.createElement("a");
        link.className = "download-link";
        link.href = dlHref;
        link.textContent = "Download MP3";
        const audio = document.createElement("audio");
        audio.controls = true;
        audio.src = streamHref;
        audio.style.display = "block";
        audio.style.marginTop = "0.65rem";
        audio.style.width = "100%";
        downloadArea.appendChild(link);
        downloadArea.appendChild(audio);
      }}
    }}

    async function loadLibrary() {{
      const q = librarySearch.value.trim();
      const qs = new URLSearchParams({{ limit: "20" }});
      if (q) qs.set("q", q);
      try {{
        const res = await fetch("/api/files?" + qs.toString(), {{ headers: authHeaders() }});
        const payload = await res.json();
        if (!res.ok || payload.status !== "success") {{
          librarySummary.textContent = payload.message || "Unable to load stored files.";
          libraryList.replaceChildren();
          return;
        }}
        const d = payload.data;
        librarySummary.textContent = `${{d.total}} stored MP3 file(s) · ${{d.storage_used}} used of ${{d.max_storage_mb}} MB`;
        libraryList.replaceChildren();
        if (!d.items.length) {{
          const empty = document.createElement("p");
          empty.textContent = "No MP3 files stored on server yet.";
          libraryList.appendChild(empty);
          return;
        }}
        d.items.forEach((item) => {{
          const card = document.createElement("div");
          card.className = "file-item";

          const top = document.createElement("div");
          top.className = "file-item-top";
          const title = document.createElement("strong");
          title.textContent = item.title;
          const meta = document.createElement("span");
          meta.style.fontSize = "0.84rem";
          meta.style.color = "var(--muted)";
          meta.textContent = `${{item.quality}} · ${{item.filesize || "?"}} · ${{item.download_count}} download(s)`;
          top.appendChild(title);
          top.appendChild(meta);

          const actions = document.createElement("div");
          actions.className = "file-actions";

          const dl = document.createElement("a");
          dl.className = "download-link";
          dl.href = withKeyQuery(item.download_url);
          dl.textContent = "Download";

          const audio = document.createElement("audio");
          audio.controls = true;
          audio.preload = "none";
          audio.src = withKeyQuery(item.stream_url);
          audio.style.flex = "1";
          audio.style.minWidth = "220px";
          audio.style.height = "34px";

          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.className = "danger";
          delBtn.textContent = "Delete";
          delBtn.addEventListener("click", async () => {{
            await fetch(`/api/files/${{encodeURIComponent(item.job_id)}}`, {{
              method: "DELETE",
              headers: authHeaders(),
            }});
            loadLibrary();
          }});

          actions.appendChild(dl);
          actions.appendChild(audio);
          actions.appendChild(delBtn);

          card.appendChild(top);
          card.appendChild(actions);
          libraryList.appendChild(card);
        }});
      }} catch (err) {{
        librarySummary.textContent = "Error loading stored files: " + String(err);
      }}
    }}

    document.getElementById("btn-refresh-library").addEventListener("click", loadLibrary);
    librarySearch.addEventListener("keydown", (e) => {{
      if (e.key === "Enter") loadLibrary();
    }});

    document.getElementById("btn-info").addEventListener("click", async () => {{
      const val = urlInput.value.trim();
      showResult("Fetching video info...", {{}}, null, 10);
      try {{
        const res = await fetch("/api/info?url=" + encodeURIComponent(val), {{ headers: authHeaders() }});
        const data = await res.json();
        showResult("HTTP " + res.status, data, null, res.ok ? 100 : 0);
      }} catch (err) {{
        showResult("Request failed", {{ status: "error", message: String(err) }}, null, 0);
      }}
    }});

    async function pollUntilDone(jobId) {{
      while (true) {{
        await new Promise((r) => setTimeout(r, 1200));
        const stRes = await fetch("/api/status/" + encodeURIComponent(jobId), {{ headers: authHeaders() }});
        const stPayload = await stRes.json();
        if (!stRes.ok || stPayload.status !== "success") {{
          showResult("HTTP " + stRes.status, stPayload, null, 0);
          return;
        }}
        const job = stPayload.data;
        showResult(`Job ${{jobId}}: ${{job.status}} (${{job.stage}}, ${{job.progress}}%)`, stPayload, null, job.progress);
        if (job.status === "completed") {{
          showResult("Conversion completed & stored on server!", stPayload, job.download_url, 100);
          loadLibrary();
          return;
        }}
        if (job.status === "failed") {{
          showResult("Conversion failed", stPayload, null, 0);
          return;
        }}
      }}
    }}

    document.getElementById("btn-convert").addEventListener("click", async () => {{
      const body = {{
        url: urlInput.value.trim(),
        quality: Number(qualitySelect.value),
        async: true,
        normalize: normCheck.checked,
        fresh: freshCheck.checked,
      }};
      if (startInput.value.trim()) body.start = startInput.value.trim();
      if (endInput.value.trim()) body.end = endInput.value.trim();

      showResult("Submitting conversion job...", {{}}, null, 5);
      try {{
        const res = await fetch("/api/convert", {{
          method: "POST",
          headers: authHeaders({{ "Content-Type": "application/json" }}),
          body: JSON.stringify(body),
        }});
        const startData = await res.json();
        if (!res.ok || startData.status !== "success") {{
          showResult("HTTP " + res.status, startData, null, 0);
          return;
        }}
        if (startData.data.cached) {{
          showResult("Served immediately from stored server cache!", startData, startData.data.download_url, 100);
          loadLibrary();
          return;
        }}

        const jobId = startData.data.job_id;
        showResult("Queued job " + jobId + " — listening to live SSE progress...", startData, null, 5);

        if (typeof EventSource !== "undefined") {{
          let finished = false;
          const evSrc = new EventSource(withKeyQuery("/api/events/" + encodeURIComponent(jobId)));
          evSrc.addEventListener("progress", (e) => {{
            const job = JSON.parse(e.data);
            showResult(`Job ${{jobId}}: ${{job.status}} (${{job.stage}}, ${{job.progress}}%)`, job, null, job.progress);
          }});
          evSrc.addEventListener("completed", (e) => {{
            finished = true;
            evSrc.close();
            const job = JSON.parse(e.data);
            showResult("Conversion completed & stored on server!", job, job.download_url, 100);
            loadLibrary();
          }});
          evSrc.addEventListener("failed", (e) => {{
            finished = true;
            evSrc.close();
            const job = JSON.parse(e.data);
            showResult("Conversion failed", job, null, 0);
          }});
          evSrc.onerror = () => {{
            if (!finished) {{
              evSrc.close();
              pollUntilDone(jobId);
            }}
          }};
        }} else {{
          await pollUntilDone(jobId);
        }}
      }} catch (err) {{
        showResult("Request failed", {{ status: "error", message: String(err) }}, null, 0);
      }}
    }});

    loadLibrary();
  </script>
</body>
</html>
"""
