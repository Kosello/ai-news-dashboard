"""API views for the AI Knowledge Space."""

import json
import logging
import threading

from django.db.models import Q
from datetime import timedelta
from django.utils import timezone
from django.conf import settings
from rest_framework.decorators import api_view
from rest_framework.response import Response

from brain.models import CurationRouteOption, Setting, Story
from brain.routing import (
    get_curation_settings,
    make_route_key,
    save_curation_selection,
    validate_reasoning_level,
    validate_route_model,
)
from brain.provider_catalog import ProviderCatalogError, get_provider_catalog
from brain.tts_routing import get_tts_settings, handle_tts_provider, save_tts_selection, scan_local_tts
from brain.serializers import StoryDetailSerializer, StoryListSerializer
from ingest.pipeline import personal_signal_score, run_ingest

logger = logging.getLogger(__name__)


@api_view(['GET'])
def story_list(request):
    """Feed + Must Know + trending in one endpoint.
    Query params: category, q, trend, limit, offset, full=1."""

    DEFAULT_LIMIT = 120
    queryset = Story.objects.prefetch_related('signals', 'feedback').all()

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

    if request.query_params.get('full') in ('1', 'true'):
        return Response(StoryDetailSerializer(stories, many=True).data)

    try:
        limit = max(1, min(int(request.query_params.get('limit', DEFAULT_LIMIT)), 500))
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    try:
        offset = max(0, int(request.query_params.get('offset', 0)))
    except (TypeError, ValueError):
        offset = 0

    total = len(stories)
    page = stories[offset:offset + limit]
    return Response({
        'items': StoryListSerializer(page, many=True).data,
        'total': total,
        'limit': limit,
        'offset': offset,
    })


