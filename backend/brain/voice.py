"""Voice summary composition + generation.

Two kinds of spoken scripts, both written by the brain (DeepSeek V4 Flash):

- daily  — a natural spoken briefing of the day's top stories
- story  — a short spoken brief of a single story

Scripts are written for the ear: short sentences, no markdown, no URLs,
no symbols that a TTS voice would stumble over. Generation runs on the
RTX workstation (higgs) via brain/tts.py.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from brain.client import BrainClient, BrainError
from brain.models import Story, VoiceSummary
from brain.tts import DAILY_MODEL, DEFAULT_MODEL, TTSUnavailableError, generate_speech, tts_available
from ingest.pipeline import personal_signal_score

logger = logging.getLogger(__name__)

DAILY_TOP_N = 4
DAILY_MAX_CHARS = 18000
DAILY_TARGET_MIN_WORDS = 360
DAILY_TARGET_MAX_WORDS = 420
DAILY_FALLBACK_HOURS = 48
STORY_MAX_CHARS = 1200
CUSTOM_MAX_STORIES = 16
# Floor for a custom briefing script. Custom briefings have no fixed length,
# but a real one covering even a single story should be well over this; a
# collapsed stub would fall far below it.
CUSTOM_MIN_WORDS = 40
# Deep-dive custom briefing: a longer, slower, more relaxed spoken form.
DEEP_MAX_CHARS = 36000
DEEP_MIN_WORDS = 1200
DEEP_TARGET_WORDS = 3000
DEEP_MAX_TOKENS = 6000

BRIEFING_PROFILES = {
    2: {'label': 'Short', 'min_words': 180, 'max_words': 260, 'story_limit': 3},
    5: {'label': 'Medium', 'min_words': 450, 'max_words': 650, 'story_limit': 6},
    15: {'label': 'Long', 'min_words': 1200, 'max_words': 1700, 'story_limit': 10},
    30: {'label': 'Very long', 'min_words': 2500, 'max_words': 3300, 'story_limit': 16},
}
DENSE_FEED_THRESHOLD = 10

DAILY_SYSTEM = (
    'You write short spoken news briefings for a voice assistant. '
    'Respond ONLY with a JSON object. CRITICAL: Do NOT include any reasoning, '
    'explanation, or markdown. Output ONLY a single line of valid JSON.'
)

DAILY_USER = (
    'Write a two-to-three-minute spoken briefing for today\'s AI news. '
    f'Aim for {DAILY_TARGET_MIN_WORDS} to {DAILY_TARGET_MAX_WORDS} words, '
    'with a short introduction, one useful paragraph per story, and a brief close. '
    'Plain spoken language, no markdown, no URLs, no symbols. '
    'Spell out numbers and model names the way they are pronounced.\n\n'
    'Stories:\n{stories}\n\n'
    'JSON: {{"script": "..."}}'
)

STORY_SYSTEM = (
    'You write short spoken news summaries for a voice assistant. '
    'Respond ONLY with a JSON object. CRITICAL: Do NOT include any reasoning, '
    'explanation, or markdown. Output ONLY a single line of valid JSON.'
)

STORY_USER = (
    'Write a short spoken summary of this news story, about 20 seconds when read aloud. '
    'One or two sentences, plain spoken language, no markdown, no URLs, no symbols. '
    'Spell out numbers and model names the way they are pronounced.\n\n'
    'Title: {title}\nSummary: {summary}\n\n'
    'JSON: {{"script": "..."}}'
)

CUSTOM_SYSTEM = (
    'You write short spoken news briefings for a voice assistant. '
    'Respond ONLY with a JSON object. CRITICAL: Do NOT include any reasoning, '
    'explanation, or markdown. Output ONLY a single line of valid JSON.'
)

CUSTOM_USER = (
    'Write a spoken briefing that covers each of these stories in the given order, '
    'aiming for about {max_words} words total. '
    'Plain spoken language, no markdown, no URLs, no symbols. '
    'Spell out numbers and model names the way they are pronounced.\n\n'
    'Stories:\n{stories}\n\n'
    'JSON: {{"script": "..."}}'
)

DEEP_SYSTEM = (
    'You write long-form spoken news deep dives for a voice assistant. '
    'Respond ONLY with a JSON object. CRITICAL: Do NOT include any reasoning, '
    'explanation, or markdown. Output ONLY a single line of valid JSON.'
)

DEEP_USER = (
    'Write a deep-dive spoken briefing that covers each of these stories in the given order, '
    'aiming for about {max_words} words total. '
    'Go much deeper than a short briefing: give each story a substantial, '
    'relaxed, conversational treatment with background, context, and implications. '
    'Plain spoken language, no markdown, no URLs, no symbols. '
    'Spell out numbers and model names the way they are pronounced.\n\n'
    'Stories:\n{stories}\n\n'
    'JSON: {{"script": "..."}}'
)


def _story_lines(stories):
    """Compact per-story context for the composer prompt.

    The brain model reliably fails (empty response) on prompts with more
    than ~4 story items, so keep each line short and the count bounded.
    """
    lines = []
    for story in stories:
        summary = (story.summary or '').strip().replace('\n', ' ')
        lines.append(f'- {story.title} ({story.get_category_display()}): {summary[:80]}')
    return '\n'.join(lines)


def _compose(brain, system, user, max_tokens, stage, story=None, target_words=None):
    """One brain call for a spoken script. Returns the script string."""
    result = brain.chat_json(
        system,
        user,
        max_tokens=max_tokens,
        stage=stage,
        story=story,
        reasoning_effort='medium',
        schema={'script': str},
        target_words=target_words,
    )
    script = (result.get('script') or '').strip()
    if not script:
        raise BrainError('Brain returned an empty script')
    return script


def _previous_briefing_story_ids():
    """Story IDs used by the latest daily briefing, if any."""
    previous = VoiceSummary.objects.filter(kind=VoiceSummary.Kind.DAILY).order_by('-created_at').first()
    return set(previous.story_ids or []) if previous else set()


def _candidate_stories():
    """Fresh approved stories, excluding stories already in the latest briefing."""
    today = timezone.localdate()
    previous_ids = _previous_briefing_story_ids()
    stories = list(
        Story.objects.prefetch_related('signals')
        .filter(published_at__date=today)
        .exclude(pk__in=previous_ids)
    )
    cutoff = timezone.now() - timedelta(hours=DAILY_FALLBACK_HOURS)
    if len(stories) < max(profile['story_limit'] for profile in BRIEFING_PROFILES.values()):
        existing_ids = {story.pk for story in stories}
        fallback = list(
            Story.objects.prefetch_related('signals')
            .filter(published_at__gte=cutoff)
            .exclude(pk__in=previous_ids | existing_ids)
        )
        stories.extend(fallback)
    stories.sort(key=personal_signal_score, reverse=True)
    return stories


def briefing_options(stories=None):
    """Return selectable approximate lengths and dense-feed recommendation."""
    stories = list(stories) if stories is not None else _candidate_stories()
    dense = len(stories) >= DENSE_FEED_THRESHOLD
    return {
        'options': [
            {'minutes': minutes, 'label': profile['label'], 'highlighted': minutes == 30 and dense}
            for minutes, profile in BRIEFING_PROFILES.items()
        ],
        'dense': dense,
        'fresh_story_count': len(stories),
        'recommended_minutes': 30 if dense else 15,
    }


def _top_stories(limit=DAILY_TOP_N, minutes=None):
    """Fresh stories sized for the requested approximate briefing length."""
    if minutes is not None:
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            minutes = 15
        profile = BRIEFING_PROFILES.get(minutes, BRIEFING_PROFILES[15])
        limit = profile['story_limit']
    return _candidate_stories()[:limit]


def _daily_user(minutes):
    profile = BRIEFING_PROFILES.get(minutes, BRIEFING_PROFILES[15])
    return (
        f'Write an approximately {minutes}-minute spoken briefing for today\'s AI news. '
        f'Aim for {profile["min_words"]} to {profile["max_words"]} words. The previous standard was a two-to-three-minute briefing at {DAILY_TARGET_MIN_WORDS} to {DAILY_TARGET_MAX_WORDS} words; '
        'with a short introduction, one useful paragraph per story, and a brief close. '
        'Plain spoken language, no markdown, no URLs, no symbols. '
        'Spell out numbers and model names the way they are pronounced.\n\n'
        'Stories:\n{stories}\n\n'
        'JSON: {{"script": "..."}}'
    )


def compose_daily_script(brain=None, minutes=15):
    """Brain-written spoken briefing for the requested approximate length."""
    brain = brain or BrainClient()
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        minutes = 15
    profile = BRIEFING_PROFILES.get(minutes, BRIEFING_PROFILES[15])
    minutes = minutes if minutes in BRIEFING_PROFILES else 15
    stories = _top_stories(limit=profile['story_limit'], minutes=minutes)
    if not stories:
        raise BrainError('No fresh stories available to summarize')
    script = _compose(
        brain,
        DAILY_SYSTEM,
        _daily_user(minutes).format(stories=_story_lines(stories)),
        max_tokens=max(1200, profile['max_words'] * 2),
        stage='voice_daily',
        target_words=profile['max_words'],
    )
    # Guard against under-generation (regression: a Long briefing collapsed to
    # a single closing paragraph and was published as one chunk / 'only the
    # last chunk was delivered'). If the model returns a stub below this
    # length's minimum, fail loudly instead of publishing a short clip.
    if len(script.split()) < profile['min_words']:
        raise BrainError(
            f'Composed briefing script is too short for {profile["label"]}: '
            f'{len(script.split())} words < {profile["min_words"]} minimum'
        )
    if len(script) > DAILY_MAX_CHARS:
        script = script[:DAILY_MAX_CHARS]
    return script, stories


def compose_story_script(story, brain=None):
    """Brain-written short spoken brief for a single story."""
    brain = brain or BrainClient()
    script = _compose(
        brain,
        STORY_SYSTEM,
        STORY_USER.format(title=story.title, summary=(story.summary or '')),
        max_tokens=600,
        stage='voice_story',
        story=story,
    )
    if len(script) > STORY_MAX_CHARS:
        script = script[:STORY_MAX_CHARS]
    return script


def compose_custom_script(stories, brain=None, max_words=900, deep=False):
    """Brain-written spoken briefing covering exactly the given stories.

    Unlike the daily composer, this does NOT auto-select stories and does NOT
    enforce a minutes profile: the caller supplies the exact story list.

    When ``deep`` is True, produce a longer, slower, more relaxed deep dive
    (~3000 words) with a deeper per-topic prompt and a larger token budget.
    """
    brain = brain or BrainClient()
    stories = list(stories or [])
    if not stories:
        raise BrainError('No stories provided for a custom briefing')
    if len(stories) > CUSTOM_MAX_STORIES:
        raise BrainError(f'Custom briefing supports at most {CUSTOM_MAX_STORIES} stories')
    if deep:
        max_words = DEEP_TARGET_WORDS
        system = DEEP_SYSTEM
        user = DEEP_USER.format(max_words=max_words, stories=_story_lines(stories))
        max_tokens = DEEP_MAX_TOKENS
        min_words = DEEP_MIN_WORDS
        max_chars = DEEP_MAX_CHARS
        stage = 'voice_custom_deep'
    else:
        system = CUSTOM_SYSTEM
        user = CUSTOM_USER.format(max_words=max_words, stories=_story_lines(stories))
        max_tokens = 2000
        min_words = CUSTOM_MIN_WORDS
        max_chars = DAILY_MAX_CHARS
        stage = 'voice_custom'
    script = _compose(
        brain,
        system,
        user,
        max_tokens=max_tokens,
        stage=stage,
        target_words=max_words,
    )
    if not script:
        raise BrainError('Brain returned an empty script')
    # Guard against under-generation (regression: a custom briefing collapsed
    # to a stub and was published as a short clip). Fail loudly below the floor.
    if len(script.split()) < min_words:
        raise BrainError(
            f'Composed custom briefing script is too short: '
            f'{len(script.split())} words < {min_words} minimum'
        )
    if len(script) > max_chars:
        script = script[:max_chars]
    return script


def _save_audio(summary, script, model=DEFAULT_MODEL):
    """Generate the WAV and attach it to the VoiceSummary row."""
    media_root = Path(settings.MEDIA_ROOT)
    filename = f'voice/{summary.kind}-{summary.pk}.wav'
    output = media_root / filename
    info = generate_speech(script, output, model=model)
    summary.audio = filename
    summary.duration_seconds = info['duration_seconds']
    summary.model = info['model']
    summary.save(update_fields=['audio', 'duration_seconds', 'model'])
    return summary


def generate_daily_summary(brain=None, model=DAILY_MODEL, minutes=15):
    """Compose + generate a new daily voice briefing."""
    if not tts_available():
        raise TTSUnavailableError('Local TTS stack is not available on this machine')

    script, stories = compose_daily_script(brain, minutes=minutes)
    summary = VoiceSummary.objects.create(
        kind=VoiceSummary.Kind.DAILY,
        title=f'Briefing · {BRIEFING_PROFILES.get(int(minutes), BRIEFING_PROFILES[15])["label"]} · {timezone.localdate().isoformat()}',
        script=script,
        story_ids=[s.pk for s in stories],
    )
    try:
        _save_audio(summary, script, model=model)
    except Exception:
        summary.delete()
        raise
    return summary


def generate_story_summary(story, brain=None, model=DEFAULT_MODEL):
    """Compose + generate a new short spoken brief for one story.

    Every successful generation is retained so the player can expose previous
    versions in the audio archive. Returns the new VoiceSummary row, or raises
    BrainError / TTSUnavailableError.
    """
    if not tts_available():
        raise TTSUnavailableError('Local TTS stack is not available on this machine')

    script = compose_story_script(story, brain)
    summary = VoiceSummary.objects.create(
        kind=VoiceSummary.Kind.STORY,
        story=story,
        title=story.title[:200],
        script=script,
        story_ids=[story.pk],
    )
    try:
        _save_audio(summary, script, model=model)
    except Exception:
        summary.delete()
        raise
    return summary
