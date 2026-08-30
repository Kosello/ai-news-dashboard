"""Durable development worker for moderation dispatch and Story enrichment."""

from __future__ import annotations

import os
import socket
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from brain.job_errors import sanitize_error_details
from brain.models import (
    IngestRun,
    ModerationDispatch,
    SignalPublicationJob,
    StoryResearchJob,
    Signal,
)
from ingest.pipeline import _existing_stories_context, _publish_signal

CLAIM_LEASE = timedelta(minutes=20)
MAX_ATTEMPTS = 3
RETRY_DELAYS = (30, 120, 600)


def _retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=RETRY_DELAYS[min(max(attempts - 1, 0), len(RETRY_DELAYS) - 1)])


def _claim_dispatch():
    now = timezone.now()
    stale_cutoff = now - CLAIM_LEASE
    with transaction.atomic():
        ModerationDispatch.objects.filter(
            status=ModerationDispatch.Status.SENDING,
            updated_at__lt=stale_cutoff,
        ).update(status=ModerationDispatch.Status.RETRYING, next_attempt_at=now)
        ModerationDispatch.objects.filter(
            status=ModerationDispatch.Status.ACCEPTED,
            accepted_at__lt=now - timedelta(minutes=1),
            ingest_run__signals__moderation__in=(
                Signal.Moderation.PENDING,
                Signal.Moderation.REVIEWING,
            ),
        ).update(status=ModerationDispatch.Status.RETRYING, next_attempt_at=now)
        candidate = ModerationDispatch.objects.filter(
            status__in=(ModerationDispatch.Status.QUEUED, ModerationDispatch.Status.RETRYING),
        ).filter(
            Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now)
        ).order_by("created_at", "pk").first()
        if not candidate:
            return None
        changed = ModerationDispatch.objects.filter(
            pk=candidate.pk, status=candidate.status
        ).update(
            status=ModerationDispatch.Status.SENDING,
            attempts=F("attempts") + 1,
            delivery_id=f"aks-dev-moderation-{candidate.pk}",
            last_error="",
            updated_at=now,
        )
        if changed != 1:
            return None
        candidate.refresh_from_db()
        return candidate


def _finish_dispatch(dispatch, response=None, error=None):
    now = timezone.now()
    if response is not None:
        dispatch.status = ModerationDispatch.Status.ACCEPTED
        dispatch.accepted_at = now
        dispatch.delivery_id = str(response.get("delivery_id") or dispatch.delivery_id)
        dispatch.last_error = ""
        dispatch.next_attempt_at = None
    else:
        message = sanitize_error_details(str(error or "moderation dispatch failed"))
        retryable = bool(getattr(error, "retryable", True))
        if retryable and dispatch.attempts < MAX_ATTEMPTS:
            dispatch.status = ModerationDispatch.Status.RETRYING
            dispatch.next_attempt_at = now + _retry_delay(dispatch.attempts)
        else:
            dispatch.status = ModerationDispatch.Status.FAILED
            dispatch.next_attempt_at = None
        dispatch.last_error = message
    dispatch.save(update_fields=[
        "status", "accepted_at", "delivery_id", "last_error",
        "next_attempt_at", "updated_at",
    ])


def process_one_dispatch(dispatch) -> str:
    """Task 15: the mixed worker no longer talks to Hermes.

    Dispatch completion is owned by the durable batch pipeline: the moderation
    worker claims batches, and apply_batch_response marks the dispatch MODERATED
    when its run has no undecided Signals left. This coordinator only seeds the
    first immutable batch for an enabled dispatch; retries/expiry stay fenced
    in ingest.moderation_batches.
    """
    from django.conf import settings as dj_settings

    if not getattr(dispatch, "execution_enabled", False):
        # Legacy (execution_enabled=False) dispatch rows are historical only.
        return "moderation_dispatch_skipped"
    from ingest.moderation_batches import create_next_batch

    batch = create_next_batch(dispatch.pk)
    if batch is None:
        # either all decided (apply marks MODERATED) or nothing claimable
        return "moderation_dispatch_idle"
    return "moderation_batch_created"


def _claim_job(model, statuses, worker_id):
    now = timezone.now()
    stale_cutoff = now - CLAIM_LEASE
    with transaction.atomic():
        model.objects.filter(
            status=statuses[1], claimed_at__lt=stale_cutoff
        ).update(
            status=statuses[2], claimed_at=None, claimed_by="", next_attempt_at=now
        )
        candidate = model.objects.filter(status__in=(statuses[0], statuses[2])).filter(
            Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now)
        ).order_by("created_at", "pk").first()
        if not candidate:
            return None
        changed = model.objects.filter(
            pk=candidate.pk, status=candidate.status
        ).update(
            status=statuses[1],
            attempts=F("attempts") + 1,
            claimed_at=now,
            claimed_by=worker_id,
            last_error="",
        )
        if changed != 1:
            return None
        candidate.refresh_from_db()
        return candidate