@api_view(['GET'])
def story_detail(request, pk):
    """Single story for the drawer."""
    try:
        story = Story.objects.prefetch_related('signals').get(pk=pk)
    except Story.DoesNotExist:
        return Response({'detail': 'Not found.'}, status=404)
    return Response(StoryDetailSerializer(story).data)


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
    manual_host = Setting.get('manual_briefing_tts_host', 'pc').strip().lower()
    if manual_host not in ('pc', 'jetson', 'auto'):
        manual_host = 'pc'
    return {
        'moderation_mode': 'worker' if Setting.get('moderation_mode', 'worker') == 'hermes' else Setting.get('moderation_mode', 'worker'),
        'manual_briefing_tts_host': manual_host,
        'youtube_enabled': Setting.get('youtube_enabled', 'true') == 'true',
        'youtube_search_enabled': Setting.get('youtube_search_enabled', 'true') == 'true',
        'youtube_search_max_queries': _read_bounded_setting('youtube_search_max_queries', 6, 1, 12),
        'youtube_search_results_per_query': _read_bounded_setting('youtube_search_results_per_query', 5, 1, 10),
        'source_blacklist': Setting.get('source_blacklist', ''),
        'curation': get_curation_settings(),
        'tts': get_tts_settings(),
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


@api_view(['GET'])
def provider_models_view(request):
    """Return provider/model metadata from the authenticated Pi bridge."""
    try:
        return Response(get_provider_catalog())
    except ProviderCatalogError as exc:
        return Response({'providers': [], 'detail': str(exc)}, status=503)


def _handle_curation_option(data):
    """Create or update route metadata; credentials never enter this payload."""
    payload = data.get('curation_option') or {}
    if not isinstance(payload, dict):
        raise ValueError('curation_option must be an object')
    action = payload.get('action', 'create')
    provider_choices = dict(CurationRouteOption.Provider.choices)

    if action == 'create':
        label = str(payload.get('label') or '').strip()
        provider = str(payload.get('provider') or '').strip()
        if not label or len(label) > 120:
            raise ValueError('label must contain 1-120 characters')
        if provider not in provider_choices:
            raise ValueError(f'provider must be one of: {", ".join(provider_choices)}')
        model = validate_route_model(provider, payload.get('model'))
        reasoning = validate_reasoning_level(payload.get('reasoning'))
        key = str(payload.get('key') or make_route_key(label, model)).strip().lower()
        if not key or len(key) > 64 or not key.replace('-', '').isalnum() or not key[0].isalnum():
            raise ValueError('key must contain 1-64 lowercase letters, numbers, or hyphens')
        if CurationRouteOption.objects.filter(key=key).exists():
            raise ValueError(f'curation option already exists: {key}')
        CurationRouteOption.objects.create(
            key=key,
            label=label,
            provider=provider,
            model=model,
            reasoning=reasoning,
            enabled=bool(payload.get('enabled', True)),
            built_in=False,
        )
        return

    key = str(payload.get('key') or '').strip()
    try:
        option = CurationRouteOption.objects.get(key=key)
    except CurationRouteOption.DoesNotExist as exc:
        raise ValueError(f'curation option not found: {key}') from exc

    if action not in {'update', 'toggle'}:
        raise ValueError('curation_option action must be create, update, or toggle')
    if 'label' in payload:
        label = str(payload.get('label') or '').strip()
        if not label or len(label) > 120:
            raise ValueError('label must contain 1-120 characters')
        option.label = label
    if 'provider' in payload:
        provider = str(payload.get('provider') or '').strip()
        if provider not in provider_choices:
            raise ValueError(f'provider must be one of: {", ".join(provider_choices)}')
        option.provider = provider
    if 'model' in payload:
        option.model = validate_route_model(option.provider, payload.get('model'))
    if 'reasoning' in payload:
        option.reasoning = validate_reasoning_level(payload.get('reasoning'))
    if action == 'toggle' or 'enabled' in payload:
        enabled = bool(payload.get('enabled'))
        if not enabled:
            active = get_curation_settings()
            active_keys = {active['primary']['key'], *(item['key'] for item in active['fallbacks'])}
            if option.key in active_keys:
                raise ValueError('select a different route before disabling the active option')
        option.enabled = enabled
    option.save()


@api_view(['GET', 'POST'])
def settings_view(request):
    """Read or update dashboard, source, and curation route settings."""
    if request.method == 'GET':
        return Response(_settings_payload())

    data = request.data or {}
    try:
        if 'curation_option' in data:
            _handle_curation_option(data)
        if 'curation' in data:
            curation = data['curation'] or {}
            if not isinstance(curation, dict):
                raise ValueError('curation must be an object')
            save_curation_selection(curation.get('primary'), curation.get('fallbacks', []))
        if 'tts' in data:
            tts = data['tts'] or {}
            if not isinstance(tts, dict):
                raise ValueError('tts must be an object')
            save_tts_selection(tts.get('primary'), tts.get('fallbacks', []))
        if 'tts_provider' in data:
            handle_tts_provider(data['tts_provider'])
        if 'scan_tts' in data:
            scan = scan_local_tts()
            return Response({'scan': scan})
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=400)

    if 'moderation_mode' in data:
        mode = data['moderation_mode']
        if mode not in dict(Setting.ModerationMode.choices):
            return Response({'detail': f'Invalid moderation_mode: {mode}'}, status=400)
        Setting.set('moderation_mode', mode)
    if 'manual_briefing_tts_host' in data:
        host = str(data['manual_briefing_tts_host']).strip().lower()
        if host not in ('pc', 'jetson', 'auto'):
            return Response({'detail': 'manual_briefing_tts_host must be one of: pc, jetson, auto'}, status=400)
        Setting.set('manual_briefing_tts_host', host)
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
def health_view(request):
    """Cheap liveness probe: process up + DB reachable. No heavy serialization."""
    from django.db import connection

    from django.http import JsonResponse

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        return JsonResponse({"status": "ok", "db": True})
    except Exception:
        return JsonResponse({"status": "degraded", "db": False}, status=503)


