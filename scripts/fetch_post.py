#!/usr/bin/env python3
"""Fetch social media post metadata and download media files.

Usage: python fetch_post.py <URL>
Output: JSON to stdout
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote

# Add parent to path for lib imports
sys.path.insert(0, str(Path(__file__).parent))

from lib.env import require_key
from lib.http import get, download_file, HTTPError, log
from lib.platforms import (
    detect_platform,
    extract_post_id,
    detect_instagram_content_type,
    detect_tiktok_content_type,
)

MEDIA_DIR = Path("/tmp/media-analyzer")
SCRAPECREATORS_BASE = "https://api.scrapecreators.com"


def fail(msg: str):
    """Print error JSON and exit."""
    json.dump({"error": msg}, sys.stdout, indent=2)
    sys.exit(1)


def prefer_jpeg(urls: list) -> str:
    """From a list of image URLs, prefer JPEG over WebP/HEIC."""
    for u in urls:
        if '.jpeg' in u or '.jpg' in u:
            return u
    for u in urls:
        if '.webp' in u:
            return u
    return urls[0] if urls else ''


def fetch_tiktok(url: str, api_key: str) -> dict:
    """Fetch TikTok post via ScrapeCreators API."""
    api_url = f"{SCRAPECREATORS_BASE}/v2/tiktok/video?url={quote(url, safe='')}&trim=true"
    data = get(api_url, headers={"x-api-key": api_key})

    detail = data.get("aweme_detail")
    if not detail:
        fail("No aweme_detail in ScrapeCreators TikTok response")

    content_type = detect_tiktok_content_type(detail)
    post_id = str(detail.get("aweme_id", extract_post_id(url, "tiktok")))
    out_dir = MEDIA_DIR / post_id
    out_dir.mkdir(parents=True, exist_ok=True)

    # Save raw metadata
    (out_dir / "metadata.json").write_text(json.dumps(data, indent=2))

    # Extract common metadata
    stats = detail.get("statistics", {})
    author = detail.get("author", {})
    caption = detail.get("desc", "")
    metadata = {
        "platform": "tiktok",
        "post_id": post_id,
        "caption": caption,
        "creator": author.get("nickname") or author.get("unique_id", "Unknown"),
        "creator_username": author.get("unique_id", ""),
        "views": stats.get("play_count", 0),
        "likes": stats.get("digg_count", 0),
        "comments": stats.get("comment_count", 0),
        "shares": stats.get("share_count", 0),
        "publish_timestamp": detail.get("create_time"),
    }

    files = []

    if content_type == "carousel":
        images_info = detail.get("image_post_info", {}).get("images", [])
        image_urls = []
        for img in images_info:
            urls = img.get("thumbnail", {}).get("url_list") or \
                   img.get("display_image", {}).get("url_list") or []
            chosen = prefer_jpeg(urls)
            if chosen:
                image_urls.append(chosen)

        def dl_image(idx_url):
            idx, img_url = idx_url
            dest = out_dir / f"image_{idx}.jpg"
            try:
                download_file(img_url, dest)
                return str(dest)
            except Exception as e:
                log(f"Failed to download image {idx}: {e}")
                return None

        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(dl_image, (i + 1, u)) for i, u in enumerate(image_urls)]
            for f in as_completed(futures):
                result = f.result()
                if result:
                    files.append(result)
        files.sort()

    else:  # video
        video_url = (
            detail.get("video", {}).get("play_addr", {}).get("url_list", [None])[0]
            or detail.get("video", {}).get("download_addr", {}).get("url_list", [None])[0]
        )
        if video_url:
            dest = out_dir / "video.mp4"
            download_file(video_url, dest)
            files.append(str(dest))
            metadata["duration_seconds"] = round(
                (detail.get("video", {}).get("duration", 0)) / 1000
            )

    return {
        "content_type": content_type,
        "files": files,
        "output_dir": str(out_dir),
        "metadata": metadata,
    }


def fetch_instagram(url: str, api_key: str) -> dict:
    """Fetch Instagram post via ScrapeCreators API."""
    api_url = f"{SCRAPECREATORS_BASE}/v1/instagram/post?url={quote(url, safe='')}&trim=true"
    data = get(api_url, headers={"x-api-key": api_key})

    media = data.get("xdt_shortcode_media")
    if not media:
        fail("No xdt_shortcode_media in ScrapeCreators Instagram response")

    content_type = detect_instagram_content_type(media)
    post_id = media.get("shortcode") or media.get("code") or extract_post_id(url, "instagram")
    out_dir = MEDIA_DIR / post_id
    out_dir.mkdir(parents=True, exist_ok=True)

    # Save raw metadata
    (out_dir / "metadata.json").write_text(json.dumps(data, indent=2))

    caption_text = ""
    edges = media.get("edge_media_to_caption", {}).get("edges", [])
    if edges:
        caption_text = edges[0].get("node", {}).get("text", "")
    if not caption_text:
        caption_text = media.get("caption", {}).get("text", "") if isinstance(media.get("caption"), dict) else ""

    metadata = {
        "platform": "instagram",
        "post_id": post_id,
        "caption": caption_text,
        "creator": media.get("owner", {}).get("username", "Unknown"),
        "views": media.get("video_play_count") or media.get("video_view_count", 0),
        "likes": media.get("edge_media_preview_like", {}).get("count", 0) or media.get("like_count", 0),
        "comments": media.get("edge_media_to_parent_comment", {}).get("count", 0) or media.get("comment_count", 0),
        "shares": 0,
        "publish_timestamp": media.get("taken_at_timestamp") or media.get("taken_at"),
    }

    files = []

    if content_type == "carousel":
        # xdt_shortcode_media uses edge_sidecar_to_children for carousels
        sidecar_edges = media.get("edge_sidecar_to_children", {}).get("edges", [])
        # Fallback: carousel_media (profile-pagination style)
        carousel_media = media.get("carousel_media", [])

        image_urls = []
        if sidecar_edges:
            for edge in sidecar_edges:
                node = edge.get("node", {})
                # Each node can be image or video
                if node.get("is_video") and node.get("video_url"):
                    image_urls.append(("video", node["video_url"]))
                else:
                    img_url = node.get("display_url") or \
                              (node.get("image_versions2", {}).get("candidates", [{}])[0].get("url"))
                    if img_url:
                        image_urls.append(("image", img_url))
        elif carousel_media:
            for m in carousel_media:
                img_url = m.get("image_versions2", {}).get("candidates", [{}])[0].get("url")
                if img_url:
                    image_urls.append(("image", img_url))

        def dl_slide(idx_type_url):
            idx, media_type, slide_url = idx_type_url
            ext = "mp4" if media_type == "video" else "jpg"
            dest = out_dir / f"image_{idx}.{ext}"
            try:
                download_file(slide_url, dest)
                return str(dest)
            except Exception as e:
                log(f"Failed to download slide {idx}: {e}")
                return None

        items = [(i + 1, t, u) for i, (t, u) in enumerate(image_urls)]
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(dl_slide, item) for item in items]
            for f in as_completed(futures):
                result = f.result()
                if result:
                    files.append(result)
        files.sort()

    elif content_type == "video":
        video_url = media.get("video_url")
        if video_url:
            dest = out_dir / "video.mp4"
            download_file(video_url, dest)
            files.append(str(dest))
            metadata["duration_seconds"] = round(media.get("video_duration", 0))

    else:  # image
        img_url = media.get("display_url") or \
                  (media.get("image_versions2", {}).get("candidates", [{}])[0].get("url")) or \
                  media.get("thumbnail_src")
        if img_url:
            dest = out_dir / "image_1.jpg"
            download_file(img_url, dest)
            files.append(str(dest))

    return {
        "content_type": content_type,
        "files": files,
        "output_dir": str(out_dir),
        "metadata": metadata,
    }


def main():
    if len(sys.argv) < 2:
        fail("Usage: python fetch_post.py <URL>")

    url = sys.argv[1].strip()
    platform = detect_platform(url)

    if not platform:
        fail(
            "Unsupported URL. Supported formats:\n"
            "  - instagram.com/p/...\n"
            "  - instagram.com/reel/...\n"
            "  - tiktok.com/@.../video/...\n"
            "  - vm.tiktok.com/...\n"
            "  - vt.tiktok.com/..."
        )

    try:
        api_key = require_key("SCRAPECREATORS_API_KEY")
    except RuntimeError as e:
        fail(str(e))

    try:
        if platform == "tiktok":
            result = fetch_tiktok(url, api_key)
        else:
            result = fetch_instagram(url, api_key)

        json.dump(result, sys.stdout, indent=2)

    except HTTPError as e:
        fail(f"API request failed: {e}")
    except Exception as e:
        fail(f"Unexpected error: {e}")


if __name__ == "__main__":
    main()
