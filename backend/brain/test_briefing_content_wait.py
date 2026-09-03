from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import TestCase
from django.utils import timezone

from brain.briefing_jobs import claim_next_job
from brain.briefing_pipeline import execute_briefing_job
from brain.models import BriefingJob, IngestRun, Signal, Story


class BriefingContentWaitTests(TestCase):
    def make_pending_signal(self, run):
        return Signal.objects.create(
            source=Signal.SourceKind.RSS,
            url="https://example.com/waiting",
            title="Waiting source",
            text="Pending content",
            content_hash="b" * 64,
            published_at=timezone.now(),
            ingest_run=run,
            moderation=Signal.Moderation.PENDING,
        )

    @patch("brain.briefing_pipeline.compose_daily_script")
    @patch("brain.briefing_pipeline.run_ingest")
    def test_refresh_waits_for_pending_run_content_without_tts(self, run_ingest, compose):
        run = IngestRun.objects.create(status=IngestRun.Status.DONE, finished_at=timezone.now())
        self.make_pending_signal(run)
        run_ingest.return_value = run
        job = BriefingJob.objects.create(
            idempotency_key="content-wait",
            requested_minutes=2,
            refresh=True,
            content_deadline_at=timezone.now() + timedelta(minutes=30),
        )
        claimed = claim_next_job("wait-worker")
        self.assertEqual(claimed.pk, job.pk)

        result = execute_briefing_job(job.pk, "wait-worker")

        result.refresh_from_db()
        self.assertEqual(result.status, BriefingJob.Status.RETRYING)
        self.assertEqual(result.stage, BriefingJob.Stage.WAITING_FOR_MODERATION)
        self.assertFalse(result.worker_id)
        self.assertIsNotNone(result.next_attempt_at)
        compose.assert_not_called()
        run_ingest.assert_called_once()

    def test_future_waiting_job_is_not_claimed(self):
        job = BriefingJob.objects.create(
            idempotency_key="future-wait",
            requested_minutes=2,
            refresh=False,
            status=BriefingJob.Status.RETRYING,
            next_attempt_at=timezone.now() + timedelta(hours=1),
        )

        self.assertIsNone(claim_next_job("future-worker"))
        job.refresh_from_db()
        self.assertEqual(job.status, BriefingJob.Status.RETRYING)
        self.assertFalse(job.worker_id)


class FallbackOnContentTimeoutTests(TestCase):
    """When the run's own content isn't published by deadline, fall back to
    already-published stories instead of failing empty (user req 2026-09-03)."""

    def make_approved_published_story(self, title="Published story"):
        story = Story.objects.create(
            title=title,
            url="https://example.com/" + title.replace(" ", "-").lower(),
        )
        story.published_at = timezone.now() - timedelta(hours=2)
        story.save(update_fields=["published_at"])
        return story

    def make_pending_run(self):
        run = IngestRun.objects.create(status=IngestRun.Status.DONE, finished_at=timezone.now())
        Signal.objects.create(
            source=Signal.SourceKind.RSS,
            url="https://example.com/pending", title="Pending signal",
            text="Unmoderated", content_hash="c" * 64,
            published_at=timezone.now(), ingest_run=run,
            moderation=Signal.Moderation.PENDING,
        )
        return run

    @patch("brain.briefing_pipeline.compose_daily_script")
    @patch("brain.briefing_pipeline.open_briefing_tts_session")
    @patch("brain.briefing_pipeline._plan_chunks", return_value=[])
    @patch("brain.briefing_pipeline._publish")
    @patch("brain.briefing_pipeline.run_ingest")
    def test_timeout_falls_back_to_published_stories_and_composes(
        self, run_ingest, _publish, _plan_chunks, open_session, compose
    ):
        # A publication backlog leaves the run unresolved past the deadline.
        run = self.make_pending_run()
        self.make_approved_published_story()
        run_ingest.return_value = run
        compose.return_value = ("A fallback spoken briefing script.", [])
        session = Mock()
        session.pc_was_online = False
        session.pc_woken_by_job = False
        open_session.return_value = session

        job = BriefingJob.objects.create(
            idempotency_key="fallback-content-timeout",
            requested_minutes=2,
            refresh=True,
            content_deadline_at=timezone.now() - timedelta(minutes=1),  # expired
        )
        claimed = claim_next_job("fallback-worker")
        self.assertEqual(claimed.pk, job.pk)

        result = execute_briefing_job(job.pk, "fallback-worker")

        result.refresh_from_db()
        # Must NOT fail; it should proceed to compose using the published fallback.
        self.assertNotIn(result.status, (BriefingJob.Status.FAILED,))
        compose.assert_called_once()
