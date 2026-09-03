"""Resumable, worker-owned daily-briefing pipeline.

Every boundary—feed refresh, composition, chunk planning, individual audio output,
validation, and final publication—is durable.  A public ``VoiceSummary`` is
created only after the complete WAV has been validated and atomically written.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
import wave
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from brain.briefing_jobs import (
    BriefingJobCancelled,
    BriefingWorkerLeaseLost,
    append_job_event,
    defer_for_content,
    park_retryable_failure,
    require_active_job,
    transition_job,
    _retry_sqlite_locks,
    _with_sqlite_lock_retry,
)
from brain.job_errors import classify_job_error, diagnose_job_error, sanitize_error_details
from brain.models import BriefingChunk, BriefingJob, Story, VoiceSummary
from brain.tts import (
    DAILY_MODEL,
    DEEP_TTS_SPEED,
    MAX_WAV_BYTES,
    MAX_WAV_DURATION_SECONDS,
    TTSUnavailableError,
    open_briefing_tts_session,
)
BRIEFING_TTS_PREFER_HOST = os.environ.get("AKS_BRIEFING_TTS_PREFER_HOST", "auto").strip().lower() or "auto"


def resolve_tts_prefer_host(job) -> str:
    """Per-job routing wins (manual switch / nightly pin); otherwise env default."""
    stored = (getattr(job, "tts_prefer_host", "") or "").strip().lower()
    if stored:
        return stored
    return getattr(settings, "BRIEFING_TTS_PREFER_HOST", "auto")
from brain.voice import compose_custom_script, compose_daily_script
from ingest.content_worker import content_status_for_run
from ingest.pipeline import run_ingest

logger = logging.getLogger(__name__)


WAITING_FOR_MODERATION_MESSAGE = "Waiting for local moderation"


class BriefingContentDeferred(RuntimeError):
    """The job was returned to the queue while content settles."""


class BriefingContentFailed(RuntimeError):
    """The run-scoped moderation/publication path failed permanently."""


def _has_published_fallback() -> bool:
    """True when enough already-published stories exist to compose a fallback
    briefing, even if this job's own fresh run is not ready yet.

    Falls back to recently-published stories (the same 48h window and interest
    ranking compose_daily_script uses via _candidate_stories) so a briefing
    never times out empty when prior info is available (user req 2026-09-03).
    """
    try:
        from brain.voice import _candidate_stories
        return len(_candidate_stories()) > 0
    except Exception:
        # If we cannot determine fallback availability, err on the side of
        # deferring rather than composing blind.
        return False


def _ensure_content_ready(job_id, worker_id: str):
    """Defer composition until this job's refresh has settled."""
    job = require_active_job(job_id, worker_id)
    if not job.ingest_run_id:
        return job
    status = content_status_for_run(job.ingest_run_id)
    if status["dispatch_status"] == "failed":
        raise BriefingContentFailed(
            f"Moderation dispatch failed for ingest run {job.ingest_run_id}: {status['dispatch_error']}"
        )
    if status["publication_failed"]:
        raise BriefingContentFailed(
            f"Story publication failed for ingest run {job.ingest_run_id}: "
            f"{status['publication_failed']} job(s) failed"
        )
    if status["ready"]:
        return job
    deadline = job.content_deadline_at
    if deadline and timezone.now() >= deadline:
        if _has_published_fallback():
            # Fresh content for this run isn't ready in time, but there IS
            # already-published information to brief on. Fall through to
            # composition, which reuses published stories (going deeper into
            # those topics) ranked by the user's interest profile. Never time
            # out empty when prior info is available (user req 2026-09-03).
            return job
        raise BriefingContentFailed(
            f"Moderation timed out for ingest run {job.ingest_run_id}: "
            f"{status['pending']} pending, {status['reviewing']} reviewing, "
            f"{status['publication_pending']} publication job(s) pending"
        )
    stage = (
        BriefingJob.Stage.WAITING_FOR_MODERATION
        if status["pending"] or status["reviewing"] or status["dispatch_status"] in {"queued", "sending", "retrying"}
        else BriefingJob.Stage.WAITING_FOR_PUBLICATION
    )
    defer_for_content(
        job_id,
        worker_id,
        stage=stage,
        message=(
            WAITING_FOR_MODERATION_MESSAGE
            if stage == BriefingJob.Stage.WAITING_FOR_MODERATION
            else "Waiting for approved Stories to be published"
        ),
        details=status,
    )
    raise BriefingContentDeferred("Content is still settling")
