"""Durable, development-only database queue primitives for daily briefings.

SQLite does not provide useful row-level ``SELECT … FOR UPDATE`` semantics for
multiple worker processes.  A single conditional lease row therefore serializes
claims, while each running job carries an owner and heartbeat so stale recovery
cannot reclaim live work.
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import time
import uuid
from functools import wraps
from datetime import timedelta
from typing import Any, Iterable

from django.db import IntegrityError, OperationalError, transaction
from django.conf import settings as django_settings
from django.db.models import F, Q
from django.utils import timezone

from brain.models import BriefingJob, BriefingJobEvent, BriefingWorkerLease
from brain.models import Setting

ACTIVE_STATUSES = (
    BriefingJob.Status.QUEUED,
    BriefingJob.Status.RUNNING,
    BriefingJob.Status.RETRYING,
)
LEASE_NAME = "daily-briefing"
LEASE_DURATION = timedelta(minutes=20)
DEFAULT_STALE_AFTER = timedelta(minutes=25)
# A manual resume may only act once no worker has reported progress for this
# long; a live generation (fresh heartbeat) must never be disturbed.
STALE_HEARTBEAT_AFTER = timedelta(minutes=12)
DEFAULT_WORKER_ID = f"inline-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:10]}"
CONTENT_WAIT_TIMEOUT = timedelta(minutes=30)
WAIT_RETRY_DELAY = timedelta(seconds=15)
BRIEFING_RETRY_DELAYS = (30, 120, 600)
BRIEFING_MAX_ATTEMPTS = 5
WAIT_MAX_RETRY_DELAY = timedelta(minutes=2)
SQLITE_LOCK_RETRY_DELAYS = (0.1, 0.25, 0.5, 1.0, 2.0)
logger = logging.getLogger(__name__)


def _is_sqlite_lock_error(exc: Exception) -> bool:
    """Recognize transient SQLite contention without retrying other I/O errors."""
    message = str(exc).lower()
    return "locked" in message or "busy" in message or "unable to open database file" in message


def _with_sqlite_lock_retry(operation, *, label: str):
    """Retry one short database operation after a rolled-back lock failure."""
    for attempt in range(len(SQLITE_LOCK_RETRY_DELAYS) + 1):
        try:
            return operation()
        except OperationalError as exc:
            if not _is_sqlite_lock_error(exc) or attempt >= len(SQLITE_LOCK_RETRY_DELAYS):
                raise
            delay = SQLITE_LOCK_RETRY_DELAYS[attempt]
            logger.warning(
                "SQLite lock during %s; retrying %s/%s after %.2fs",
                label,
                attempt + 1,
                len(SQLITE_LOCK_RETRY_DELAYS),
                delay,
            )
            time.sleep(delay)
    raise AssertionError("unreachable")


def _retry_sqlite_locks(function):
    """Decorate a short transaction so lock errors do not escape on first hit."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        return _with_sqlite_lock_retry(
            lambda: function(*args, **kwargs),
            label=function.__name__,
        )
    return wrapped


class BriefingJobCancelled(RuntimeError):
    """The user cancelled a job while a worker was between durable stages."""


class BriefingWorkerLeaseLost(RuntimeError):
    """The worker may no longer safely mutate a job it previously claimed."""


def briefing_idempotency_key(minutes: int, refresh: bool, kind: str = BriefingJob.Kind.DAILY) -> str:
    """Stable key for an equivalent active request, without storing user input."""
    value = f"{kind}:minutes={int(minutes)}:refresh={int(bool(refresh))}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _append_job_event_locked(
    job: BriefingJob,
    event_type: str,
    message: str = "",
    details: dict[str, Any] | None = None,
) -> BriefingJobEvent:
    """Append one event while the caller holds the job transaction.

    The monotonic cursor is allocated with a database update rather than
    ``MAX(sequence) + 1`` so a non-worker action cannot collide with a worker
    event sequence.
    """
    BriefingJob.objects.filter(pk=job.pk).update(event_sequence=F("event_sequence") + 1)
    job.refresh_from_db(fields=["event_sequence"])
    return BriefingJobEvent.objects.create(
        job=job,
        sequence=job.event_sequence,
        event_type=event_type,
        status=job.status,
        stage=job.stage,
        message=message,
        details=details or {},
    )


