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
DAILY_MAX_CHARS = 5000
DAILY_TARGET_MIN_WORDS = 360
DAILY_TARGET_MAX_WORDS = 420
DAILY_FALLBACK_HOURS = 48
STORY_MAX_CHARS = 1200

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


def _compose(brain, system, user, max_tokens, stage, story=None):
    """One brain call for a spoken script. Returns the script string."""
    result = brain.chat_json(
        system,
        user,
        max_tokens=max_tokens,
        stage=stage,
        story=story,
    )
    script = (result.get('script') or '').strip()
    if not script:
        raise BrainError('Brain returned an empty script')
    return script


def _top_stories(limit=DAILY_TOP_N):
    """The current day's stories, with a bounded recent fallback."""
    today = timezone.localdate()
    stories = list(
        Story.objects.prefetch_related('signals')
        .filter(published_at__date=today)
    )
    if len(stories) < limit:
        cutoff = timezone.now() - timedelta(hours=DAILY_FALLBACK_HOURS)
        existing_ids = {story.pk for story in stories}
        fallback = list(
            Story.objects.prefetch_related('signals')
            .filter(published_at__gte=cutoff)
            .exclude(pk__in=existing_ids)
        )
        stories.extend(fallback)
    stories.sort(key=personal_signal_score, reverse=True)
    return stories[:limit]


def compose_daily_script(brain=None):
    """Brain-written spoken briefing for the day's top stories."""
    brain = brain or BrainClient()
    stories = _top_stories()
    if not stories:
        raise BrainError('No stories available to summarize')
    script = _compose(
        brain,
        DAILY_SYSTEM,
        DAILY_USER.format(stories=_story_lines(stories)),
        max_tokens=1200,
        stage='voice_daily',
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


def generate_daily_summary(brain=None, model=DAILY_MODEL):
    """Compose + generate today's daily voice briefing.

    Replaces any previous daily summary (one per day). Returns the
    VoiceSummary row, or raises BrainError / TTSUnavailableError.
    """
    if not tts_available():
        raise TTSUnavailableError('Local TTS stack is not available on this machine')

    script, stories = compose_daily_script(brain)
    summary = VoiceSummary.objects.create(
        kind=VoiceSummary.Kind.DAILY,
        title=f'Daily briefing · {timezone.localdate().isoformat()}',
        script=script,
        story_ids=[s.pk for s in stories],
    )
    try:
        _save_audio(summary, script, model=model)
    except Exception:
        summary.delete()
        raise
    # Keep only the latest daily summary.
    VoiceSummary.objects.filter(kind=VoiceSummary.Kind.DAILY).exclude(pk=summary.pk).delete()
    return summary


def generate_story_summary(story, brain=None, model=DEFAULT_MODEL):
    """Compose + generate a short spoken brief for one story.

    Replaces any previous story brief for the same story. Returns the
    VoiceSummary row, or raises BrainError / TTSUnavailableError.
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
    VoiceSummary.objects.filter(
        kind=VoiceSummary.Kind.STORY, story=story
    ).exclude(pk=summary.pk).delete()
    return summary