def _generation_queue_position(job) -> int:
    """How many other active jobs run before this one."""
    from brain.models import BriefingJob
    return BriefingJob.objects.filter(
        status__in=(BriefingJob.Status.QUEUED, BriefingJob.Status.RETRYING),
        requested_at__lt=job.requested_at,
    ).count()


@api_view(['GET'])
def queue_view(request):
    """Moderation queue status + preview for the dashboard header.

    Lets the UI show that the Hermes moderation pipeline is alive:
    how many signals are waiting, a peek at the queue, and when the
    brain last did anything (classify / summarize / research).
    """
    from brain.models import (
        BrainLog,
        ModerationDispatch,
        Signal,
        SignalPublicationJob,
        StoryResearchJob,
    )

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
    publication = SignalPublicationJob.objects.all()
    research = StoryResearchJob.objects.all()
    dispatch = ModerationDispatch.objects.order_by('-updated_at').first()

    # Task 20: durable moderation observability (no new screen).
    from brain.models import ModerationBatch

    if dispatch is None or not dispatch.execution_enabled:
        # Task 17 semantics: disabled dispatches are invisible to the worker;
        # the global view therefore reports 'none' unless a live dispatch exists.
        dispatch_state = 'none' if dispatch is None else 'none'
        dispatch_attempts = dispatch.attempts if dispatch else 0
        dispatch_retry_at = None
        dispatch_error = ''
    elif dispatch.status in (
        ModerationDispatch.Status.FAILED,
        ModerationDispatch.Status.MODERATED,
    ):
        dispatch_state = 'blocked' if dispatch.attempts >= 5 else dispatch.status
        dispatch_attempts = dispatch.attempts
        dispatch_retry_at = (
            dispatch.next_attempt_at.isoformat() if dispatch.next_attempt_at else None
        )
        dispatch_error = (dispatch.last_error or '')[:300]
    else:
        dispatch_state = 'waiting'
        dispatch_attempts = dispatch.attempts
        dispatch_retry_at = (
            dispatch.next_attempt_at.isoformat() if dispatch.next_attempt_at else None
        )
        dispatch_error = (dispatch.last_error or '')[:300]

    live_batch = (
        ModerationBatch.objects.filter(ingest_run_id=dispatch.ingest_run_id)
        .exclude(status=ModerationBatch.Status.COMPLETED)
        .exclude(status=ModerationBatch.Status.CANCELLED)
        .order_by('-updated_at')
        .first()
        if dispatch else None
    )

    pub_active = (
        publication.filter(status__in=(
            SignalPublicationJob.Status.QUEUED,
            SignalPublicationJob.Status.RUNNING,
            SignalPublicationJob.Status.RETRYING,
        )).exists()
    )
    if pub_active:
        briefing_waiting_on = 'publication'
    elif pending.exists() or (dispatch and dispatch_state in ('waiting', 'blocked')):
        briefing_waiting_on = 'moderation'
    else:
        briefing_waiting_on = None

    # Visible generation queue: what each briefing job is REALLY doing,
    # with the per-run moderation counts it is actually waiting on.
    from brain.models import BriefingJob
    from ingest.content_worker import content_status_for_run

    active_jobs = BriefingJob.objects.filter(
        status__in=(BriefingJob.Status.QUEUED, BriefingJob.Status.RUNNING, BriefingJob.Status.RETRYING),
    ).order_by('requested_at', 'id')
    generation_jobs = []
    for job in active_jobs[:5]:
        entry = {
            'id': str(job.pk),
            'requested_minutes': job.requested_minutes,
            'status': job.status,
            'stage': job.stage,
            'progress_current': job.progress_current,
            'progress_total': job.progress_total,
            'queue_position': _generation_queue_position(job),
            'ingest_run_id': job.ingest_run_id,
            'requested_at': job.requested_at.isoformat(),
            'started_at': job.started_at.isoformat() if job.started_at else None,
            'heartbeat_at': job.heartbeat_at.isoformat() if job.heartbeat_at else None,
            'route': job.route,
            'retry_count': job.retry_count,
            'next_attempt_at': job.next_attempt_at.isoformat() if job.next_attempt_at else None,
            'content_deadline_at': job.content_deadline_at.isoformat() if job.content_deadline_at else None,
            'content': None,
        }
        if job.ingest_run_id:
            try:
                entry['content'] = content_status_for_run(job.ingest_run_id)
            except Exception:
                entry[''] = None
        generation_jobs.append(entry)

    # Split the global pending count into live vs frozen backlog.
    # Frozen = signals whose ingest run's dispatch is disabled or exhausted
    # (the blocked moderation backlog awaiting operator review).
    live_dispatch_runs = set(
        ModerationDispatch.objects.filter(
            execution_enabled=True,
        ).values_list('ingest_run_id', flat=True)
    )
    pending_qs = Signal.objects.filter(moderation=Signal.Moderation.PENDING)
    backlog_count = pending_qs.exclude(ingest_run_id__in=live_dispatch_runs).count()
    live_pending_count = pending_qs.filter(ingest_run_id__in=live_dispatch_runs).count()

    return Response({
        'moderation': {
            'state': dispatch_state,
            'batch_status': live_batch.status if live_batch else None,
            'batch_error_code': live_batch.last_error_code if live_batch else '',
            'attempts': dispatch_attempts,
            'retry_at': dispatch_retry_at,
            'error': dispatch_error,
        },
        'generation': {
            'jobs': generation_jobs,
        },
        'briefing_waiting_on': briefing_waiting_on,
        'pending_count': pending.count(),
        'pending_live_count': live_pending_count,
        'pending_backlog_count': backlog_count,
        'reviewing_count': Signal.objects.filter(moderation=Signal.Moderation.REVIEWING).count(),
        'publication_queued_count': publication.filter(status=SignalPublicationJob.Status.QUEUED).count(),
        'publication_running_count': publication.filter(status=SignalPublicationJob.Status.RUNNING).count(),
        'publication_failed_count': publication.filter(status=SignalPublicationJob.Status.FAILED).count(),
        'research_queued_count': research.filter(status=StoryResearchJob.Status.QUEUED).count(),
        'research_running_count': research.filter(status=StoryResearchJob.Status.RUNNING).count(),
        'research_failed_count': research.filter(status=StoryResearchJob.Status.FAILED).count(),
        'last_dispatch_status': dispatch.status if dispatch else None,
        'last_dispatch_error': dispatch.last_error if dispatch else '',
        'last_dispatch_at': dispatch.updated_at.isoformat() if dispatch else None,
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


@api_view(['POST'])
def hunt_view(request):
    """User-triggered 'go hunting': search the web for interesting new AI
    things and queue them for moderation.

    Body: {'query': 'optional search terms'}. Creates `spotted` pending
    Signals that flow through the normal moderation pipeline with a permissive
    rubric (approve unless clearly irrelevant/duplicate/low-quality) — never
    auto-approved. Returns {'queued': n, 'sources': [...], 'query': q}.
    """
    from ingest.hunting import run_hunt

    query = str((request.data or {}).get('query', '')).strip()
    result = run_hunt(query)
    return Response(result)


@api_view(['GET', 'POST'])
def voice_view(request):
    """Voice summaries: latest selections plus the playable archive.

    GET  — latest daily summary, latest brief per story, and all generated
           summaries that have playable audio (newest first).
    POST — generate a new daily briefing now.
    """
    from brain.models import VoiceSummary
    from brain.voice import briefing_options

    if request.method == 'POST':
        from brain.briefing_config import briefing_jobs_enabled
        if not briefing_jobs_enabled():
            return Response({'detail': 'Not found.'}, status=404)
        data = request.data or {}
        try:
            minutes = int(data.get('requested_minutes', data.get('minutes', 15)))
        except (TypeError, ValueError):
            return Response({'detail': 'minutes must be one of 2, 5, 15 or 30'}, status=400)
        refresh = data.get('refresh', True)
        if isinstance(refresh, str):
            refresh = refresh.strip().lower() not in {'0', 'false', 'no', 'off'}
        from brain.briefing_jobs import create_or_reuse_job, serialize_job
        try:
            job, reused = create_or_reuse_job(minutes, bool(refresh))
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=400)
        payload = serialize_job(job)
        payload.update({'job_id': str(job.pk), 'reused': reused})
        return Response(payload, status=202)

    summaries = list(
        VoiceSummary.objects.select_related('story').order_by('-created_at')
    )
    daily = next((summary for summary in summaries if summary.kind == VoiceSummary.Kind.DAILY and summary.audio), None)
    custom = next((summary for summary in summaries if summary.kind == VoiceSummary.Kind.CUSTOM and summary.audio), None)
    latest_story_briefs = {}
    for summary in summaries:
        if summary.kind == VoiceSummary.Kind.STORY and summary.story_id not in latest_story_briefs:
            latest_story_briefs[summary.story_id] = summary

    archive = [
        _voice_summary_payload(summary)
        for summary in summaries
        if summary.audio
    ]
    return Response({
        'daily': _voice_summary_payload(daily) if daily else None,
        'custom': _voice_summary_payload(custom) if custom else None,
        'stories': {
            str(story_id): _voice_summary_payload(summary)
            for story_id, summary in latest_story_briefs.items()
        },
        'archive': archive,
        'briefing_options': briefing_options(),
    })


@api_view(['GET', 'POST'])
def briefing_jobs_view(request):
    """Create/list durable asynchronous daily-briefing jobs."""
    from brain.briefing_config import briefing_jobs_enabled
    if not briefing_jobs_enabled():
        return Response({'detail': 'Not found.'}, status=404)
    from brain.briefing_jobs import create_or_reuse_job, serialize_job
    from brain.models import BriefingJob

    if request.method == 'GET':
        jobs = BriefingJob.objects.select_related('completed_summary').order_by('-requested_at', '-id')[:50]
        return Response({'jobs': [serialize_job(job) for job in jobs]})

    data = request.data or {}
    kind = data.get('kind', BriefingJob.Kind.DAILY)
    if kind == BriefingJob.Kind.CUSTOM:
        from brain.briefing_jobs import create_or_reuse_custom_job
        story_ids = data.get('story_ids')
        if not isinstance(story_ids, list):
            return Response(
                {'detail': 'story_ids must be a list of story ids'},
                status=400,
            )
        deep_dive = bool(data.get('deep_dive', False))
        try:
            job, reused = create_or_reuse_custom_job(story_ids, deep=deep_dive)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=400)
        payload = serialize_job(job)
        payload['reused'] = reused
        return Response(payload, status=202)
    try:
        minutes = int(data.get('requested_minutes', data.get('minutes', 15)))
    except (TypeError, ValueError):
        return Response({'detail': 'minutes must be one of 2, 5, 15 or 30'}, status=400)
    refresh = data.get('refresh', True)
    if isinstance(refresh, str):
        refresh = refresh.strip().lower() not in {'0', 'false', 'no', 'off'}
    try:
        job, reused = create_or_reuse_job(minutes, bool(refresh))
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=400)
    payload = serialize_job(job)
    payload['reused'] = reused
    return Response(payload, status=202)