@_retry_sqlite_locks
def append_job_event(
    job: BriefingJob,
    event_type: str,
    message: str = "",
    details: dict[str, Any] | None = None,
) -> BriefingJobEvent:
    """Append an immutable ordered fact outside a broader state transition."""
    with transaction.atomic():
        locked = BriefingJob.objects.select_for_update().get(pk=job.pk)
        return _append_job_event_locked(locked, event_type, message, details)


def _ensure_lease_row() -> None:
    try:
        BriefingWorkerLease.objects.get_or_create(name=LEASE_NAME)
    except IntegrityError:
        # A concurrent initializer created the fixed singleton; read it below.
        BriefingWorkerLease.objects.get(name=LEASE_NAME)


@_retry_sqlite_locks
def acquire_worker_lease(
    worker_id: str,
    lease_duration: timedelta = LEASE_DURATION,
) -> bool:
    """Atomically acquire/renew the one active briefing-worker lease."""
    _ensure_lease_row()
    now = timezone.now()
    expires = now + lease_duration
    changed = BriefingWorkerLease.objects.filter(name=LEASE_NAME).filter(
        Q(lease_expires_at__isnull=True)
        | Q(lease_expires_at__lte=now)
        | Q(owner_id=worker_id)
    ).update(owner_id=worker_id, lease_expires_at=expires, heartbeat_at=now)
    return changed == 1


@_retry_sqlite_locks
def renew_worker_lease(
    worker_id: str,
    lease_duration: timedelta = LEASE_DURATION,
) -> bool:
    """Renew only a still-valid lease owned by this worker."""
    now = timezone.now()
    changed = BriefingWorkerLease.objects.filter(
        name=LEASE_NAME,
        owner_id=worker_id,
        lease_expires_at__gt=now,
    ).update(lease_expires_at=now + lease_duration, heartbeat_at=now)
    return changed == 1


@_retry_sqlite_locks
def release_worker_lease(worker_id: str) -> None:
    """Release a lease only when the caller still owns it."""
    now = timezone.now()
    BriefingWorkerLease.objects.filter(name=LEASE_NAME, owner_id=worker_id).update(
        owner_id="", lease_expires_at=now, heartbeat_at=now
    )


def active_worker_lease_exists() -> bool:
    now = timezone.now()
    return BriefingWorkerLease.objects.filter(
        name=LEASE_NAME,
        owner_id__gt="",
        lease_expires_at__gt=now,
    ).exists()


@_retry_sqlite_locks
def require_active_job(job_id, worker_id: str) -> BriefingJob:
    """Renew ownership and return a job only while it remains worker-owned."""
    if not renew_worker_lease(worker_id):
        raise BriefingWorkerLeaseLost("Briefing worker lease was lost")
    now = timezone.now()
    changed = BriefingJob.objects.filter(
        pk=job_id,
        status=BriefingJob.Status.RUNNING,
        worker_id=worker_id,
    ).update(heartbeat_at=now)
    if changed:
        return BriefingJob.objects.get(pk=job_id)
    job = BriefingJob.objects.get(pk=job_id)
    if job.status == BriefingJob.Status.CANCELLED:
        raise BriefingJobCancelled("Briefing job was cancelled")
    raise BriefingWorkerLeaseLost("Briefing job is no longer owned by this worker")


@_retry_sqlite_locks
def transition_job(
    job_id,
    *,
    status: str | None = None,
    stage: str | None = None,
    progress_current: int | None = None,
    progress_total: int | None = None,
    event_type: str,
    message: str = "",
    details: dict[str, Any] | None = None,
    retry_increment: bool = False,
    expected_statuses: Iterable[str] | None = None,
    worker_id: str | None = None,
    **changes,
) -> BriefingJob | None:
    """Atomically change a job and append its audit event.

    ``None`` means the expected state/owner no longer matched.  Workers treat
    that as cancellation or a lost lease rather than overwriting a terminal
    user action.
    """
    expected = set(expected_statuses or ())
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if expected and job.status not in expected:
            return None
        if worker_id and job.worker_id != worker_id:
            return None
        if job.status == BriefingJob.Status.CANCELLED and status != BriefingJob.Status.CANCELLED:
            return None
        if job.status in (BriefingJob.Status.COMPLETED, BriefingJob.Status.FAILED) and status != job.status:
            return None

        update_fields: list[str] = []
        for field, value in (
            ("status", status),
            ("stage", stage),
            ("progress_current", progress_current),
            ("progress_total", progress_total),
        ):
            if value is not None and getattr(job, field) != value:
                setattr(job, field, value)
                update_fields.append(field)
        for field, value in changes.items():
            if getattr(job, field) != value:
                setattr(job, field, value)
                update_fields.append(field)
        if retry_increment:
            job.retry_count += 1
            update_fields.append("retry_count")
        if worker_id:
            job.heartbeat_at = timezone.now()
            update_fields.append("heartbeat_at")
        if update_fields:
            job.save(update_fields=sorted(set(update_fields)))
        _append_job_event_locked(job, event_type, message, details)
        return job