def _finish_job(job, *, worker_id=None, success=False, story=None, error=None):
    now = timezone.now()
    if worker_id and (
        job.status != job.__class__.Status.RUNNING
        or job.claimed_by != worker_id
    ):
        return False
    if success:
        job.status = job.__class__.Status.COMPLETED
        job.next_attempt_at = None
        job.last_error = ""
        if story is not None:
            job.story = story
    else:
        message = sanitize_error_details(str(error or "content worker failed"))
        if job.attempts < MAX_ATTEMPTS:
            job.status = job.__class__.Status.RETRYING
            job.next_attempt_at = now + _retry_delay(job.attempts)
        else:
            job.status = job.__class__.Status.FAILED
            job.next_attempt_at = None
        job.last_error = message
    job.claimed_at = None
    job.claimed_by = ""
    fields = ["status", "next_attempt_at", "last_error", "claimed_at", "claimed_by", "updated_at"]
    if story is not None:
        fields.append("story")
    job.save(update_fields=fields)
    return True


def process_one_publication(job, worker_id: str) -> str:
    try:
        from brain.client import BrainClient
        signal = job.signal
        run = signal.ingest_run
        if run is None:
            run = IngestRun.objects.create(
                status=IngestRun.Status.DONE,
                finished_at=timezone.now(),
            )
        story = _publish_signal(
            BrainClient(),
            signal,
            _existing_stories_context(),
            run,
        )
        if story is None:
            raise RuntimeError("Story publication returned no Story")
        run.save(update_fields=["stories_created", "stories_updated", "updated_at"])
    except Exception as exc:  # normalized into durable job state
        _finish_job(job, worker_id=worker_id, error=exc)
        return "publication_failed"
    if not _finish_job(job, worker_id=worker_id, success=True, story=story):
        return "publication_stale"
    return "story_published"


def process_one_research(job, worker_id: str) -> str:
    try:
        from ingest.research import research_story
        research_story(job.story)
    except Exception as exc:  # research never removes a usable Story
        _finish_job(job, worker_id=worker_id, error=exc)
        return "research_failed"
    if not _finish_job(job, worker_id=worker_id, success=True):
        return "research_stale"
    return "research_completed"


def run_once(worker_id: str | None = None) -> str | None:
    """Process at most one unit, with moderation and publication priority."""
    worker_id = worker_id or f"content-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    dispatch = _claim_dispatch()
    if dispatch:
        return process_one_dispatch(dispatch)
    publication = _claim_job(
        SignalPublicationJob,
        (
            SignalPublicationJob.Status.QUEUED,
            SignalPublicationJob.Status.RUNNING,
            SignalPublicationJob.Status.RETRYING,
        ),
        worker_id,
    )
    if publication:
        return process_one_publication(publication, worker_id)
    research = _claim_job(
        StoryResearchJob,
        (
            StoryResearchJob.Status.QUEUED,
            StoryResearchJob.Status.RUNNING,
            StoryResearchJob.Status.RETRYING,
        ),
        worker_id,
    )
    if research:
        return process_one_research(research, worker_id)
    return None



def content_status_for_run(run_id) -> dict:
    """Return factual moderation/publication state for one ingest run."""
    from brain.models import Signal

    pending = Signal.objects.filter(
        ingest_run_id=run_id, moderation=Signal.Moderation.PENDING
    ).count()
    reviewing = Signal.objects.filter(
        ingest_run_id=run_id, moderation=Signal.Moderation.REVIEWING
    ).count()
    publication = SignalPublicationJob.objects.filter(
        signal__ingest_run_id=run_id,
        status__in=(
            SignalPublicationJob.Status.QUEUED,
            SignalPublicationJob.Status.RUNNING,
            SignalPublicationJob.Status.RETRYING,
        ),
    ).count()
    publication_failed = SignalPublicationJob.objects.filter(
        signal__ingest_run_id=run_id,
        status=SignalPublicationJob.Status.FAILED,
    ).count()
    dispatch = ModerationDispatch.objects.filter(ingest_run_id=run_id).first()
    dispatch_status = dispatch.status if dispatch else "none"
    # Local coordination state (Task 17): a typed, run-scoped view of the
    # durable moderation path. 'blocked' = moderation exhausted its bounded
    # attempts and needs operator action, not an automatic retry.
    if dispatch is None:
        dispatch_state = "none"
    elif dispatch.status in (
        ModerationDispatch.Status.FAILED,
        ModerationDispatch.Status.MODERATED,
    ):
        dispatch_state = "blocked" if dispatch.attempts >= 5 else dispatch.status
    else:
        dispatch_state = "waiting"
    raw_error = (dispatch.last_error if dispatch else "") or ""
    return {
        "run_id": int(run_id),
        "pending": pending,
        "reviewing": reviewing,
        "publication_pending": publication,
        "publication_failed": publication_failed,
        "dispatch_status": dispatch_status,
        "dispatch_attempts": dispatch.attempts if dispatch else 0,
        "batch_retry_at": (
            dispatch.next_attempt_at.isoformat() if dispatch and dispatch.next_attempt_at else None
        ),
        "dispatch_state": dispatch_state,
        "dispatch_error": raw_error[:300],
        "ready": pending == 0 and reviewing == 0 and publication == 0,
    }
