"""Working Python client example for the YouTube to MP3 Converter REST API."""

from __future__ import annotations

import sys
import time
import urllib.parse
import httpx


def main() -> None:
    base_url = "http://127.0.0.1:8000"
    video_url = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/watch?v=jNQXAC9IVRw"
    quality = sys.argv[2] if len(sys.argv) > 2 else "320"

    with httpx.Client(base_url=base_url, timeout=300.0) as client:
        info_resp = client.get("/api/info", params={"url": video_url})
        info_resp.raise_for_status()
        print("Video info:", info_resp.json()["data"]["title"])

        start_resp = client.get(
            "/api/convert",
            params={"url": video_url, "quality": quality, "async": "true"},
        )
        start_resp.raise_for_status()
        job_id = start_resp.json()["data"]["job_id"]
        print("Queued job:", job_id)

        while True:
            st_resp = client.get(f"/api/status/{urllib.parse.quote(job_id)}")
            st_resp.raise_for_status()
            job = st_resp.json()["data"]
            print(f"Status: {job['status']} | Stage: {job['stage']} | Progress: {job['progress']}%")
            if job["status"] == "completed":
                break
            if job["status"] == "failed":
                raise RuntimeError(f"Conversion failed: {job['error']}")
            time.sleep(1.0)

        dl_url = job["download_url"]
        mp3_resp = client.get(dl_url)
        mp3_resp.raise_for_status()
        out_name = f"{job['video_id']}_{quality}kbps.mp3"
        with open(out_name, "wb") as fh:
            fh.write(mp3_resp.content)
        print(f"Saved {out_name} ({len(mp3_resp.content)} bytes)")


if __name__ == "__main__":
    main()