def _briefing_job_or_404(job_id):
    from brain.briefing_config import briefing_jobs_enabled
    if not briefing_jobs_enabled():
        return None
    from brain.models import BriefingJob
    try:
        return BriefingJob.objects.select_related('completed_summary').get(pk=job_id)
    except BriefingJob.DoesNotExist:
        return None


@api_view(['GET'])
def briefing_job_detail_view(request, job_id):
    from brain.briefing_jobs import serialize_job
    job = _briefing_job_or_404(job_id)
    if not job:
        return Response({'detail': 'Not found.'}, status=404)
    return Response(serialize_job(job))


@api_view(['POST'])
def briefing_job_retry_view(request, job_id):
    from brain.briefing_jobs import requeue_job, serialize_job
    job = _briefing_job_or_404(job_id)
    if not job:
        return Response({'detail': 'Not found.'}, status=404)
    try:
        job = requeue_job(job.pk, event_type='retried', message='Briefing job retried by user')
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=409)
    return Response(serialize_job(job))


@api_view(['POST'])
def briefing_job_resume_view(request, job_id):
    """Guarded resume for a stalled running job (user queue action).

    Refuses while the job heartbeat is fresh, so pressing the button can never
    disturb a live generation.  Completed audio chunks are preserved and reused
    when the worker reclaims the job.
    """
    from brain.briefing_jobs import resume_stalled_job, serialize_job
    job = _briefing_job_or_404(job_id)
    if not job:
        return Response({'detail': 'Not found.'}, status=404)
    try:
        job = resume_stalled_job(job.pk)
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=409)
    return Response(serialize_job(job))