CHUNK_MAX_CHARS = 600
CHUNK_TIMEOUT_SECONDS = 600


def split_briefing_script(text: str, max_chars: int = CHUNK_MAX_CHARS) -> list[str]:
    """Sentence-aligned, nonempty chunks suitable for persistent TTS work."""
    normalized = re.sub(r"\s+", " ", (text or "")).strip()
    if not normalized:
        return []
    chunks: list[str] = []
    current: list[str] = []
    current_size = 0
    for sentence in re.split(r"(?<=[.!?])\s+", normalized):
        if not sentence:
            continue
        for word in sentence.split():
            extra = len(word) + (1 if current else 0)
            if current and current_size + extra > max_chars:
                chunks.append(" ".join(current))
                current = []
                current_size = 0
            current.append(word)
            current_size += len(word) + (1 if current_size else 0)
    if current:
        chunks.append(" ".join(current))
    return chunks


def _validate_wav(path: Path) -> dict[str, float | int]:
    path = Path(path)
    size = path.stat().st_size
    if size <= 44 or size > MAX_WAV_BYTES:
        raise TTSUnavailableError(f"WAV size outside allowed bounds at {path}")
    with wave.open(str(path), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_width = wav_file.getsampwidth()
        rate = wav_file.getframerate()
        frames = wav_file.getnframes()
        compression = wav_file.getcomptype()
    if channels < 1 or sample_width < 1 or rate < 1 or frames < 1 or compression != "NONE":
        raise TTSUnavailableError(f"Invalid WAV metadata at {path}")
    duration = frames / rate
    expected_audio_bytes = channels * sample_width * frames
    if expected_audio_bytes > size or duration > MAX_WAV_DURATION_SECONDS:
        raise TTSUnavailableError(f"WAV metadata exceeds allowed bounds at {path}")
    return {"duration_seconds": round(duration, 2), "bytes": size}


def _copy_wav_frames(source: wave.Wave_read, target: wave.Wave_write) -> None:
    remaining = source.getnframes()
    while remaining:
        data = source.readframes(min(65536, remaining))
        if not data:
            raise TTSUnavailableError("Truncated WAV chunk data")
        frame_bytes = source.getnchannels() * source.getsampwidth()
        if len(data) % frame_bytes:
            raise TTSUnavailableError("Malformed WAV chunk data")
        copied = len(data) // frame_bytes
        target.writeframesraw(data)
        remaining -= copied


def _concat_wavs(paths: list[Path], destination: Path) -> dict[str, float | int]:
    if not paths:
        raise TTSUnavailableError("No completed audio chunks available to publish")
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.part")
    params = None
    try:
        with wave.open(str(partial), "wb") as target:
            for path in paths:
                _validate_wav(path)
                with wave.open(str(path), "rb") as source:
                    current = (
                        source.getnchannels(),
                        source.getsampwidth(),
                        source.getframerate(),
                        source.getcomptype(),
                    )
                    if params is None:
                        params = current
                        target.setnchannels(current[0])
                        target.setsampwidth(current[1])
                        target.setframerate(current[2])
                    elif current != params:
                        raise TTSUnavailableError(f"Incompatible WAV chunk metadata at {path}")
                    _copy_wav_frames(source, target)
        _validate_wav(partial)
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
    return _validate_wav(destination)


def _ensure_owned(job_id, worker_id: str) -> BriefingJob:
    return require_active_job(job_id, worker_id)


def _stage(job_id, worker_id: str, stage: str, event_type: str, message: str, **changes) -> BriefingJob:
    changed = transition_job(
        job_id,
        stage=stage,
        event_type=event_type,
        message=message,
        expected_statuses=[BriefingJob.Status.RUNNING],
        worker_id=worker_id,
        **changes,
    )
    if changed is None:
        return _ensure_owned(job_id, worker_id)
    return changed


@_retry_sqlite_locks
def _plan_chunks(job_id, worker_id: str) -> list[BriefingChunk]:
    """Create persistent chunks once; a retry reuses valid completed output."""
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        if job.status == BriefingJob.Status.CANCELLED:
            raise BriefingJobCancelled("Briefing job was cancelled")
        if job.status != BriefingJob.Status.RUNNING or job.worker_id != worker_id:
            raise BriefingWorkerLeaseLost("Briefing job is no longer owned by this worker")
        # A previous worker may have died while an external TTS call was in
        # flight.  Its partial output is never trusted; retry it deterministically.
        stale_running = job.chunks.filter(status=BriefingChunk.Status.RUNNING)
        if stale_running.exists():
            stale_running.update(status=BriefingChunk.Status.PENDING, output="", duration_seconds=0.0)
        existing = list(job.chunks.order_by("ordinal", "id"))
        if existing:
            return existing
        texts = split_briefing_script(job.script)
        if not texts:
            raise TTSUnavailableError("Briefing script is empty after composition")
        BriefingChunk.objects.bulk_create([
            BriefingChunk(
                job=job,
                ordinal=index,
                text=text,
                text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            )
            for index, text in enumerate(texts)
        ])
        job.progress_current = 0
        job.progress_total = len(texts)
        job.stage = BriefingJob.Stage.TTS_GENERATING
        job.save(update_fields=["progress_current", "progress_total", "stage"])
        append_job_event(job, "chunks_planned", f"Planned {len(texts)} resumable audio chunks")
        return list(job.chunks.order_by("ordinal", "id"))


def _chunk_relative_path(job_id, chunk: BriefingChunk) -> str:
    return f"voice/chunks/{job_id}/chunk-{chunk.ordinal:03d}.wav"


@_retry_sqlite_locks
def _mark_chunk_cancelled(job_id, chunk_id) -> None:
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        chunk = BriefingChunk.objects.select_for_update().get(pk=chunk_id)
        if job.status == BriefingJob.Status.CANCELLED:
            chunk.status = BriefingChunk.Status.CANCELLED
            chunk.output = ""
            chunk.duration_seconds = 0.0
            chunk.save(update_fields=["status", "output", "duration_seconds", "updated_at"])


@_retry_sqlite_locks
def _mark_chunk_failed(job_id, worker_id: str, chunk_id, exc: Exception) -> None:
    with transaction.atomic():
        job = BriefingJob.objects.select_for_update().get(pk=job_id)
        chunk = BriefingChunk.objects.select_for_update().get(pk=chunk_id)
        if job.status == BriefingJob.Status.CANCELLED:
            chunk.status = BriefingChunk.Status.CANCELLED
            chunk.output = ""
            chunk.duration_seconds = 0.0
            chunk.save(update_fields=["status", "output", "duration_seconds", "updated_at"])
            return
        if job.status != BriefingJob.Status.RUNNING or job.worker_id != worker_id:
            return
        failure = classify_job_error(exc, stage=job.stage)
        details = sanitize_error_details({
            "exception_type": exc.__class__.__name__,
            "stage": job.stage,
            **failure.details,
        })
        chunk.status = BriefingChunk.Status.FAILED
        chunk.output = ""
        chunk.duration_seconds = 0.0
        chunk.error_code = failure.code
        chunk.error_message = sanitize_error_details(failure.message)
        chunk.error_details = details
        chunk.save(update_fields=[
            "status", "output", "duration_seconds", "error_code", "error_message",
            "error_details", "updated_at",
        ])
        append_job_event(
            job,
            "chunk_failed",
            f"Audio chunk {chunk.ordinal + 1} failed",
            {"chunk": chunk.ordinal, "error_code": failure.code, "details": details},
        )


@_retry_sqlite_locks
def _generate_one_chunk(job_id, worker_id: str, chunk_id, tts_session) -> BriefingChunk:
    """Generate one durable chunk; completed valid output is reused on retry."""
    _ensure_owned(job_id, worker_id)

    def start_chunk():
        with transaction.atomic():
            job = BriefingJob.objects.select_for_update().get(pk=job_id)
            chunk = BriefingChunk.objects.select_for_update().get(pk=chunk_id)
            if job.status == BriefingJob.Status.CANCELLED:
                raise BriefingJobCancelled("Briefing job was cancelled")
            if job.status != BriefingJob.Status.RUNNING or job.worker_id != worker_id:
                raise BriefingWorkerLeaseLost("Briefing job is no longer owned by this worker")
            if chunk.status == BriefingChunk.Status.COMPLETED and chunk.output:
                existing = Path(settings.MEDIA_ROOT) / chunk.output.name
                try:
                    _validate_wav(existing)
                    return chunk, None, None, None, True
                except (OSError, ValueError, wave.Error, TTSUnavailableError):
                    chunk.status = BriefingChunk.Status.PENDING
                    chunk.output = ""
                    chunk.duration_seconds = 0.0
            elif chunk.status == BriefingChunk.Status.RUNNING:
                chunk.status = BriefingChunk.Status.PENDING
                chunk.output = ""
                chunk.duration_seconds = 0.0
            chunk.status = BriefingChunk.Status.RUNNING
            chunk.attempts += 1
            chunk.error_code = ""
            chunk.error_message = ""
            chunk.error_details = {}
            chunk.save(update_fields=[
                "status", "attempts", "output", "duration_seconds", "error_code",
                "error_message", "error_details", "updated_at",
            ])
            return chunk, chunk.text, chunk.seed, chunk.ordinal, False

    chunk, text, seed, ordinal, already_completed = _with_sqlite_lock_retry(
        start_chunk, label="start_tts_chunk"
    )
    if already_completed:
        return chunk

    relative = _chunk_relative_path(job_id, chunk)
    output = Path(settings.MEDIA_ROOT) / relative
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        info = tts_session.generate(
            text, output, timeout=CHUNK_TIMEOUT_SECONDS, seed=seed
        )
        metadata = _validate_wav(output)
        _ensure_owned(job_id, worker_id)
    except BriefingJobCancelled:
        output.unlink(missing_ok=True)
        _mark_chunk_cancelled(job_id, chunk_id)
        raise
    except BriefingWorkerLeaseLost:
        output.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001 - converted into durable fact below
        output.unlink(missing_ok=True)
        _mark_chunk_failed(job_id, worker_id, chunk_id, exc)
        raise

    def complete_chunk():
        with transaction.atomic():
            job = BriefingJob.objects.select_for_update().get(pk=job_id)
            current = BriefingChunk.objects.select_for_update().get(pk=chunk_id)
            if job.status == BriefingJob.Status.CANCELLED:
                output.unlink(missing_ok=True)
                current.status = BriefingChunk.Status.CANCELLED
                current.output = ""
                current.duration_seconds = 0.0
                current.save(update_fields=["status", "output", "duration_seconds", "updated_at"])
                raise BriefingJobCancelled("Briefing job was cancelled")
            if job.status != BriefingJob.Status.RUNNING or job.worker_id != worker_id:
                output.unlink(missing_ok=True)
                raise BriefingWorkerLeaseLost("Briefing job is no longer owned by this worker")
            current.status = BriefingChunk.Status.COMPLETED
            current.output.name = relative
            current.duration_seconds = float(metadata["duration_seconds"])
            current.route = str(info.get("route") or info.get("host") or "")
            current.save(update_fields=["status", "output", "duration_seconds", "route", "updated_at"])
            job.progress_current = job.chunks.filter(status=BriefingChunk.Status.COMPLETED).count()
            job.progress_total = job.chunks.count()
            if current.route:
                job.route = current.route
            if "pc_was_online" in info:
                job.pc_was_online = bool(info["pc_was_online"])
            if info.get("pc_woken_by_job"):
                job.pc_woken_by_job = True
            job.heartbeat_at = timezone.now()
            job.save(update_fields=[
                "progress_current", "progress_total", "route", "pc_was_online",
                "pc_woken_by_job", "heartbeat_at",
            ])
            append_job_event(
                job,
                "chunk_completed",
                f"Generated audio chunk {ordinal + 1} of {job.progress_total}",
                {"chunk": ordinal, "route": current.route, "duration_seconds": current.duration_seconds},
            )
            return current

    return _with_sqlite_lock_retry(complete_chunk, label="complete_tts_chunk")


@_retry_sqlite_locks
def _publish(job_id, worker_id: str) -> BriefingJob:
    """Create a public VoiceSummary only after every durable chunk validates."""
    job = _ensure_owned(job_id, worker_id)
    chunks = list(job.chunks.order_by("ordinal", "id"))
    if not chunks or any(chunk.status != BriefingChunk.Status.COMPLETED or not chunk.output for chunk in chunks):
        raise TTSUnavailableError("Cannot publish before every audio chunk completes")
    paths = [Path(settings.MEDIA_ROOT) / chunk.output.name for chunk in chunks]
    final_relative = f"voice/daily-job-{job.pk}.wav"
    final_path = Path(settings.MEDIA_ROOT) / final_relative
    try:
        metadata = _concat_wavs(paths, final_path)

        def persist_publication():
            with transaction.atomic():
                locked = BriefingJob.objects.select_for_update().get(pk=job_id)
                if locked.status == BriefingJob.Status.CANCELLED:
                    raise BriefingJobCancelled("Briefing job was cancelled")
                if locked.status != BriefingJob.Status.RUNNING or locked.worker_id != worker_id:
                    raise BriefingWorkerLeaseLost("Briefing job is no longer owned by this worker")
                from brain.briefing_jobs import briefing_length_label
                if locked.kind == BriefingJob.Kind.CUSTOM:
                    if locked.deep_dive:
                        title = f"Deep dive · {len(locked.selected_story_ids or [])} stories"
                    else:
                        title = f"Custom briefing · {len(locked.selected_story_ids or [])} stories"
                    summary = VoiceSummary.objects.create(
                        kind=VoiceSummary.Kind.CUSTOM,
                        title=title,
                        script=locked.script,
                        audio=final_relative,
                        duration_seconds=float(metadata["duration_seconds"]),
                        model=DAILY_MODEL,
                        story_ids=locked.selected_story_ids,
                        deep_dive=locked.deep_dive,
                    )
                else:
                    summary = VoiceSummary.objects.create(
                        kind=VoiceSummary.Kind.DAILY,
                        title=f"Briefing · {briefing_length_label(locked.requested_minutes)} · {timezone.localdate().isoformat()}",
                        script=locked.script,
                        audio=final_relative,
                        duration_seconds=float(metadata["duration_seconds"]),
                        model=DAILY_MODEL,
                        story_ids=locked.selected_story_ids,
                    )
                locked.completed_summary = summary
                locked.status = BriefingJob.Status.COMPLETED
                locked.stage = BriefingJob.Stage.COMPLETED
                locked.completed_at = timezone.now()
                locked.progress_current = locked.progress_total
                locked.retryable = False
                locked.save(update_fields=[
                    "completed_summary", "status", "stage", "completed_at", "progress_current", "retryable",
                ])
                append_job_event(locked, "published", "Validated audio published to the briefing archive", {
                    "summary_id": summary.pk,
                    "duration_seconds": metadata["duration_seconds"],
                })
                return locked

        return _with_sqlite_lock_retry(persist_publication, label="publish_briefing")
    except (BriefingJobCancelled, BriefingWorkerLeaseLost):
        final_path.unlink(missing_ok=True)
        raise


@_retry_sqlite_locks
def _fail_job(job_id, worker_id: str, exc: Exception) -> BriefingJob:
    """Persist a factual failure first, then attempt optional LLM interpretation."""
    current = BriefingJob.objects.get(pk=job_id)
    if current.status == BriefingJob.Status.CANCELLED or current.worker_id != worker_id:
        return current
    failure = classify_job_error(exc, stage=current.stage)
    failed = transition_job(
        job_id,
        status=BriefingJob.Status.FAILED,
        stage=BriefingJob.Stage.FAILED,
        event_type="failed",
        message=sanitize_error_details(failure.message),
        details=sanitize_error_details({
            "exception_type": exc.__class__.__name__,
            "stage": failure.stage,
            **failure.details,
        }),
        error_code=failure.code,
        error_message=sanitize_error_details(failure.message),
        error_details=sanitize_error_details({
            "stage": failure.stage,
            "available_actions": list(failure.available_actions),
            **failure.details,
        }),
        retryable=failure.retryable,
        completed_at=timezone.now(),
        expected_statuses=[BriefingJob.Status.RUNNING],
        worker_id=worker_id,
    )
    if failed is None:
        return BriefingJob.objects.get(pk=job_id)
    try:
        diagnose_job_error(failed)
    except Exception:  # noqa: BLE001 - factual failure remains useful without AI diagnosis
        logger.exception("Briefing job %s diagnosis failed", job_id)
    parked = park_retryable_failure(job_id)
    if parked is not None:
        return parked
    return BriefingJob.objects.get(pk=job_id)


def execute_briefing_job(job_id, worker_id: str) -> BriefingJob:
    """Execute one worker-owned job, resuming its persisted chunks on retry."""
    job = _ensure_owned(job_id, worker_id)
    try:
        if job.refresh and not job.script and not job.ingest_run_id:
            _stage(
                job_id, worker_id, BriefingJob.Stage.REFRESHING, "refreshing",
                "Refreshing and deduplicating source feed",
            )
            _ensure_owned(job_id, worker_id)
            run = run_ingest()
            _stage(
                job_id, worker_id, BriefingJob.Stage.REFRESHING, "ingest_recorded",
                "Ingest complete; waiting for run-scoped content processing",
                ingest_run=run,
            )

        job = _ensure_owned(job_id, worker_id)
        _ensure_content_ready(job_id, worker_id)
        job = _ensure_owned(job_id, worker_id)
        if not job.script:
            if job.kind == BriefingJob.Kind.CUSTOM:
                # Custom jobs never refresh, auto-select, or run the daily
                # composer: they compose from exactly the persisted story ids.
                _stage(
                    job_id, worker_id, BriefingJob.Stage.COMPOSING, "composing",
                    "Composing custom spoken briefing script",
                )
                story_ids = list(job.selected_story_ids or [])
                stories = list(Story.objects.filter(pk__in=story_ids))
                by_id = {story.pk: story for story in stories}
                stories = [by_id[sid] for sid in story_ids if sid in by_id]
                script = compose_custom_script(stories, deep=job.deep_dive)
                _stage(
                    job_id, worker_id, BriefingJob.Stage.TTS_PLANNING, "composed",
                    "Custom spoken briefing script stored",
                    script=script,
                    selected_story_ids=story_ids,
                    voice_profile=DAILY_MODEL,
                )
            else:
                _stage(
                    job_id, worker_id, BriefingJob.Stage.SELECTING, "selecting",
                    "Selecting fresh stories not used by the previous briefing",
                )
                _stage(
                    job_id, worker_id, BriefingJob.Stage.COMPOSING, "composing",
                    "Composing spoken briefing script",
                )
                script, stories = compose_daily_script(minutes=job.requested_minutes)
                _stage(
                    job_id, worker_id, BriefingJob.Stage.TTS_PLANNING, "composed",
                    "Spoken briefing script stored",
                    script=script,
                    selected_story_ids=[story.pk for story in stories],
                    voice_profile=DAILY_MODEL,
                )

        _ensure_owned(job_id, worker_id)
        chunks = _plan_chunks(job_id, worker_id)
        job_for_speed = BriefingJob.objects.get(pk=job_id)
        session = open_briefing_tts_session(
            DAILY_MODEL,
            CHUNK_TIMEOUT_SECONDS,
            prefer_host=resolve_tts_prefer_host(job_for_speed),
            speed=DEEP_TTS_SPEED if job_for_speed.deep_dive else None,
        )
        try:
            for chunk in chunks:
                _ensure_owned(job_id, worker_id)
                _generate_one_chunk(job_id, worker_id, chunk.pk, session)
        finally:
            session.close()

        _stage(
            job_id, worker_id, BriefingJob.Stage.VALIDATING, "validating",
            "Validating and joining completed audio chunks",
        )
        _stage(
            job_id, worker_id, BriefingJob.Stage.PUBLISHING, "publishing",
            "Publishing validated briefing audio",
        )
        return _publish(job_id, worker_id)
    except BriefingJobCancelled:
        return BriefingJob.objects.get(pk=job_id)
    except BriefingContentDeferred:
        return BriefingJob.objects.get(pk=job_id)
    except BriefingWorkerLeaseLost:
        # Do not overwrite a job a different worker may now own.  Its expired
        # lease/heartbeat will make recovery deterministic if needed.
        return BriefingJob.objects.get(pk=job_id)
    except Exception as exc:  # noqa: BLE001 - normalized into durable job facts
        logger.exception("Briefing job %s failed", job_id)
        return _fail_job(job_id, worker_id, exc)
