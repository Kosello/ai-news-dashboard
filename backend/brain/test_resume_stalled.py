"""Guarded resume of stalled briefing jobs.

The user action may only fire when no live generation owns the job:
a fresh heartbeat (worker actively making progress) must be refused, while a
genuinely stalled job (dead worker, stale heartbeat) resumes immediately,
keeping its completed audio chunks for the reclaiming worker.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from brain.briefing_jobs import resume_stalled_job, claim_next_job
from brain.models import BriefingJob


def _stalled_job():
    return BriefingJob.objects.create(
        idempotency_key='resume-test',
        requested_minutes=15,
        refresh=True,
        status=BriefingJob.Status.RUNNING,
        stage=BriefingJob.Stage.TTS_GENERATING,
        worker_id='briefing-dead-worker',
        heartbeat_at=timezone.now() - timedelta(minutes=40),
    )


class ResumeStalledJobTests(TestCase):
    def test_live_generation_is_refused(self):
        job = BriefingJob.objects.create(
            idempotency_key='resume-live',
            requested_minutes=15,
            refresh=True,
            status=BriefingJob.Status.RUNNING,
            stage=BriefingJob.Stage.TTS_GENERATING,
            worker_id='briefing-live-worker',
            heartbeat_at=timezone.now() - timedelta(seconds=30),
        )
        with self.assertRaises(ValueError) as ctx:
            resume_stalled_job(job.pk)
        self.assertIn('not stalled', str(ctx.exception))
        job.refresh_from_db()
        self.assertEqual(job.status, BriefingJob.Status.RUNNING)
        self.assertEqual(job.worker_id, 'briefing-live-worker')

    def test_stalled_job_returns_to_queue_and_is_claimed_immediately(self):
        job = _stalled_job()
        resumed = resume_stalled_job(job.pk)
        self.assertEqual(resumed.status, BriefingJob.Status.RETRYING)
        self.assertEqual(resumed.stage, BriefingJob.Stage.QUEUED)
        self.assertEqual(resumed.worker_id, '')
        self.assertEqual(resumed.events.order_by('-id').first().event_type, 'resume_requested')

        claimed = claim_next_job()
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.pk, job.pk)
        self.assertEqual(claimed.status, BriefingJob.Status.RUNNING)

    def test_stale_error_label_is_cleared_on_claim(self):
        job = _stalled_job()
        job.error_code = 'DATABASE_LOCKED'
        job.error_message = 'database is locked'
        job.save(update_fields=['error_code', 'error_message'])
        resume_stalled_job(job.pk)
        claimed = claim_next_job()
        claimed.refresh_from_db()
        self.assertEqual(claimed.error_code, '')
        self.assertEqual(claimed.error_message, '')

    def test_queued_job_only_skips_backoff(self):
        job = BriefingJob.objects.create(
            idempotency_key='resume-backoff',
            requested_minutes=15,
            refresh=True,
            status=BriefingJob.Status.RETRYING,
            next_attempt_at=timezone.now() + timedelta(minutes=10),
        )
        resumed = resume_stalled_job(job.pk)
        self.assertEqual(resumed.status, BriefingJob.Status.RETRYING)
        self.assertIsNone(resumed.next_attempt_at)

    def test_failed_and_terminal_jobs_are_refused(self):
        failed = BriefingJob.objects.create(
            idempotency_key='resume-failed',
            status=BriefingJob.Status.FAILED,
            error_code='WAV_INVALID',
            retryable=True,
        )
        with self.assertRaises(ValueError):
            resume_stalled_job(failed.pk)