@api_view(['POST'])
def briefing_job_cancel_view(request, job_id):
    from brain.briefing_jobs import cancel_job, serialize_job
    job = _briefing_job_or_404(job_id)
    if not job:
        return Response({'detail': 'Not found.'}, status=404)
    try:
        job = cancel_job(job.pk)
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=409)
    return Response(serialize_job(job))


@api_view(['POST'])
def briefing_job_resolve_view(request, job_id):
    """Guarded remediation seam: only retryable jobs may self-heal by requeueing."""
    from brain.briefing_jobs import requeue_job, serialize_job
    job = _briefing_job_or_404(job_id)
    if not job:
        return Response({'detail': 'Not found.'}, status=404)
    action = (request.data or {}).get('action', 'self_heal')
    if action != 'self_heal':
        return Response({'detail': 'Only the self_heal action is supported.'}, status=409)
    try:
        job = requeue_job(job.pk, event_type='self_heal_queued', message='Safe self-heal queued a retry')
    except ValueError as exc:
        return Response({'detail': str(exc)}, status=409)
    return Response(serialize_job(job))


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
        'story_id': summary.story_id,
        'story_title': summary.story.title if summary.story_id and summary.story else '',
        'story_ids': summary.story_ids,
        'deep_dive': summary.deep_dive,
        'created_at': summary.created_at.isoformat(),
    }


