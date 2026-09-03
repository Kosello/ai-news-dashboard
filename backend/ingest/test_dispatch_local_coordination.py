"""Task 17: local dispatch coordination semantics (RED until implemented)."""
import hashlib
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from brain.models import IngestRun, ModerationDispatch, Signal
from ingest.content_worker import content_status_for_run


def make_run():
    return IngestRun.objects.create(status=IngestRun.Status.DONE)


def make_signal(run, i):
    url = f"http://x/{run.pk}/{i}"
    return Signal.objects.create(
        source=Signal.SourceKind.RSS,
        url=url,
        title=f"s{i}",
        text="excerpt",
        content_hash=hashlib.sha256(url.encode()).hexdigest(),
        published_at=timezone.now(),
        ingest_run=run,
        moderation=Signal.Moderation.PENDING,
    )


class DispatchCreationTests(TestCase):
    def test_new_dispatch_defaults_to_writes_disabled(self):
        run = make_run()
        make_signal(run, 0)
        dispatch, _ = ModerationDispatch.objects.get_or_create(ingest_run=run)
        self.assertFalse(dispatch.execution_enabled)

    def test_new_dispatch_has_no_webhook_delivery_marker(self):
        run = make_run()
        make_signal(run, 0)
        dispatch, _ = ModerationDispatch.objects.get_or_create(ingest_run=run)
        self.assertEqual(dispatch.delivery_id, "")

    def test_status_includes_batch_fields(self):
        run = make_run()
        make_signal(run, 0)
        ModerationDispatch.objects.create(
            ingest_run=run,
            status=ModerationDispatch.Status.RETRYING,
            attempts=2,
            next_attempt_at=timezone.now() + timedelta(seconds=30),
            last_error="x" * 400,
        )
        status = content_status_for_run(run.pk)
        self.assertEqual(status["dispatch_status"], "retrying")
        self.assertEqual(status["dispatch_attempts"], 2)
        self.assertIn("batch_retry_at", status)
        self.assertLessEqual(len(status["dispatch_error"]), 300)

    def test_blocked_batch_maps_to_blocked_state(self):
        run = make_run()
        make_signal(run, 0)
        ModerationDispatch.objects.create(
            ingest_run=run,
            status=ModerationDispatch.Status.FAILED,
            attempts=5,
            last_error="batch blocked after 5 attempts",
        )
        status = content_status_for_run(run.pk)
        self.assertEqual(status["dispatch_state"], "blocked")

    def test_no_signals_means_ready(self):
        run = make_run()
        status = content_status_for_run(run.pk)
        self.assertTrue(status["ready"])
        self.assertEqual(status["dispatch_state"], "none")


class BriefingMessageTests(TestCase):
    def test_wait_message_is_local(self):
        from brain.briefing_pipeline import WAITING_FOR_MODERATION_MESSAGE
        self.assertEqual(WAITING_FOR_MODERATION_MESSAGE, "Waiting for local moderation")
        self.assertNotIn("Hermes", WAITING_FOR_MODERATION_MESSAGE)
