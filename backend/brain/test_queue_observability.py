"""Task 20: durable moderation observability on the existing /api/queue/ endpoint."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from brain.models import (
    IngestRun,
    ModerationBatch,
    ModerationDispatch,
    SignalPublicationJob,
    Signal,
)


class QueueObservabilityTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.run = IngestRun.objects.create()
        self.signal = Signal.objects.create(
            ingest_run=self.run,
            source=Signal.SourceKind.RSS,
            title="Queue observability signal",
            url="https://example.com/q1",
            content_hash="q1-hash",
            moderation=Signal.Moderation.PENDING,
        )
        self.dispatch = ModerationDispatch.objects.create(ingest_run=self.run)

    def test_default_response_has_moderation_block(self):
        body = self.client.get("/api/queue/").json()
        self.assertIn("moderation", body)
        self.assertEqual(body["moderation"]["state"], "none")
        self.assertIsNone(body["moderation"]["batch_status"])
        self.assertEqual(body["briefing_waiting_on"], "moderation")

    def test_waiting_dispatch_surfaces_attempts_and_retry(self):
        self.dispatch.status = ModerationDispatch.Status.QUEUED
        self.dispatch.attempts = 2
        self.dispatch.next_attempt_at = timezone.now() + timedelta(seconds=90)
        self.dispatch.execution_enabled = True
        self.dispatch.save(update_fields=["status", "attempts", "next_attempt_at", "execution_enabled"])
        body = self.client.get("/api/queue/").json()
        mod = body["moderation"]
        self.assertEqual(mod["state"], "waiting")
        self.assertEqual(mod["attempts"], 2)
        self.assertIsNotNone(mod["retry_at"])
        self.assertEqual(body["briefing_waiting_on"], "moderation")

    def test_blocked_dispatch_surfaces_sanitized_error(self):
        self.dispatch.status = ModerationDispatch.Status.FAILED
        self.dispatch.attempts = 5
        self.dispatch.last_error = "x" * 900
        self.dispatch.execution_enabled = True
        self.dispatch.save(update_fields=["status", "attempts", "last_error", "execution_enabled"])
        body = self.client.get("/api/queue/").json()
        mod = body["moderation"]
        self.assertEqual(mod["state"], "blocked")
        self.assertTrue(mod["error"])
        self.assertLessEqual(len(mod["error"]), 300)

    def test_live_batch_status_and_error_code(self):
        batch = ModerationBatch.objects.create(
            request_id="req-q20-1",
            request_json={"signals": [self.signal.pk]},
            request_sha256="0" * 64,
            ingest_run=self.run,
            status=ModerationBatch.Status.RETRY_WAIT,
            last_error_code=ModerationBatch.ErrorCodes.SERVICE_TIMEOUT,
            attempts=3,
            next_attempt_at=timezone.now() + timedelta(seconds=120),
        )
        self.dispatch.status = ModerationDispatch.Status.QUEUED
        self.dispatch.attempts = 3
        self.dispatch.next_attempt_at = batch.next_attempt_at
        self.dispatch.execution_enabled = True
        self.dispatch.save(update_fields=["status", "attempts", "next_attempt_at", "execution_enabled"])
        body = self.client.get("/api/queue/").json()
        mod = body["moderation"]
        self.assertEqual(mod["batch_status"], "retry_wait")
        self.assertEqual(mod["batch_error_code"], "service_timeout")
        self.assertEqual(mod["attempts"], 3)
        self.assertIsNotNone(mod["retry_at"])

    def test_briefing_waiting_on_publication_when_publication_active(self):
        SignalPublicationJob.objects.create(
            signal=self.signal, status=SignalPublicationJob.Status.RUNNING
        )
        body = self.client.get("/api/queue/").json()
        self.assertEqual(body["briefing_waiting_on"], "publication")
