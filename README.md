# media-analyzer

A Claude Code skill that fetches, downloads, and analyzes Instagram and TikTok posts. Paste a link to automatically download media, transcribe videos, and interactively ask questions about the content.

## Features

- **Instagram**: posts, reels, carousels (multi-image)
- **TikTok**: videos, slideshows/carousels
- **Video transcription** via Groq Whisper API
- **Interactive analysis** — ask follow-up questions about captions, transcripts, slides, content strategy, etc.

## Install

Copy the skill into your Claude Code skills directory:

```bash
cp -r media-analyzer ~/.claude/skills/
```

## Setup

Create your config file with API keys:

```bash
mkdir -p ~/.config/media-analyzer
cp .env.example ~/.config/media-analyzer/.env
# Edit the file and add your keys
```

| Key | Required | Source |
|-----|----------|--------|
| `SCRAPECREATORS_API_KEY` | Yes | [scrapecreators.com](https://scrapecreators.com) |
| `GOOGLE_AI_API_KEY` | For video analysis | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| `GROQ_API_KEY` | Optional (verbatim transcripts) | [console.groq.com](https://console.groq.com) |

For verbatim transcription fallback (`transcribe.py`), you also need ffmpeg:

```bash
brew install ffmpeg
```

## Usage

In Claude Code:

```
/media-analyzer https://www.instagram.com/p/ABC123/
/media-analyzer https://www.tiktok.com/@user/video/123456
```

### Supported URLs

- `instagram.com/p/...`
- `instagram.com/reel/...`
- `tiktok.com/@.../video/...`
- `vm.tiktok.com/...`
- `vt.tiktok.com/...`

## How it works

1. **fetch_post.py** — Calls the ScrapeCreators API, detects content type (video/carousel/image), downloads media to `/tmp/media-analyzer/{post_id}/`
2. **analyze_video.py** — Uploads video to Gemini Files API for multimodal analysis (visual + spoken content)
3. **transcribe.py** — (Optional) Extracts audio with ffmpeg, sends to Groq Whisper for verbatim transcription
4. **SKILL.md** — Orchestrates the workflow so Claude branches on content type and presents results

Python stdlib only — no pip dependencies.
