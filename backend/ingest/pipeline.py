"""The ingestion pipeline: fetch → dedupe → moderate → classify → summarize → rank.

Run via:  python manage.py ingest

Moderation modes (Setting key `moderation_mode`):
  auto   — the brain classifies and publishes everything (current behavior)
  hermes — new signals are held as `pending`; Hermes cron approves/rejects
           them via `pending_signals` + `moderate`, and only approved
           signals consume brain tokens.
"""

import json
import logging
import re

from django.db import transaction
from django.utils import timezone

from brain.client import BrainClient, BrainError, CLASSIFY_SYSTEM, CLASSIFY_USER, SUMMARIZE_SYSTEM, SUMMARIZE_USER
from brain.models import IngestRun, Setting, Signal, Story
from brain.taste import adjust_story_score, clean_keywords, interest_factor, vote_factor
from ingest.fetchers import content_hash, fetch_all

logger = logging.getLogger(__name__)

# Decay profile → half-life in hours (mirrors the frontend formula)
DECAY_HALF_LIFE = {'slow': 96, 'medium': 48, 'fast': 24, 'very_fast': 12}


def signal_score(story):
    """Importance × freshness decay. Same formula the frontend uses."""
    if not story.published_at:
        return story.importance
    age_hours = max(0, (timezone.now() - story.published_at).total_seconds() / 3600)
    half_life = DECAY_HALF_LIFE.get(story.decay, 72)
    return story.importance * (2.71828 ** (-age_hours / half_life))


def personal_signal_score(story):
    """The user-facing score: importance × freshness × interest × vote.

    The plain `signal_score` stays untouched so ingest ranking and tests keep
    their deterministic behavior; only what the dashboard displays (and sorts
    by) is personalized.
    """
    return adjust_story_score(story, signal_score(story))


def story_fit(story):
    """(interest_factor, vote_factor) for a story — shown as the 'matches' badge."""
    return interest_factor(story), vote_factor(story)


def moderation_mode():
    """Current moderation mode: 'hermes' (always — the brain never auto-publishes)."""
    return Setting.get('moderation_mode', 'hermes')


def youtube_enabled():
    """Whether the YouTube source is enabled."""
    return Setting.get('youtube_enabled', 'true') == 'true'


def youtube_search_enabled():
    """Whether interest-driven YouTube discovery is enabled."""
    return Setting.get('youtube_search_enabled', 'true') == 'true'


