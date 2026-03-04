#!/usr/bin/env python3
"""Analyze video content using Gemini multimodal (Files API upload).

Usage:
    python3 analyze_video.py <video_path>

Uploads video to the Gemini Files API, waits for processing, then runs
multimodal analysis (visual + audio). Outputs JSON to stdout.

Requires GOOGLE_AI_API_KEY in ~/.config/media-analyzer/.env
"""

import base64
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Add parent dir so we can import lib
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.env import require_key

GEMINI_MODEL = "gemini-3-flash-preview"
API_BASE = "https://generativelanguage.googleapis.com"
MAX_POLL_ATTEMPTS = 60  # 5 minutes at 5s intervals
POLL_INTERVAL = 5
MAX_RETRIES = 3

ANALYSIS_PROMPT = """Analyze this social media video and describe what you see. Include:
1. Description of what's happening
2. Key visual elements
3. Any on-screen text or captions
4. Key themes or topics
5. Setting/environment
6. Overall tone and style
7. Any spoken content (summarize what is said)

Return as JSON with this exact schema:
{
  "description": "...",
  "visual_elements": ["..."],
  "on_screen_text": ["..."],
  "spoken_content": "...",
  "key_themes": ["..."],
  "setting": "...",
  "tone": "..."
}"""


def error_exit(msg: str):
    json.dump({"error": msg}, sys.stdout)
    sys.exit(1)


def get_retry_delay(error_msg: str, attempt: int) -> float:
    """Parse retry delay from Gemini 429 response, or use exponential backoff."""
    match = re.search(r"retry in ([\d.]+)s", error_msg, re.IGNORECASE)
    if match:
        return float(match.group(1)) + 1.0  # parsed delay + 1s buffer
    return min(30.0, 5.0 * (2 ** attempt))  # 5s, 10s, 20s


def is_retryable(status_code: int) -> bool:
    return status_code in (429, 503)


def upload_video(api_key: str, video_path: Path) -> str:
    """Upload video to Gemini Files API via multipart/related. Returns file name."""
    mime_type = mimetypes.guess_type(str(video_path))[0] or "video/mp4"
    file_size = video_path.stat().st_size
    display_name = video_path.name

    # --- Start resumable upload ---
    url = f"{API_BASE}/upload/v1beta/files?key={api_key}"
    metadata = json.dumps({"file": {"displayName": display_name}}).encode()

    # Initial request to get upload URI
    req = urllib.request.Request(url, method="POST")
    req.add_header("X-Goog-Upload-Protocol", "resumable")
    req.add_header("X-Goog-Upload-Command", "start")
    req.add_header("X-Goog-Upload-Header-Content-Length", str(file_size))
    req.add_header("X-Goog-Upload-Header-Content-Type", mime_type)
    req.add_header("Content-Type", "application/json; charset=UTF-8")
    req.data = metadata

    sys.stderr.write(f"Uploading {display_name} ({file_size} bytes)...\n")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            upload_url = resp.headers.get("X-Goog-Upload-URL")
            if not upload_url:
                error_exit("Upload init did not return an upload URL")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()
        except Exception:
            pass
        error_exit(f"Upload init failed: HTTP {e.code} — {body}")

    # Upload the actual bytes
    with open(video_path, "rb") as f:
        video_bytes = f.read()

    req2 = urllib.request.Request(upload_url, data=video_bytes, method="PUT")
    req2.add_header("Content-Length", str(file_size))
    req2.add_header("X-Goog-Upload-Offset", "0")
    req2.add_header("X-Goog-Upload-Command", "upload, finalize")

    try:
        with urllib.request.urlopen(req2, timeout=300) as resp:
            result = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()
        except Exception:
            pass
        error_exit(f"Upload failed: HTTP {e.code} — {body}")

    file_name = result.get("file", {}).get("name")
    if not file_name:
        error_exit(f"Upload response missing file name: {json.dumps(result)}")

    sys.stderr.write(f"Upload complete: {file_name}\n")
    return file_name


def wait_for_processing(api_key: str, file_name: str) -> str:
    """Poll until file state is ACTIVE. Returns file URI."""
    url = f"{API_BASE}/v1beta/{file_name}?key={api_key}"

    sys.stderr.write("Waiting for Gemini to process video")
    for attempt in range(MAX_POLL_ATTEMPTS):
        req = urllib.request.Request(url)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                info = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode()
            except Exception:
                pass
            error_exit(f"Poll failed: HTTP {e.code} — {body}")

        state = info.get("state", "UNKNOWN")
        if state == "ACTIVE":
            sys.stderr.write(" ready!\n")
            uri = info.get("uri")
            if not uri:
                error_exit("File is ACTIVE but missing URI")
            return uri

        if state == "FAILED":
            error_exit(f"File processing failed: {json.dumps(info)}")

        sys.stderr.write(".")
        sys.stderr.flush()
        time.sleep(POLL_INTERVAL)

    error_exit("File processing timed out (5 minutes)")
    return ""  # unreachable


def analyze_with_gemini(api_key: str, file_uri: str, mime_type: str) -> dict:
    """Call generateContent with the uploaded file + analysis prompt."""
    url = f"{API_BASE}/v1beta/models/{GEMINI_MODEL}:generateContent?key={api_key}"

    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"fileData": {"fileUri": file_uri, "mimeType": mime_type}},
                {"text": ANALYSIS_PROMPT},
            ],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }

    body = json.dumps(payload).encode()

    for attempt in range(MAX_RETRIES + 1):
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")

        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode())

            # Extract text from response
            text = (
                result.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )

            if not text:
                error_exit(f"Gemini returned empty response: {json.dumps(result)}")

            return json.loads(text)

        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode()
            except Exception:
                pass

            if is_retryable(e.code) and attempt < MAX_RETRIES:
                delay = get_retry_delay(err_body, attempt)
                sys.stderr.write(
                    f"\nRate limited (attempt {attempt + 1}/{MAX_RETRIES + 1}), "
                    f"retrying in {delay:.0f}s...\n"
                )
                time.sleep(delay)
                continue

            error_exit(f"Gemini API error: HTTP {e.code} — {err_body}")

    error_exit("Gemini analysis failed after retries")
    return {}  # unreachable


def main():
    if len(sys.argv) < 2:
        error_exit("Usage: python3 analyze_video.py <video_path>")

    video_path = Path(sys.argv[1])
    if not video_path.exists():
        error_exit(f"File not found: {video_path}")

    api_key = require_key("GOOGLE_AI_API_KEY")
    mime_type = mimetypes.guess_type(str(video_path))[0] or "video/mp4"

    # 1. Upload
    file_name = upload_video(api_key, video_path)

    # 2. Wait for processing
    file_uri = wait_for_processing(api_key, file_name)

    # 3. Analyze
    sys.stderr.write("Analyzing video content...\n")
    analysis = analyze_with_gemini(api_key, file_uri, mime_type)

    # 4. Output
    json.dump(analysis, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
