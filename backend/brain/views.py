"""API views for the AI Knowledge Space."""

import json
import threading
from pathlib import Path

from django.db.models import Q
from rest_framework.decorators import api_view
from rest_framework.response import Response

from brain.models import Setting, Story
from brain.serializers import StorySerializer
from ingest.pipeline import personal_signal_score, run_ingest


@api_view(['GET'])
def story_list(request):
    """Feed + Must Know + trending in one endpoint.

    Query params:
      category  — filter by category slug
      q         — full-text-ish search over title/summary/source
      trend     — comma-separated story ids (trending topic filter)
    """
    queryset = Story.objects.prefetch_related('signals').all()

    category = request.query_params.get('category')
    if category and category != 'all':
        queryset = queryset.filter(category=category)

    query = request.query_params.get('q', '').strip()
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query)
            | Q(summary__icontains=query)
            | Q(signals__title__icontains=query)
        ).distinct()

    trend = request.query_params.get('trend')
    if trend:
        ids = [int(pk) for pk in trend.split(',') if pk.isdigit()]
        if ids:
            queryset = queryset.filter(pk__in=ids)

    stories = sorted(queryset, key=personal_signal_score, reverse=True)
    return Response(StorySerializer(stories, many=True).data)


@api_view(['GET'])
def story_detail(request, pk):
    """Single story for the drawer."""
    try:
        story = Story.objects.prefetch_related('signals').get(pk=pk)
    except Story.DoesNotExist:
        return Response({'detail': 'Not found.'}, status=404)
    return Response(StorySerializer(story).data)


@api_view(['GET'])
def story_logs(request, pk):
    """The brain's chat log for a story — raw prompts and responses."""
    from brain.models import BrainLog
    logs = BrainLog.objects.filter(story_id=pk)[:20]
    return Response([
        {
            'stage': log.stage,
            'ok': log.ok,
            'error': log.error,
            'duration_ms': log.duration_ms,
            'system_prompt': log.system_prompt,
            'user_prompt': log.user_prompt,
            'response': log.response,
            'created_at': log.created_at.isoformat(),
        }
        for log in logs
    ])


def _settings_payload():
    """Serializable source and scoring settings for the options panel."""
    return {
        'moderation_mode': Setting.get('moderation_mode', 'hermes'),
        'youtube_enabled': Setting.get('youtube_enabled', 'true') == 'true',
        'youtube_search_enabled': Setting.get('youtube_search_enabled', 'true') == 'true',
        'youtube_search_max_queries': _read_bounded_setting('youtube_search_max_queries', 6, 1, 12),
        'youtube_search_results_per_query': _read_bounded_setting('youtube_search_results_per_query', 5, 1, 10),
        'source_blacklist': Setting.get('source_blacklist', ''),
        'signal_formula': {
            'formula': 'signal = importance × e^(−age / half_life)',
            'half_lives': {'slow': '96h (4d)', 'medium': '48h (2d)', 'fast': '24h (1d)', 'very_fast': '12h (12h)'},
            'explanation': (
                'The signal score combines two things: how important the brain '
                'judged the story (0.0–1.0) and how fresh it is. Freshness decays '
                'exponentially — a story loses half its freshness after its '
                'half-life (models/research: 7 days, products: 3 days, news: 1 day, '
                'social: 12 hours). A 0.9-importance story published 1 hour ago '
                'scores higher than a 0.9 story from 3 days ago.'
            ),
        },
    }


