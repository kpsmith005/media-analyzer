#!/usr/bin/env python3
"""Transcribe a video file using Groq Whisper API.

Usage: python transcribe.py <video_path>
Output: JSON to stdout
"""

import http.client
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

# Add parent to path for lib imports
sys.path.insert(0, str(Path(__file__).parent))

from lib.env import require_key


def fail(msg: str):
    """Print error JSON and exit."""
    json.dump({"error": msg}, sys.stdout, indent=2)
    sys.exit(1)


def check_ffmpeg():
    """Verify ffmpeg and ffprobe are available."""
    for cmd in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run([cmd, "-version"], capture_output=True, check=True)
        except FileNotFoundError:
            fail(f"{cmd} not found. Install with: brew install ffmpeg")


def has_audio_stream(video_path: str) -> bool:
    """Check if video has an audio stream."""
    result = subprocess.run(
        ["ffprobe", "-i", video_path, "-show_streams", "-select_streams", "a", "-loglevel", "error"],
        capture_output=True, text=True, timeout=15
    )
    return bool(result.stdout.strip())


def extract_audio(video_path: str, audio_path: str):
    """Extract audio from video as MP3."""
    subprocess.run(
        ["ffmpeg", "-i", video_path, "-vn", "-acodec", "libmp3lame", "-q:a", "4", audio_path, "-y"],
        capture_output=True, check=True, timeout=120
    )


def transcribe_with_groq(audio_path: str, api_key: str) -> dict:
    """Send audio to Groq Whisper API using stdlib http.client with multipart form."""
    boundary = uuid.uuid4().hex
    audio_data = Path(audio_path).read_bytes()
    filename = Path(audio_path).name

    # Build multipart form body
    parts = []

    # file field
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode())
    parts.append(b'Content-Type: audio/mpeg\r\n\r\n')
    parts.append(audio_data)
    parts.append(b'\r\n')

    # model field
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(b'Content-Disposition: form-data; name="model"\r\n\r\n')
    parts.append(b'whisper-large-v3\r\n')

    # response_format field
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(b'Content-Disposition: form-data; name="response_format"\r\n\r\n')
    parts.append(b'verbose_json\r\n')

    # closing boundary
    parts.append(f"--{boundary}--\r\n".encode())

    body = b''.join(parts)

    conn = http.client.HTTPSConnection("api.groq.com", timeout=120)
    conn.request(
        "POST",
        "/openai/v1/audio/transcriptions",
        body=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
        }
    )

    response = conn.getresponse()
    resp_body = response.read().decode("utf-8")
    conn.close()

    if response.status != 200:
        fail(f"Groq API error {response.status}: {resp_body[:500]}")

    return json.loads(resp_body)


def main():
    if len(sys.argv) < 2:
        fail("Usage: python transcribe.py <video_path>")

    video_path = sys.argv[1].strip()
    if not Path(video_path).exists():
        fail(f"Video file not found: {video_path}")

    check_ffmpeg()

    try:
        api_key = require_key("GROQ_API_KEY")
    except RuntimeError as e:
        fail(str(e))

    # Check for audio stream
    if not has_audio_stream(video_path):
        fail("Video has no audio stream — nothing to transcribe.")

    # Extract audio
    video_dir = Path(video_path).parent
    audio_path = str(video_dir / "audio.mp3")
    extract_audio(video_path, audio_path)

    # Check audio size
    audio_size_mb = Path(audio_path).stat().st_size / (1024 * 1024)
    if audio_size_mb > 25:
        fail(f"Audio too large for Groq ({audio_size_mb:.1f}MB > 25MB limit).")

    # Transcribe
    result = transcribe_with_groq(audio_path, api_key)

    text = result.get("text", "")
    language = result.get("language", "unknown")
    duration = result.get("duration", 0)
    word_count = len(text.split()) if text else 0

    # Save transcript to file
    transcript_path = video_dir / "transcript.txt"
    transcript_path.write_text(text)

    output = {
        "transcript": text,
        "language": language,
        "duration_seconds": round(duration) if duration else 0,
        "word_count": word_count,
        "transcript_file": str(transcript_path),
        "audio_file": audio_path,
    }

    json.dump(output, sys.stdout, indent=2)


if __name__ == "__main__":
    main()