@api_view(['POST'])
def ingest_run(request):
    """Start an ingestion cycle and return its durable run ID."""
    from brain.models import IngestRun

    run = IngestRun.objects.create()

    def _run():
        try:
            run_ingest(run)
        except Exception as exc:  # noqa: BLE001 — persist background failures
            logger.exception("Ingest run %s failed", run.pk)
            run.status = IngestRun.Status.FAILED
            run.errors = str(exc)[:4000]
            run.finished_at = timezone.now()
            run.save(update_fields=["status", "errors", "finished_at", "updated_at"])

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return Response({
        'status': 'started',
        'run_id': run.pk,
        'message': 'Ingestion cycle started; poll the run for progress',
    }, status=202)


@api_view(['GET'])
def ingest_run_detail(request, pk):
    """Return factual moderation/publication counts for one ingest run."""
    from brain.models import IngestRun, ModerationDispatch, Signal, SignalPublicationJob

    try:
        run = IngestRun.objects.get(pk=pk)
    except IngestRun.DoesNotExist:
        return Response({'detail': 'Not found.'}, status=404)
    signals = Signal.objects.filter(ingest_run=run)
    publication = SignalPublicationJob.objects.filter(signal__ingest_run=run)
    dispatch = ModerationDispatch.objects.filter(ingest_run=run).first()
    return Response({
        'id': run.pk,
        'status': run.status,
        'signals_fetched': run.signals_fetched,
        'signals_new': run.signals_new,
        'stories_created': run.stories_created,
        'stories_updated': run.stories_updated,
        'pending': signals.filter(moderation=Signal.Moderation.PENDING).count(),
        'reviewing': signals.filter(moderation=Signal.Moderation.REVIEWING).count(),
        'approved': signals.filter(moderation=Signal.Moderation.APPROVED).count(),
        'rejected': signals.filter(moderation=Signal.Moderation.REJECTED).count(),
        'publishing': publication.filter(status__in=(
            SignalPublicationJob.Status.QUEUED,
            SignalPublicationJob.Status.RUNNING,
            SignalPublicationJob.Status.RETRYING,
        )).count(),
        'published': publication.filter(status=SignalPublicationJob.Status.COMPLETED).count(),
        'publication_failed': publication.filter(status=SignalPublicationJob.Status.FAILED).count(),
        'dispatch_status': dispatch.status if dispatch else 'none',
        'dispatch_error': dispatch.last_error if dispatch else '',
        'started_at': run.started_at.isoformat() if run.started_at else None,
        'finished_at': run.finished_at.isoformat() if run.finished_at else None,
        'errors': run.errors,
    })