@_retry_sqlite_locks
def create_or_reuse_job(minutes: int, refresh: bool = True, kind: str = BriefingJob.Kind.DAILY) -> tuple[BriefingJob, bool]:
    """Create a queued job, or return the equivalent active one idempotently."""
    minutes = int(minutes)
    valid_minutes = {choice.value for choice in BriefingJob.RequestedMinutes}
    if minutes not in valid_minutes:
        raise ValueError("minutes must be one of 2, 5, 15 or 30")
    key = briefing_idempotency_key(minutes, refresh, kind=kind)
    if kind == BriefingJob.Kind.DAILY:
        prefer_host = Setting.get("manual_briefing_tts_host", "").strip().lower()
        if not prefer_host:
            prefer_host = str(getattr(django_settings, "BRIEFING_TTS_DEFAULT_MANUAL_HOST", "pc")).strip().lower() or "pc"
    else:
        prefer_host = str(getattr(django_settings, "BRIEFING_TTS_PREFER_HOST", "auto")).strip().lower() or "auto"

    with transaction.atomic():
        existing = (
            BriefingJob.objects.select_for_update()
            .filter(idempotency_key=key, status__in=ACTIVE_STATUSES)
            .order_by("requested_at", "id")
            .first()
        )
        if existing:
            return existing, True
        try:
            with transaction.atomic():
                job = BriefingJob.objects.create(
                    requested_minutes=minutes,
                    refresh=bool(refresh),
                    idempotency_key=key,
                    kind=kind,
                    tts_prefer_host=prefer_host,
                    status=BriefingJob.Status.QUEUED,
                    stage=BriefingJob.Stage.QUEUED,
                    content_deadline_at=timezone.now() + CONTENT_WAIT_TIMEOUT,
                )
        except IntegrityError:
            existing = (
                BriefingJob.objects.filter(idempotency_key=key, status__in=ACTIVE_STATUSES)
                .order_by("requested_at", "id")
                .first()
            )
            if existing:
                return existing, True
            raise
        _append_job_event_locked(job, "queued", "Daily briefing request queued")
        return job, False


@_retry_sqlite_locks
def create_or_reuse_custom_job(story_ids, refresh: bool = False, deep: bool = False) -> tuple[BriefingJob, bool]:
    """Create a queued custom job for the exact given stories, idempotently.

    ``story_ids`` must be a non-empty list of at most 16 story ids. The job
    never refreshes the feed and never auto-selects stories: composition uses
    exactly the persisted ``selected_story_ids``.

    When ``deep`` is True, the job is a deep-dive variant (longer, slower
    script) and is keyed separately from the brief form so the two coexist.
    """
    # Coerce incoming ids to ints once and dedupe while preserving order, so
    # string ids from the frontend (e.g. ["1","2","3"]) are stored as ints and
    # match the int-keyed pipeline composition lookup. Non-integer values raise
    # ValueError naturally from int().
    story_ids = list(dict.fromkeys(int(sid) for sid in (story_ids or [])))
    if not story_ids:
        raise ValueError("story_ids must be a non-empty list")
    if len(story_ids) > 16:
        raise ValueError("story_ids must contain at most 16 stories")
    sorted_ids = sorted(story_ids)
    key = hashlib.sha256(
        f"{BriefingJob.Kind.CUSTOM}:deep={int(bool(deep))}:stories={sorted_ids}".encode("utf-8")
    ).hexdigest()
    prefer_host = str(getattr(django_settings, "BRIEFING_TTS_PREFER_HOST", "auto")).strip().lower() or "auto"

    with transaction.atomic():
        existing = (
            BriefingJob.objects.select_for_update()
            .filter(idempotency_key=key, status__in=ACTIVE_STATUSES)
            .order_by("requested_at", "id")
            .first()
        )
        if existing:
            return existing, True
        try:
            with transaction.atomic():
                job = BriefingJob.objects.create(
                    kind=BriefingJob.Kind.CUSTOM,
                    requested_minutes=15,
                    refresh=bool(refresh),
                    deep_dive=bool(deep),
                    idempotency_key=key,
                    selected_story_ids=story_ids,
                    tts_prefer_host=prefer_host,
                    status=BriefingJob.Status.QUEUED,
                    stage=BriefingJob.Stage.QUEUED,
                )
        except IntegrityError:
            existing = (
                BriefingJob.objects.filter(idempotency_key=key, status__in=ACTIVE_STATUSES)
                .order_by("requested_at", "id")
                .first()
            )
            if existing:
                return existing, True
            raise
        _append_job_event_locked(job, "queued", "Custom briefing request queued")
        return job, False


