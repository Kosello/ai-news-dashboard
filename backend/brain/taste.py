"""The user's taste profile: interest weights, story fit, vote factors.

Scoring pipeline:
  effective_signal = importance × freshness × interest_factor × vote_factor

interest_factor — how well a story's keywords match the learned profile:
  • keywords with weight > 1.0 (liked topics) boost the score (up to ×2.0)
  • keywords with weight < 1.0 (disliked topics) cut it (down to ×0.3)
  • no profile / no keywords → neutral ×1.0

vote_factor — the user's own vote on THIS story:
  • 👍 ×1.5   • 👎 ×0.5   • no vote ×1.0
"""

import time
import json
import re

from brain.models import Feedback, Interest, Story

# Weight bounds for learned interests
MAX_WEIGHT = 3.0
MIN_WEIGHT = 0.1
# Per-feedback keyword weight delta (like/dislike)
LIKE_DELTA = +0.15
DISLIKE_DELTA = -0.25
# How much a matching profile can push the signal up/down
MAX_BOOST = 2.0
MAX_PENALTY = 0.3

_STOP = {
    'the', 'and', 'for', 'with', 'from', 'this', 'that', 'has', 'its',
    'new', 'are', 'was', 'but', 'not', 'you', 'all', 'can', 'her',
    'had', 'she', 'his', 'how', 'what', 'when', 'will', 'your', 'about',
    'into', 'over', 'after', 'they', 'them', 'been', 'have', 'than',
    'only', 'also', 'more', 'some', 'such', 'very', 'just', 'like',
    'model', 'release', 'releases', 'launches', 'ai', 'using', 'use',
}

_KEYWORD_RE = re.compile(r'[a-z0-9][a-z0-9\-\.\+#]*')


def normalize_keywords(raw):
    """Normalize a keyword to its canonical form: lowercase, trimmed, max 40 chars."""
    value = str(raw or '').strip().lower().rstrip('.,;:!?')
    if len(value) > 40:
        value = value[:40]
    return value


def clean_keywords(keywords):
    """Dedupe + normalize a keyword list; drop junk."""
    seen = set()
    out = []
    for raw in keywords or []:
        key = normalize_keywords(raw)
        if not key or key in _STOP or len(key) < 3:
            continue
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def title_keywords(title):
    """Fallback keyword extraction from a title when a story has none yet."""
    words = [w for w in _KEYWORD_RE.findall((title or '').lower()) if len(w) >= 3]
    return clean_keywords(words)


def story_keywords(story):
    """A story's topic signature: brain keywords if present, else title tokens."""
    if not story.keywords:
        return title_keywords(story.title)
    return [normalize_keywords(k) for k in story.keywords]


_INTEREST_MAP_CACHE = None
_INTEREST_MAP_CACHE_AT = 0.0

def interest_map():
    """{keyword: weight} for the learned profile (memoized, 2s TTL)."""
    global _INTEREST_MAP_CACHE, _INTEREST_MAP_CACHE_AT
    from django.db import connection as _conn
    now = time.monotonic()
    if _conn.in_atomic_block:
        # inside a transaction (tests, atomic views): always read fresh
        return {i.keyword: i.weight for i in Interest.objects.all()}
    if _INTEREST_MAP_CACHE is None or (now - _INTEREST_MAP_CACHE_AT) > 2.0:
        _INTEREST_MAP_CACHE = {i.keyword: i.weight for i in Interest.objects.all()}
        _INTEREST_MAP_CACHE_AT = now
    return _INTEREST_MAP_CACHE

def invalidate_interest_map():
    """Drop the memoized profile after Interest mutations."""
    global _INTEREST_MAP_CACHE, _INTEREST_MAP_CACHE_AT
    _INTEREST_MAP_CACHE = None
    _INTEREST_MAP_CACHE_AT = 0.0


def apply_feedback_weights(keywords, value, delta):
    """Raise/lower interest weights for each keyword (like +, dislike −)."""
    if not keywords:
        return
    interests = Interest.objects.filter(keyword__in=keywords)
    existing = {i.keyword: i for i in interests}
    for keyword in keywords:
        interest = existing.get(keyword)
        if interest is None:
            Interest.objects.create(keyword=keyword, weight=max(MIN_WEIGHT, min(MAX_WEIGHT, 1.0 + delta)))
            continue
        interest.weight = max(MIN_WEIGHT, min(MAX_WEIGHT, interest.weight + delta))
        interest.save(update_fields=['weight', 'updated_at'])
    invalidate_interest_map()


def interest_factor(story, profile=None):
    """How well a story matches the learned profile (neutral ×1.0 with no data)."""
    if profile is None:
        profile = interest_map()
    if not profile:
        return 1.0
    keywords = story_keywords(story)
    if not keywords:
        return 1.0
    weights = [profile[k] for k in keywords if k in profile]
    if not weights:
        return 1.0
    mean = sum(weights) / len(weights)
    # mean 1.0 → ×1.0; mean 2.0 → ×1.5; mean 0.1 → ×0.4 (clamped)
    return max(MAX_PENALTY, min(MAX_BOOST, 0.5 + 0.5 * mean))


def vote_factor(story):
    """The user's vote on this story: like ×1.5, dislike ×0.5, none ×1.0."""
    try:
        feedback = story.feedback
    except (Feedback.DoesNotExist, ValueError):
        feedback = None
    if feedback is None:
        return 1.0
    return 1.5 if feedback.value > 0 else 0.5


def adjust_story_score(story, base_score):
    """Apply interest + vote factors to a base signal score."""
    return base_score * interest_factor(story) * vote_factor(story)


def extract_keywords_from_text(text):
    """Fallback extraction from pasted text when the brain call fails."""
    return clean_keywords([w for w in _KEYWORD_RE.findall((text or '').lower()) if len(w) >= 4][:40])

def _invalidate_on_interest_change(sender, instance, **kwargs):
    invalidate_interest_map()

from django.db.models.signals import post_save, post_delete
post_save.connect(_invalidate_on_interest_change, sender=Interest)
post_delete.connect(_invalidate_on_interest_change, sender=Interest)