def media_range_view(request, path):
    """Serve MEDIA_ROOT files with HTTP Range support (single-range only).

    Production nginx aliases /media/ straight from disk and therefore honors
    Range (206) so the browser streams large audio. The Django development
    static() handler does NOT support Range and dumps the whole file as one
    200 - browsers then refuse long briefings (~41 MB WAV) with "audio could
    not be loaded". This view reproduces nginx behaviour for the dev stack and
    for any deployment that routes /media/ through Django.

    Supported: bytes=START-END, bytes=START-, bytes=-N. Multi-range (comma)
    is not needed by <audio> and falls back to a full 200.
    """
    import os
    from django.http import FileResponse, HttpResponse
    from django.utils.http import http_date

    safe = os.path.normpath(path)
    if safe.startswith(("..", "/")) or ".." in safe.split("/"):
        return HttpResponse(status=404)
    full = os.path.realpath(os.path.join(settings.MEDIA_ROOT, safe))
    root = os.path.realpath(settings.MEDIA_ROOT)
    if not full.startswith(root) or not os.path.isfile(full):
        return HttpResponse(status=404)

    size = os.path.getsize(full)
    rng = request.META.get("HTTP_RANGE")
    content_type = "audio/wav" if safe.endswith(".wav") else "application/octet-stream"

    def headers(start, end, status, content_len):
        resp = HttpResponse(status=status, content_type=content_type)
        resp["Accept-Ranges"] = "bytes"
        resp["Content-Length"] = str(content_len)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
        resp["Last-Modified"] = http_date(os.path.getmtime(full))
        resp["Content-Disposition"] = f'inline; filename="{os.path.basename(full)}"'
        return resp

    if not rng:
        resp = headers(0, size - 1, 200, size)
        with open(full, "rb") as f:
            resp.content = f.read()
        return resp

    # bytes range, single-form only
    if not rng.startswith("bytes=") or "," in rng:
        resp = headers(0, size - 1, 200, size)
        with open(full, "rb") as f:
            resp.content = f.read()
        return resp
    spec = rng[len("bytes="):].strip()
    if "-" not in spec:
        return HttpResponse(status=400)
    start_s, end_s = spec.split("-", 1)
    try:
        if start_s == "":
            # suffix range: last N bytes
            n = int(end_s)
            if n <= 0:
                return HttpResponse(status=416, content_type=content_type)
            start = max(0, size - n)
            end = size - 1
        else:
            start = int(start_s)
            if end_s == "":
                end = size - 1
            else:
                end = int(end_s)
    except ValueError:
        return HttpResponse(status=400)

    if start >= size or start > end:
        resp = HttpResponse(status=416, content_type=content_type)
        resp["Content-Range"] = f"bytes */{size}"
        resp["Accept-Ranges"] = "bytes"
        return resp

    end = min(end, size - 1)
    length = end - start + 1
    resp = headers(start, end, 206, length)
    with open(full, "rb") as f:
        f.seek(start)
        resp.content = f.read(length)
    return resp