@_retry_sqlite_locks
def recover_stale_jobs(stale_after: timedelta = DEFAULT_STALE_AFTER) -> int:
    """Return genuinely abandoned running work to the retry queue.

    A live worker lease suppresses recovery entirely; a fresh job heartbeat also
    prevents recovery after a daemon restart race.
    """
    if active_worker_lease_exists():
        return 0
    cutoff = timezone.now() - stale_after
    stale_ids = list(
        BriefingJob.objects.filter(status=BriefingJob.Status.RUNNING).filter(
            Q(heartbeat_at__lt=cutoff)
            | Q(heartbeat_at__isnull=True, started_at__lt=cutoff)
        ).order_by("requested_at", "id").values_list("pk", flat=True)
    )
    recovered = 0
    for job_id in stale_ids:
        with transaction.atomic():
            if active_worker_lease_exists():
                break
            job = BriefingJob.objects.select_for_update().get(pk=job_id)
            heartbeat = job.heartbeat_at or job.started_at
            if (
                job.status != BriefingJob.Status.RUNNING
                or heartbeat is None
                or heartbeat >= cutoff
            ):
                continue
            job.status = BriefingJob.Status.RETRYING
            job.stage = BriefingJob.Stage.QUEUED
            job.started_at = None
            job.heartbeat_at = None
            job.worker_id = ""
            job.retryable = True
            job.retry_count += 1
            job.save(update_fields=[
                "status", "stage", "started_at", "heartbeat_at", "worker_id",
                "retryable", "retry_count",
            ])
            _append_job_event_locked(job, "stale_recovered", "Abandoned job recovered for retry")
            recovered += 1
    return recovered


@_retry_sqlite_locks
@_retry_sqlite_locks
def resume_stalled_job(job_id) -> BriefingJob:
    """Return a stalled running job to the retry queue for an immediate reclaim.

    Guarded user action: refuses while the job heartbeat is fresh, so a live
    generation can never be disturbed.  Completed audio chunks are preserved
    and reused by the worker that reclaims the job.
    """
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if job.status in BriefingJob.TERMINAL_STATUSES:
            raise ValueError("Finished briefing jobs cannot be resumed")
        if job.status == BriefingJob.Status.FAILED:
            raise ValueError("Failed briefing jobs use the retry action instead")
        if job.status == BriefingJob.Status.RUNNING:
            heartbeat = job.heartbeat_at or job.started_at
            if heartbeat and heartbeat > timezone.now() - STALE_HEARTBEAT_AFTER:
                raise ValueError("Generation in progress; the job is not stalled")
            job.status = BriefingJob.Status.RETRYING
            job.stage = BriefingJob.Stage.QUEUED
            job.started_at = None
            job.heartbeat_at = None
            job.worker_id = ""
            job.completed_at = None
            job.next_attempt_at = None
            job.retryable = True
            job.save(update_fields=[
                "status", "stage", "started_at", "heartbeat_at", "worker_id",
                "completed_at", "next_attempt_at", "retryable",
            ])
            _append_job_event_locked(
                job, "resume_requested", "Stalled job resumed by user",
            )
            return job
        # QUEUED/RETRYING: at most skip the retry backoff so work starts now.
        if job.next_attempt_at:
            job.next_attempt_at = None
            job.save(update_fields=["next_attempt_at"])
            _append_job_event_locked(
                job, "resume_requested", "Retry backoff skipped by user",
            )
        return job