def _bounded_setting_int(key, default, minimum, maximum):
    """Read a bounded integer setting without letting bad values break ingest."""
    try:
        value = int(Setting.get(key, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def youtube_search_max_queries():
    """Maximum number of interest/seed queries per ingest cycle."""
    return _bounded_setting_int('youtube_search_max_queries', 6, 1, 12)


def youtube_search_results_per_query():
    """Maximum metadata results returned per discovery query."""
    return _bounded_setting_int('youtube_search_results_per_query', 5, 1, 10)


def source_blacklist():
    """Set of blacklisted source names (comma-separated in settings)."""
    raw = Setting.get('source_blacklist', '')
    if not raw:
        return set()
    return {name.strip() for name in raw.split(',') if name.strip()}


def _existing_stories_context(limit=12):
    """Recent stories as 'id: title' lines for the classifier's dedupe context."""
    stories = Story.objects.order_by('-published_at')[:limit]
    return '\n'.join(f'{story.pk}: {story.title}' for story in stories)


def _normalize(text):
    """Lowercase, strip punctuation, collapse whitespace."""
    return re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def _title_similarity(a, b):
    """Token-overlap similarity between two titles (0..1)."""
    tokens_a = set(_normalize(a).split())
    tokens_b = set(_normalize(b).split())
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / min(len(tokens_a), len(tokens_b))


def _find_local_duplicate(signal, threshold=0.6):
    """Cheap deterministic dedupe: title overlap against recent stories.

    Returns the matching Story or None. Runs before any brain call so
    obvious duplicates never cost a token.
    """
    best = None
    best_score = 0.0
    for story in Story.objects.order_by('-published_at')[:30]:
        score = _title_similarity(signal.title, story.title)
        if score > best_score:
            best, best_score = story, score
    return best if best_score >= threshold else None


def _classify(brain, signal, existing_context):
    """Ask the brain to classify a signal. Returns a dict or None on failure."""
    try:
        result = brain.chat_json(
            CLASSIFY_SYSTEM,
            CLASSIFY_USER.format(
                existing=existing_context,
                title=signal.title,
                source=signal.get_source_display(),
                text=(signal.text or '')[:1500],
            ),
            max_tokens=800,
            stage='classify',
            signal=signal,
        )
    except BrainError as exc:
        logger.warning('Classify failed for %s: %s', signal.url, exc)
        return None

    category = result.get('category', '')
    if category not in dict(Story.Category.choices):
        category = 'news'
    try:
        importance = float(result.get('importance', 0.5))
    except (TypeError, ValueError):
        importance = 0.5
    importance = max(0.0, min(1.0, importance))
    decay = result.get('decay', 'medium')
    if decay not in dict(Story.Decay.choices):
        decay = 'medium'
    return {
        'category': category,
        'importance': importance,
        'decay': decay,
        'is_duplicate': bool(result.get('is_duplicate')),
        'duplicate_of': result.get('duplicate_of'),
        'keywords': clean_keywords(result.get('keywords') or []),
        'title': (result.get('title') or signal.title).strip()[:500],
    }


def _summarize(brain, story):
    """Ask the brain for a 2-sentence brief. Returns a string or '' on failure."""
    texts = '\n\n'.join(
        f'[{s.get_source_display()}] {s.title}\n{s.text[:800]}'
        for s in story.signals.all()[:5]
    )
    try:
        result = brain.chat_json(
            SUMMARIZE_SYSTEM,
            SUMMARIZE_USER.format(title=story.title, category=story.get_category_display(), texts=texts),
            max_tokens=800,
            stage='summarize',
            story=story,
        )
        return (result.get('summary') or '').strip()
    except BrainError as exc:
        logger.warning('Summarize failed for story %s: %s', story.pk, exc)
        return ''


def _publish_signal(brain, signal, existing_context, run):
    """Classify an approved signal and create/attach its story. Returns the story or None."""
    result = _classify(brain, signal, existing_context)
    if not result:
        return None

    signal.category = result['category']
    signal.importance = result['importance']
    signal.processed = True

    if result['is_duplicate'] and result['duplicate_of']:
        try:
            target = Story.objects.get(pk=result['duplicate_of'])
            signal.is_duplicate = True
            signal.duplicate_of = target
            signal.save()
            target.signals.add(signal)
            run.stories_updated += 1
            return target
        except Story.DoesNotExist:
            pass  # fall through: treat as new story

    with transaction.atomic():
        story = Story.objects.create(
            title=result['title'],
            category=result['category'],
            importance=result['importance'],
            decay=result['decay'],
            keywords=result.get('keywords') or [],
            url=signal.url,
            video_id=signal.video_id,
            thumbnail=f'https://i.ytimg.com/vi/{signal.video_id}/hqdefault.jpg' if signal.video_id else '',
            published_at=signal.published_at or timezone.now(),
        )
        story.signals.add(signal)
        signal.duplicate_of = story
        signal.save()
        run.stories_created += 1

    summary = _summarize(brain, story)
    if summary:
        story.summary = summary
        story.save(update_fields=['summary'])
    return story


def run_ingest():
    """Execute one full ingestion cycle. Returns the IngestRun."""
    run = IngestRun.objects.create()
    brain = BrainClient()
    mode = moderation_mode()
    include_youtube = youtube_enabled()
    include_youtube_search = youtube_search_enabled()

    # 1. Fetch
    blacklist = source_blacklist()
    items, errors = fetch_all(
        include_youtube=include_youtube,
        include_youtube_search=include_youtube_search,
        youtube_search_max_queries=youtube_search_max_queries(),
        youtube_search_results_per_query=youtube_search_results_per_query(),
        blacklist=blacklist,
    )
    run.errors = '\n'.join(errors)
    run.signals_fetched = len(items)

    # 2. Persist new signals (dedupe by URL)
    new_signals = []
    for item in items:
        if not item.get('url'):
            continue
        _, created = Signal.objects.get_or_create(
            url=item['url'],
            defaults={
                'source': item['source'],
                'title': item['title'],
                'text': item.get('text', ''),
                'author': item.get('author', ''),
                'published_at': item.get('published_at'),
                'content_hash': content_hash(item['url'], item['title']),
                'video_id': item.get('video_id', ''),
            },
        )
        if created:
            new_signals.append(_)
    run.signals_new = len(new_signals)

    # 3. Dedupe + moderate/classify
    existing_context = _existing_stories_context()
    for signal in new_signals:
        # 3a. Cheap local dedupe first — obvious duplicates never cost a token.
        local_duplicate = _find_local_duplicate(signal)
        if local_duplicate:
            signal.is_duplicate = True
            signal.duplicate_of = local_duplicate
            signal.processed = True
            signal.save()
            local_duplicate.signals.add(signal)
            run.stories_updated += 1
            continue

        if mode == 'hermes':
            # Hold for Hermes moderation — no brain tokens spent yet.
            signal.moderation = Signal.Moderation.PENDING
            signal.moderated_by = ''
            signal.save()
            continue

        # auto mode: the brain moderates and publishes.
        signal.moderation = Signal.Moderation.APPROVED
        signal.moderated_by = 'auto'
        signal.save()
        _publish_signal(brain, signal, existing_context, run)

    run.status = IngestRun.Status.DONE
    run.finished_at = timezone.now()
    run.save()
    logger.info(
        'Ingest done (mode=%s): %d fetched, %d new, %d stories created, %d updated',
        mode, run.signals_fetched, run.signals_new, run.stories_created, run.stories_updated,
    )
    return run


def _log_moderation(signal, decision, moderator):
    """Record a moderation decision in BrainLog so the live stream shows it."""
    from brain.models import BrainLog
    BrainLog.objects.create(
        stage=BrainLog.Stage.MODERATE,
        signal=signal,
        system_prompt='',
        user_prompt='',
        response=json.dumps({'decision': decision, 'moderator': moderator}),
        ok=True,
        duration_ms=0,
    )


def moderate_signal(signal_id, decision, moderator='hermes'):
    """Approve or reject a pending signal. Approving publishes it via the brain.

    Returns (signal, story_or_none, error_or_none).
    """
    try:
        signal = Signal.objects.get(pk=signal_id)
    except Signal.DoesNotExist:
        return None, None, f'Signal {signal_id} not found'

    if signal.moderation != Signal.Moderation.PENDING:
        return signal, None, f'Signal {signal_id} is not pending (currently {signal.moderation})'

    if decision == 'reject':
        signal.moderation = Signal.Moderation.REJECTED
        signal.moderated_by = moderator
        signal.save()
        _log_moderation(signal, 'reject', moderator)
        return signal, None, None

    if decision == 'approve':
        signal.moderation = Signal.Moderation.APPROVED
        signal.moderated_by = moderator
        signal.save()
        _log_moderation(signal, 'approve', moderator)
        run = IngestRun.objects.create()
        brain = BrainClient()
        story = _publish_signal(brain, signal, _existing_stories_context(), run)
        if story is None:
            # Brain failures must not strand an item as approved without a
            # Story. Keep it retryable for the next moderation pass.
            signal.moderation = Signal.Moderation.PENDING
            signal.moderated_by = ''
            signal.save(update_fields=['moderation', 'moderated_by', 'updated_at'])
            run.status = IngestRun.Status.FAILED
            run.errors = 'Story publication failed; signal returned to pending for retry.'
            run.finished_at = timezone.now()
            run.save(update_fields=['status', 'errors', 'finished_at', 'updated_at'])
            return signal, None, f'Signal {signal_id} could not be published; returned to pending'

        # Deep research: fetch full text + brain analysis
        try:
            from ingest.research import research_story
            research_story(story)
        except Exception as exc:  # noqa: BLE001 — research must never break moderation
            logger.warning('Research failed for story %s: %s', story.pk, exc)
        run.status = IngestRun.Status.DONE
        run.finished_at = timezone.now()
        run.save()
        return signal, story, None

    return signal, None, f'Unknown decision: {decision}'