def _read_bounded_setting(key, default, minimum, maximum):
    """Read an integer setting and clamp legacy/bad values to a safe range."""
    try:
        value = int(Setting.get(key, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


@api_view(['GET', 'POST'])
def settings_view(request):
    """Read or update dashboard settings (moderation mode, source toggles, blacklist)."""
    if request.method == 'GET':
        return Response(_settings_payload())

    data = request.data or {}
    if 'moderation_mode' in data:
        mode = data['moderation_mode']
        if mode not in dict(Setting.ModerationMode.choices):
            return Response({'detail': f'Invalid moderation_mode: {mode}'}, status=400)
        Setting.set('moderation_mode', mode)
    if 'youtube_enabled' in data:
        Setting.set('youtube_enabled', 'true' if data['youtube_enabled'] else 'false')
    if 'youtube_search_enabled' in data:
        Setting.set('youtube_search_enabled', 'true' if data['youtube_search_enabled'] else 'false')
    for key, minimum, maximum in (
        ('youtube_search_max_queries', 1, 12),
        ('youtube_search_results_per_query', 1, 10),
    ):
        if key not in data:
            continue
        try:
            value = int(data[key])
        except (TypeError, ValueError):
            return Response({'detail': f'{key} must be an integer'}, status=400)
        if not minimum <= value <= maximum:
            return Response({'detail': f'{key} must be between {minimum} and {maximum}'}, status=400)
        Setting.set(key, str(value))
    if 'source_blacklist' in data:
        Setting.set('source_blacklist', str(data['source_blacklist']))

    return Response(_settings_payload())


@api_view(['GET'])
def queue_view(request):
    """Moderation queue status + preview for the dashboard header.

    Lets the UI show that the Hermes moderation pipeline is alive:
    how many signals are waiting, a peek at the queue, and when the
    brain last did anything (classify / summarize / research).
    """
    from brain.models import BrainLog, Signal

    pending = Signal.objects.filter(moderation=Signal.Moderation.PENDING).order_by('-published_at')
    preview = [
        {
            'id': signal.pk,
            'source': signal.get_source_display(),
            'title': signal.title,
            'author': signal.author,
            'published_at': signal.published_at.isoformat() if signal.published_at else None,
        }
        for signal in pending[:8]
    ]
    last = BrainLog.objects.order_by('-created_at').first()
    return Response({
        'pending_count': pending.count(),
        'preview': preview,
        'last_activity_at': last.created_at.isoformat() if last else None,
        'last_activity_stage': last.stage if last else None,
    })


@api_view(['GET'])
def stream_view(request):
    """Live activity stream: brain calls + moderation decisions.

    Query params:
      since  — ISO timestamp; only events after it are returned (polling)
      limit  — max events (default 50)
    """
    from brain.models import BrainLog

    since = request.query_params.get('since')
    limit = min(int(request.query_params.get('limit', 50)), 200)

    qs = BrainLog.objects.select_related('story', 'signal').order_by('-created_at')
    if since:
        try:
            from django.utils.dateparse import parse_datetime
            parsed = parse_datetime(since)
            if parsed:
                qs = qs.filter(created_at__gt=parsed)
        except ValueError:
            pass

    events = []
    for log in qs[:limit]:
        decision = None
        if log.stage == BrainLog.Stage.MODERATE:
            try:
                decision = json.loads(log.response or '{}').get('decision')
            except ValueError:
                pass
        events.append({
            'id': log.pk,
            'stage': log.stage,
            'ok': log.ok,
            'error': log.error,
            'duration_ms': log.duration_ms,
            'created_at': log.created_at.isoformat(),
            'story': {
                'id': log.story_id,
                'title': log.story.title if log.story else None,
            } if log.story_id else None,
            'signal': {
                'id': log.signal_id,
                'title': log.signal.title if log.signal else None,
                'source': log.signal.get_source_display() if log.signal else None,
            } if log.signal_id else None,
            'decision': decision,
        })
    return Response({'events': events})


@api_view(['POST'])
def story_feedback(request, pk):
    """Vote on a story: {'value': 1 | -1 | 0} (0 removes the vote).

    Liking raises the interest weights of the story's keywords (similar future
    stories rank higher); disliking lowers them (similar stories sink).
    """
    from brain.models import Feedback
    from brain.taste import DISLIKE_DELTA, LIKE_DELTA, apply_feedback_weights, story_keywords

    try:
        story = Story.objects.get(pk=pk)
    except Story.DoesNotExist:
        return Response({'detail': 'Not found.'}, status=404)

    try:
        value = int((request.data or {}).get('value', 0))
    except (TypeError, ValueError):
        value = 0
    if value not in (-1, 0, 1):
        return Response({'detail': 'value must be 1, -1 or 0'}, status=400)

    keywords = story_keywords(story)
    delta = None
    if value == 0:
        Feedback.objects.filter(story=story).delete()
    else:
        Feedback.objects.update_or_create(story=story, defaults={'value': value})
        delta = LIKE_DELTA if value > 0 else DISLIKE_DELTA
        apply_feedback_weights(keywords, value, delta)

    return Response({
        'story_id': story.pk,
        'value': value,
        'signal': round(personal_signal_score(story) * 100),
        'keywords': keywords,
        'weight_delta': delta,
    })


@api_view(['GET', 'POST'])
def interests_view(request):
    """The learned interest profile.

    GET  — list of {keyword, weight}, strongest first.
    POST — teach the profile: {'text': '...'} and/or {'url': '...'}. The brain
           extracts topic keywords which are upserted at neutral weight.
           'delete': ['kw1', ...] removes keywords (optional).
    """
    from brain.models import Interest
    from brain.interests import learn_from_text

    if request.method == 'GET':
        return Response({
            'interests': [
                {'keyword': i.keyword, 'weight': i.weight}
                for i in Interest.objects.all()
            ],
        })

    data = request.data or {}
    removed = []
    added = []

    for keyword in data.get('delete', []) or []:
        deleted, _ = Interest.objects.filter(keyword=str(keyword).strip().lower()).delete()
        if deleted:
            removed.append(str(keyword).strip().lower())

    text = (data.get('text') or '').strip()
    url = (data.get('url') or '').strip()
    if text or url:
        interests = learn_from_text(text=text or None, url=url or None)
        added = [i.keyword for i in interests]

    return Response({
        'added': added,
        'removed': removed,
        'interests': [
            {'keyword': i.keyword, 'weight': i.weight}
            for i in Interest.objects.all()
        ],
    })


@api_view(['POST'])
def story_find_more(request, pk):
    """Active search: find similar stories for a liked post.

    Searches the story's keywords (arXiv + Reddit) and queues new signals for
    the normal Hermes moderation pipeline — nothing bypasses moderation.
    """
    from brain.find_more import find_more

    try:
        story = Story.objects.get(pk=pk)
    except Story.DoesNotExist:
        return Response({'detail': 'Not found.'}, status=404)

    result = find_more(story)
    return Response(result)


@api_view(['GET', 'POST'])
def voice_view(request):
    """Voice summaries: the daily briefing + per-story briefs.

    GET  — latest daily summary + all story briefs (audio URLs).
    POST — generate the daily briefing now (header button).
    """
    from brain.models import VoiceSummary
    from brain.voice import generate_daily_summary

    if request.method == 'POST':
        try:
            summary = generate_daily_summary()
        except Exception as exc:  # noqa: BLE001 — surface a clean message
            return Response({'detail': str(exc)}, status=503)
        return Response(_voice_summary_payload(summary))

    daily = VoiceSummary.objects.filter(kind=VoiceSummary.Kind.DAILY).first()
    story_briefs = VoiceSummary.objects.filter(kind=VoiceSummary.Kind.STORY)
    return Response({
        'daily': _voice_summary_payload(daily) if daily else None,
        'stories': {
            str(brief.story_id): _voice_summary_payload(brief)
            for brief in story_briefs
        },
    })


@api_view(['POST'])
def voice_story_view(request, pk):
    """Generate a short spoken brief for one story (drawer button)."""
    from brain.models import Story, VoiceSummary
    from brain.voice import generate_story_summary

    try:
        story = Story.objects.get(pk=pk)
    except Story.DoesNotExist:
        return Response({'detail': 'Not found.'}, status=404)

    try:
        summary = generate_story_summary(story)
    except Exception as exc:  # noqa: BLE001
        return Response({'detail': str(exc)}, status=503)
    return Response(_voice_summary_payload(summary))


def _voice_summary_payload(summary):
    """API shape for one VoiceSummary row."""
    return {
        'id': summary.pk,
        'kind': summary.kind,
        'title': summary.title,
        'script': summary.script,
        'audio_url': summary.audio.url if summary.audio else None,
        'duration_seconds': summary.duration_seconds,
        'model': summary.model,
        'story_ids': summary.story_ids,
        'created_at': summary.created_at.isoformat(),
    }


@api_view(['POST'])
def ingest_run(request):
    """Trigger an ingestion cycle immediately (refresh button).

    Runs in a background thread so the request returns instantly. When the
    ingest finishes, the Hermes moderation job is fired so new signals are
    reviewed right away (no 30-min watchdog delay).
    """
    def _run_and_moderate():
        try:
            run_ingest()
        finally:
            # Fire the Hermes moderation job so the queue is reviewed now.
            # Fire-and-forget: the CLI blocks until the job completes, so
            # detach it — killing this thread must not kill the moderation.
            import subprocess
            hermes_bin = str(Path.home() / '.hermes' / 'hermes-agent' / 'venv' / 'bin' / 'hermes')
            try:
                subprocess.Popen(
                    [hermes_bin, 'cron', 'run', '46238fa7c795'],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:  # noqa: BLE001 — moderation trigger must never break ingest
                pass

    thread = threading.Thread(target=_run_and_moderate, daemon=True)
    thread.start()
    return Response({'status': 'started', 'message': 'Ingestion cycle started — fresh data in ~30s'})
