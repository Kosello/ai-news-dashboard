"""Interest profile management: extract keywords from pasted text/URLs via the brain.

POST /api/interests/ accepts:
  {"text": "..."}   — arbitrary text (an article, notes, anything)
  {"url": "..."}    — a link; the page content is fetched first (trafilatura, same
                      stack as deep research) and keyword-extracted from it

Keywords are upserted into the Interest table with neutral weight 1.0.
"""

import logging

from django.utils import timezone

from brain.client import BrainClient, BrainError
from brain.models import Interest
from brain.taste import clean_keywords, extract_keywords_from_text

logger = logging.getLogger(__name__)

KEYWORD_SYSTEM = (
    'You extract topic keywords from user text. Respond ONLY with a JSON object. '
    'CRITICAL: Do NOT include any reasoning, explanation, or markdown. '
    'Output ONLY a single line of valid JSON.'
)

KEYWORD_USER = (
    'Extract 5-12 topic keywords from this text. '
    'Text: {text} '
    'JSON: {{"keywords": ["..."]}}'
)


def extract_keywords(text=None, url=None):
    """Get keywords for pasted text or a URL. Returns a clean list (may be empty)."""
    if url:
        try:
            from ingest.research import _fetch_article
            fetched, _ = _fetch_article(url)
            if fetched:
                text = f'{text or ""}\n\n{fetched[:6000]}'
        except Exception as exc:  # noqa: BLE001 — fetch failure falls back to text only
            logger.warning('Interests: could not fetch %s: %s', url, exc)

    if not text or not text.strip():
        return []

    try:
        result = BrainClient().chat_json(
            KEYWORD_SYSTEM,
            KEYWORD_USER.format(text=(text or '')[:6000]),
            max_tokens=800,
            stage='keywords',
        )
        keywords = clean_keywords(result.get('keywords') or [])
        if keywords:
            return keywords
    except BrainError as exc:
        logger.warning('Interests: brain keyword extraction failed: %s', exc)

    return extract_keywords_from_text(text)


def upsert_keywords(keywords):
    """Upsert keywords at neutral weight. Returns the created/updated Interest list."""
    created = []
    for keyword in keywords:
        interest, _ = Interest.objects.get_or_create(keyword=keyword, defaults={'weight': 1.0})
        created.append(interest)
    return created


def learn_from_text(text=None, url=None):
    """Full flow: extract keywords from text/url and add them to the profile."""
    keywords = extract_keywords(text=text, url=url)
    if not keywords:
        return []
    return upsert_keywords(keywords)