def claim_next_job(worker_id: str | None = None) -> BriefingJob | None:
    """Claim the FIFO job only while this worker owns the global lease."""
    worker_id = worker_id or DEFAULT_WORKER_ID
    if not acquire_worker_lease(worker_id):
        return None
    with transaction.atomic():
        # A running job means a prior worker still owns the lease or recovery
        # has not yet established that it is genuinely stale.
        if BriefingJob.objects.filter(status=BriefingJob.Status.RUNNING).exists():
            return None
        candidate = (
            BriefingJob.objects.select_for_update()
            .filter(status__in=(BriefingJob.Status.QUEUED, BriefingJob.Status.RETRYING))
            .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=timezone.now()))
            .order_by("requested_at", "id")
            .first()
        )
        if candidate is None:
            return None
        now = timezone.now()
        candidate.status = BriefingJob.Status.RUNNING
        candidate.started_at = now
        candidate.heartbeat_at = now
        candidate.worker_id = worker_id
        candidate.completed_at = None
        # A claimed job is being worked on again: stale error labels from a
        # previous attempt (e.g. an old 'database is locked') must not keep
        # showing in the UI while generation progresses.
        candidate.error_code = ""
        candidate.error_message = ""
        candidate.error_details = {}
        candidate.save(update_fields=[
            "status", "started_at", "heartbeat_at", "worker_id", "completed_at",
            "error_code", "error_message", "error_details",
        ])
        _append_job_event_locked(candidate, "claimed", "Job claimed by briefing worker")
        return candidate


def queue_position(job: BriefingJob) -> int:
    """One-based position among queued/retrying work; running work has no wait."""
    if job.status not in (BriefingJob.Status.QUEUED, BriefingJob.Status.RETRYING):
        return 0
    before = BriefingJob.objects.filter(
        status__in=(BriefingJob.Status.QUEUED, BriefingJob.Status.RETRYING)
    ).filter(
        Q(requested_at__lt=job.requested_at)
        | Q(requested_at=job.requested_at, id__lt=job.id)
    ).count()
    return before + 1


def available_actions(job: BriefingJob) -> list[str]:
    actions: list[str] = []
    if job.status in ACTIVE_STATUSES:
        actions.append("cancel")
    if job.status == BriefingJob.Status.FAILED and job.retryable:
        actions.extend(["retry", "self_heal"])
    return actions


def summary_payload(summary) -> dict[str, Any] | None:
    if not summary or not summary.audio:
        return None
    return {
        "id": summary.pk,
        "kind": summary.kind,
        "title": summary.title,
        "audio_url": summary.audio.url,
        "duration_seconds": summary.duration_seconds,
        "model": summary.model,
        "story_ids": summary.story_ids,
        "created_at": summary.created_at.isoformat(),
    }


def briefing_length_label(minutes: int) -> str:
    """Human length name for a briefing size (2/5/15/30 minutes)."""
    from brain.voice import BRIEFING_PROFILES
    profile = BRIEFING_PROFILES.get(int(minutes))
    return profile["label"] if profile else "Daily"


def serialize_job(job: BriefingJob) -> dict[str, Any]:
    """Stable API contract consumed by the briefing queue UI."""
    return {
        "id": str(job.pk),
        "kind": job.kind,
        "requested_minutes": job.requested_minutes,
        "length_label": briefing_length_label(job.requested_minutes),
        "refresh": job.refresh,
        "deep_dive": job.deep_dive,
        "status": job.status,
        "stage": job.stage,
        "progress_current": job.progress_current,
        "progress_total": job.progress_total,
        "queue_position": queue_position(job),
        "ingest_run_id": job.ingest_run_id,
        "next_attempt_at": job.next_attempt_at.isoformat() if job.next_attempt_at else None,
        "content_deadline_at": job.content_deadline_at.isoformat() if job.content_deadline_at else None,
        "route": job.route,
        "voice_profile": job.voice_profile,
        "pc_was_online": job.pc_was_online,
        "pc_woken_by_job": job.pc_woken_by_job,
        "requested_at": job.requested_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "heartbeat_at": job.heartbeat_at.isoformat() if job.heartbeat_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "selected_story_ids": job.selected_story_ids,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "error_details": job.error_details,
        "retryable": job.retryable,
        "retry_count": job.retry_count,
        "llm_diagnosis": job.llm_diagnosis or None,
        "diagnosis": job.llm_diagnosis or None,
        "available_actions": available_actions(job),
        "completed_summary": summary_payload(job.completed_summary),
    }


