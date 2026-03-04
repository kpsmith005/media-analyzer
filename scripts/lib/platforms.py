"""URL detection and content type helpers for media-analyzer skill."""

import re
from typing import Optional, Tuple

# Platform detection patterns
INSTAGRAM_PATTERNS = [
    re.compile(r'https?://(?:www\.)?instagram\.com/p/([A-Za-z0-9_-]+)'),
    re.compile(r'https?://(?:www\.)?instagram\.com/reel/([A-Za-z0-9_-]+)'),
    re.compile(r'https?://(?:www\.)?instagram\.com/reels/([A-Za-z0-9_-]+)'),
]

TIKTOK_PATTERNS = [
    re.compile(r'https?://(?:www\.)?tiktok\.com/@[^/]+/video/(\d+)'),
    re.compile(r'https?://(?:www\.)?tiktok\.com/@[^/]+/photo/(\d+)'),
    re.compile(r'https?://vm\.tiktok\.com/([A-Za-z0-9]+)'),
    re.compile(r'https?://vt\.tiktok\.com/([A-Za-z0-9]+)'),
]


def detect_platform(url: str) -> Optional[str]:
    """Detect platform from URL. Returns 'instagram', 'tiktok', or None."""
    for pattern in INSTAGRAM_PATTERNS:
        if pattern.search(url):
            return 'instagram'
    for pattern in TIKTOK_PATTERNS:
        if pattern.search(url):
            return 'tiktok'
    return None


def extract_post_id(url: str, platform: str) -> str:
    """Extract a post ID from a URL for use as directory name."""
    patterns = INSTAGRAM_PATTERNS if platform == 'instagram' else TIKTOK_PATTERNS
    for pattern in patterns:
        m = pattern.search(url)
        if m:
            return m.group(1)
    # Fallback: hash the URL
    return str(abs(hash(url)))


def detect_instagram_content_type(media: dict) -> str:
    """Detect Instagram content type from xdt_shortcode_media response.

    Returns: 'video', 'carousel', or 'image'
    """
    # Primary: __typename field
    typename = media.get('__typename', '')
    if typename == 'XDTGraphSidecar':
        return 'carousel'
    if typename == 'XDTGraphVideo':
        return 'video'
    if typename == 'XDTGraphImage':
        return 'image'

    # Fallback: media_type numeric field
    media_type = media.get('media_type')
    if media_type == 8:
        return 'carousel'
    if media_type == 2:
        return 'video'
    if media_type == 1:
        return 'image'

    # Last resort: check for video_url presence
    if media.get('video_url'):
        return 'video'
    return 'image'


def detect_tiktok_content_type(detail: dict) -> str:
    """Detect TikTok content type from aweme_detail response.

    Returns: 'video' or 'carousel'
    """
    if detail.get('aweme_type') == 150:
        return 'carousel'
    if detail.get('content_type') == 'multi_photo':
        return 'carousel'
    if detail.get('image_post_info', {}).get('images'):
        return 'carousel'
    return 'video'
