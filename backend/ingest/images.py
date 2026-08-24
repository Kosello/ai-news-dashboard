"""Source image extraction for stories.

During deep research, we try to grab real images from the source article:
  1. og:image / twitter:image meta tags (the article's hero image)
  2. <img> tags inside the article body (in-content images)
  3. YouTube thumbnails (i.ytimg.com) for video stories

The best candidate is downloaded, cropped to 16:9, resized to 640px wide,
and saved to MEDIA_ROOT/thumbs/story-<id>.jpg — the same convention the
AI-generated thumbnails use, so the frontend just works.

If no source image is found, the story stays without a thumbnail and the
pending_thumbs → Hermes → gpt-image-2 fallback generates one.
"""

import io
import logging
import re
from pathlib import Path

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

# User agent that most sites accept
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'
TIMEOUT = 15
MAX_BYTES = 8 * 1024 * 1024  # 8 MB cap


def extract_source_images(url, source_kind):
    """Find candidate image URLs for a story.

    Returns a list of (url, priority) where priority is:
      0 = og:image (best), 1 = twitter:image, 2 = in-article <img>, 3 = YouTube thumb
    """
    candidates = []

    if source_kind == 'youtube':
        match = re.search(r'(?:v=|youtu\.be/|embed/)([A-Za-z0-9_-]{11})', url)
        if match:
            video_id = match.group(1)
            candidates.append((f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg', 3))
        return candidates

    try:
        response = requests.get(url, headers={'User-Agent': UA}, timeout=TIMEOUT)
        response.raise_for_status()
        html = response.text
    except requests.RequestException as exc:
        logger.warning('image scan failed for %s: %s', url, exc)
        return candidates

    # og:image — the article's designated hero image
    for pattern in (r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']'):
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            candidates.append((match.group(1), 0))
            break

    # twitter:image
    for pattern in (r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']'):
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            candidates.append((match.group(1), 1))
            break

    # In-article images (skip tiny icons, data URIs, SVGs)
    for match in re.finditer(r'<img[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE):
        src = match.group(1)
        if src.startswith('data:') or src.endswith(('.svg', '.gif')):
            continue
        if any(icon in src.lower() for icon in ('icon', 'logo', 'avatar', 'spacer', 'pixel', 'badge')):
            continue
        candidates.append((src, 2))

    # Resolve relative URLs
    from urllib.parse import urljoin
    resolved = []
    for src, priority in candidates:
        if src.startswith('//'):
            src = f'https:{src}'
        elif not src.startswith('http'):
            src = urljoin(url, src)
        resolved.append((src, priority))

    # Dedupe, keep best priority
    seen = {}
    for src, priority in resolved:
        if src not in seen or priority < seen[src]:
            seen[src] = priority
    return sorted(seen.items(), key=lambda item: item[1])


def download_image(url):
    """Download an image, return raw bytes or None."""
    try:
        response = requests.get(url, headers={'User-Agent': UA}, timeout=TIMEOUT)
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            logger.warning('image too large: %s (%d bytes)', url, len(response.content))
            return None
        return response.content
    except requests.RequestException as exc:
        logger.warning('image download failed for %s: %s', url, exc)
        return None


def save_story_image(story, raw, source_url):
    """Crop to 16:9, resize to 640px, save as story-<id>.jpg. Returns the media URL or None."""
    try:
        from PIL import Image
        image = Image.open(io.BytesIO(raw))
        image = image.convert('RGB')

        # Center-crop to 16:9
        width, height = image.size
        target_ratio = 16 / 9
        current_ratio = width / height
        if current_ratio > target_ratio:
            # Too wide — crop the sides
            new_width = int(height * target_ratio)
            left = (width - new_width) // 2
            image = image.crop((left, 0, left + new_width, height))
        elif current_ratio < target_ratio:
            # Too tall — crop the top/bottom
            new_height = int(width / target_ratio)
            top = (height - new_height) // 2
            image = image.crop((0, top, width, top + new_height))

        # Resize to 640px wide
        image = image.resize((640, 360), Image.LANCZOS)

        thumbs_dir = Path(settings.MEDIA_ROOT) / 'thumbs'
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        out_path = thumbs_dir / f'story-{story.pk}.jpg'
        image.save(out_path, 'JPEG', quality=82)

        logger.info('saved source image for story %s from %s', story.pk, source_url)
        return f'{settings.MEDIA_URL}thumbs/story-{story.pk}.jpg'
    except Exception as exc:  # noqa: BLE001 — isolation by design
        logger.warning('image processing failed for story %s: %s', story.pk, exc)
        return None


def attach_source_image(story, url, source_kind):
    """Try to attach a real source image to a story.

    Returns the media URL on success, None if no usable image was found.
    """
    candidates = extract_source_images(url, source_kind)
    for image_url, _priority in candidates:
        raw = download_image(image_url)
        if not raw:
            continue
        media_url = save_story_image(story, raw, image_url)
        if media_url:
            return media_url
    return None
