""""Visible generation queue: briefing jobs expose what they wait on."""

from django.test import TestCase
from rest_framework.test import APIClient

from brain.models import (
    BriefingJob,
    IngestRun,
    ModerationDispatch,
    Signal,
    SignalPublicationJob,
)


class GenerationQueueTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.run = IngestRun.objects.create()
        self.signal = Signal.objects.create(
            ingest_run=self.run,
            source=Signal.SourceKind.RSS,
            title="Generation queue signal",
            url="https://example.com/gen1",
            content_hash="gen1-hash",
            moderation=Signal.Moderation.PENDING,
        )
        self.dispatch = ModerationDispatch.objects.create(
            ingest_run=self.run, execution_enabled=True
        )

    def _make_job(self, **overrides):
        from brain.briefing_jobs import briefing_idempotency_key
        fields = {
            "requested_minutes": 15,
            "refresh": True,
            "status": BriefingJob.Status.QUEUED,
            "stage": BriefingJob.Stage.QUEUED,
            "idempotency_key": briefing_idempotency_key(15, True),
        }
        fields.update(overrides)
        return BriefingJob.objects.create(**fields)

    def test_generation_block_lists_active_job_with_content_counts(self):
        job = self._make_job(
            status=BriefingJob.Status.RETRYING,
            stage=BriefingJob.Stage.WAITING_FOR_PUBLICATION,
            ingest_run=self.run,
        )
        body = self.client.get("/api/queue/").json()
        self.assertIn("generation", body)
        jobs = body["generation"]["jobs"]
        self.assertEqual(len(jobs), 1)
        entry = jobs[0]
        self.assertEqual(entry["id"], str(job.pk))
        self.assertEqual(entry["stage"], "waiting_for_publication")
        self.assertEqual(entry["ingest_run_id"], self.run.pk)
        # per-run content counts are exposed for the waiting stage
        self.assertIn("content", entry)
        self.assertEqual(entry["content"]["run_id"], self.run.pk)
        self.assertEqual(entry["content"]["pending"], 1)

    def test_pending_split_live_vs_backlog(self):
        # enabled dispatch -> live; disabled dispatch -> backlog
        frozen_run = IngestRun.objects.create()
        Signal.objects.create(
            ingest_run=frozen_run,
            source=Signal.SourceKind.RSS,
            title="Frozen backlog signal",
            url="https://example.com/frozen",
            content_hash="frozen-hash",
            moderation=Signal.Moderation.PENDING,
        )
        ModerationDispatch.objects.create(
            ingest_run=frozen_run, execution_enabled=False
        )
        body = self.client.get("/api/queue/").json()
        self.assertEqual(body["pending_count"], 2)
        self.assertEqual(body["pending_live_count"], 1)
        self.assertEqual(body["pending_backlog_count"], 1)

    def test_generation_block_empty_when_no_active_jobs(self):
        body = self.client.get("/api/queue/").json()
        self.assertEqual(body["generation"]["jobs"], [])
