"""Deep research: fetch full content and have the brain analyze it.

For approved stories, this module:
  1. Fetches the full article text (trafilatura) or YouTube transcript (yt-dlp)
  2. Sends it to the brain for deep analysis
  3. Stores a structured research report on the story

The report is a JSON string with:
  - key_facts: list of concrete facts with sources
  - analysis: the brain's interpretation (what it means, who it affects)
  - implications: what to watch for next
  - confidence: 0..1
"""

import json
import logging

from brain.client import BrainClient, BrainError

logger = logging.getLogger(__name__)

RESEARCH_SYSTEM = (
    'You are a deep research analyst for an AI news intelligence dashboard. '
    'You receive the full text of an article or video transcript. '
    'Produce a rigorous, structured analysis. Be concrete and specific. '
    'Never invent facts — only use what is in the text. '
    'Respond with a JSON object only.'
)

RESEARCH_USER = """Title: {title}
Category: {category}
Source: {source}

FULL CONTENT:
{content}

Return JSON with exactly these keys:
{{
  "key_facts": ["fact 1", "fact 2", ...],  // 3-6 concrete facts, each with the source name in brackets
  "analysis": "2-4 sentences: what this means, who it affects, why it matters",
  "implications": "1-3 sentences: what to watch for next",
  "confidence": 0.0  // 0..1 how confident you are in the analysis
}}"""


def fetch_full_text(url, source_kind):
    """Fetch the full text of an article or video transcript.

    Returns (content, content_type) where content_type is 'article' or 'transcript'.
    Returns (None, None) on failure.
    """
    if source_kind == 'youtube':
        return _fetch_transcript(url)
    return _fetch_article(url)


def _fetch_article(url):
    """Full article text via trafilatura."""
    try:
        import trafilatura
        downloaded = trafilatura.fetch_url(url)
        if not downloaded:
            return None, None
        text = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
        if not text or len(text) < 200:
            return None, None
        return text[:12000], 'article'
    except Exception as exc:  # noqa: BLE001 — isolation by design
        logger.warning('trafilatura failed for %s: %s', url, exc)
        return None, None


def _fetch_transcript(url):
    """YouTube transcript via youtube-transcript-api (no API key needed)."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        import re
        match = re.search(r'(?:v=|youtu\.be/|embed/)([A-Za-z0-9_-]{11})', url)
        if not match:
            return None, None
        video_id = match.group(1)
        api = YouTubeTranscriptApi()
        transcript = api.fetch(video_id)
        text = ' '.join(segment.text for segment in transcript)
        text = re.sub(r'\s+', ' ', text).strip()
        if len(text) < 200:
            return None, None
        return text[:12000], 'transcript'
    except Exception as exc:  # noqa: BLE001 — isolation by design
        logger.warning('transcript failed for %s: %s', url, exc)
        return None, None


def research_story(story):
    """Run deep research on a story. Returns the report dict or None.

    The report is stored on the story as JSON in `research_report`.
    """
    # Pick the best signal to research (prefer one with full text available)
    signal = story.signals.first()
    if not signal:
        return None

    content, content_type = fetch_full_text(signal.url, signal.source)
    if not content:
        # Try the story URL as fallback
        content, content_type = fetch_full_text(story.url, signal.source)
    if not content:
        logger.info('No full content for story %s — skipping research', story.pk)
        return None

    # ── Source image: real pictures from the article, not AI ──
    image_info = None
    try:
        from ingest.images import attach_source_image
        image_url = attach_source_image(story, signal.url, signal.source)
        if not image_url and story.url and story.url != signal.url:
            image_url = attach_source_image(story, story.url, signal.source)
        if image_url:
            story.thumbnail = image_url
            story.hero_thumbnail = image_url
            story.save(update_fields=['thumbnail', 'hero_thumbnail'])
            image_info = {'source': 'article', 'url': image_url}
            logger.info('Source image attached to story %s: %s', story.pk, image_url)
    except Exception as exc:  # noqa: BLE001 — image failure must never break research
        logger.warning('Source image failed for story %s: %s', story.pk, exc)

    try:
        brain = BrainClient()
        result = brain.chat_json(
            RESEARCH_SYSTEM,
            RESEARCH_USER.format(
                title=story.title,
                category=story.get_category_display(),
                source=signal.get_source_display(),
                content=content,
            ),
            max_tokens=1200,
            stage='research',
            story=story,
        )
    except BrainError as exc:
        logger.warning('Research failed for story %s: %s', story.pk, exc)
        return None

    report = {
        'content_type': content_type,
        'key_facts': result.get('key_facts', [])[:6],
        'analysis': (result.get('analysis') or '').strip(),
        'implications': (result.get('implications') or '').strip(),
        'confidence': float(result.get('confidence', 0.5)),
    }
    if image_info:
        report['image'] = image_info
    if not report['key_facts'] and not report['analysis']:
        return None

    story.research_report = json.dumps(report)
    story.save(update_fields=['research_report'])
    logger.info('Research done for story %s (%s, %d facts)', story.pk, content_type, len(report['key_facts']))
    return report
