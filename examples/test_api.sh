#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
VIDEO_URL="${1:-https://www.youtube.com/watch?v=jNQXAC9IVRw}"
QUALITY="${2:-320}"

echo "1) Health check..."
curl -fsS "${BASE_URL}/api/health" | python3 -m json.tool

echo "2) Video metadata (/api/info)..."
curl -fsSG "${BASE_URL}/api/info" --data-urlencode "url=${VIDEO_URL}" | python3 -m json.tool

echo "3) Convert to ${QUALITY}kbps MP3 (/api/convert)..."
CONVERT_JSON="$(curl -fsSG "${BASE_URL}/api/convert" \
  --data-urlencode "url=${VIDEO_URL}" \
  --data-urlencode "quality=${QUALITY}")"
echo "${CONVERT_JSON}" | python3 -m json.tool

DOWNLOAD_PATH="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["download_url"])' <<<"${CONVERT_JSON}")"
JOB_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["job_id"])' <<<"${CONVERT_JSON}")"

echo "4) Check status (/api/status/${JOB_ID})..."
curl -fsS "${BASE_URL}/api/status/${JOB_ID}" | python3 -m json.tool

OUT_FILE="output_${JOB_ID}.mp3"
echo "5) Download MP3 (${BASE_URL}${DOWNLOAD_PATH}) -> ${OUT_FILE}..."
curl -fsSL "${BASE_URL}${DOWNLOAD_PATH}" -o "${OUT_FILE}"

echo "6) Verify downloaded MP3 with ffprobe..."
ffprobe -v error -show_entries format=format_name,size,bit_rate,duration -show_entries stream=codec_name,sample_rate,channels -of default=noprint_wrappers=1 "${OUT_FILE}"
rm -f "${OUT_FILE}"
echo "All endpoint checks passed!"