@_retry_sqlite_locks
def requeue_job(job_id, *, event_type: str, message: str) -> BriefingJob:
    """Reset a retryable failed job to the durable retry queue."""
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if job.status != BriefingJob.Status.FAILED or not job.retryable:
            raise ValueError("Only retryable failed briefing jobs can be requeued")
        restart_content = job.error_code in {
            "MODERATION_DISPATCH_FAILED",
            "MODERATION_TIMEOUT",
            "STORY_PUBLICATION_FAILED",
            "NO_FRESH_STORIES",
        }
        job.status = BriefingJob.Status.RETRYING
        job.stage = BriefingJob.Stage.QUEUED
        job.started_at = None
        job.heartbeat_at = None
        job.worker_id = ""
        job.completed_at = None
        job.next_attempt_at = None
        if restart_content:
            job.ingest_run = None
            job.content_deadline_at = timezone.now() + CONTENT_WAIT_TIMEOUT
        job.error_code = ""
        job.error_message = ""
        job.error_details = {}
        job.retry_count += 1
        job.save(update_fields=[
            "status", "stage", "started_at", "heartbeat_at", "worker_id", "completed_at",
            "next_attempt_at", "ingest_run", "content_deadline_at",
            "error_code", "error_message", "error_details", "retry_count",
        ])
        _append_job_event_locked(job, event_type, message)
        return job


@_retry_sqlite_locks
def park_retryable_failure(job_id) -> BriefingJob | None:
    """Park a retryable failure back into the durable retry queue with backoff.

    Called by the pipeline after the FAILED transition has been persisted so the
    factual failure trail (error fields + audit event) survives on the job row;
    automatic retry never needs a manual requeue again.  Jobs that exhausted
    ``BRIEFING_MAX_ATTEMPTS`` stay FAILED and keep their diagnosis.
    """
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if job.status != BriefingJob.Status.FAILED:
            return None
        if not job.retryable:
            return None
        if job.retry_count >= BRIEFING_MAX_ATTEMPTS:
            return None
        delay = BRIEFING_RETRY_DELAYS[min(job.retry_count, len(BRIEFING_RETRY_DELAYS) - 1)]
        job.status = BriefingJob.Status.RETRYING
        job.stage = BriefingJob.Stage.QUEUED
        job.started_at = None
        job.heartbeat_at = None
        job.worker_id = ""
        job.completed_at = None
        job.next_attempt_at = timezone.now() + timedelta(seconds=delay)
        job.retry_count += 1
        job.save(update_fields=[
            "status", "stage", "started_at", "heartbeat_at", "worker_id",
            "completed_at", "next_attempt_at", "retry_count",
        ])
        _append_job_event_locked(
            job, "retry_scheduled",
            f"Retryable failure parked for automatic retry in {delay}s "
            f"(attempt {job.retry_count}/{BRIEFING_MAX_ATTEMPTS})",
        )
        return job


@_retry_sqlite_locks
def cancel_job(job_id) -> BriefingJob:
    """Make cancellation terminal; workers may only observe it, never overwrite it."""
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if job.status not in ACTIVE_STATUSES:
            raise ValueError("Only active briefing jobs can be cancelled")
        job.status = BriefingJob.Status.CANCELLED
        job.stage = BriefingJob.Stage.CANCELLED
        job.worker_id = ""
        job.heartbeat_at = None
        job.completed_at = timezone.now()
        job.next_attempt_at = None
        job.save(update_fields=["status", "stage", "worker_id", "heartbeat_at", "completed_at", "next_attempt_at"])
        _append_job_event_locked(job, "cancelled", "Briefing job cancelled by user")
        return job



@_retry_sqlite_locks
def defer_for_content(
    job_id,
    worker_id: str,
    *,
    stage: str,
    message: str,
    details: dict[str, Any] | None = None,
    delay: timedelta = WAIT_RETRY_DELAY,
) -> BriefingJob:
    """Return a running briefing job to the queue while content settles."""
    now = timezone.now()
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if job.status == BriefingJob.Status.CANCELLED:
            raise BriefingJobCancelled("Briefing job was cancelled")
        if job.status != BriefingJob.Status.RUNNING or job.worker_id != worker_id:
            raise BriefingWorkerLeaseLost("Briefing job is no longer owned by this worker")
        job.status = BriefingJob.Status.RETRYING
        job.stage = stage
        job.next_attempt_at = now + delay
        job.worker_id = ""
        job.heartbeat_at = None
        job.save(update_fields=["status", "stage", "next_attempt_at", "worker_id", "heartbeat_at"])
        _append_job_event_locked(job, "content_waiting", message, details or {})
        return job
