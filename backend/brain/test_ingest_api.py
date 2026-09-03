from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from brain.models import IngestRun, ModerationDispatch, Signal, SignalPublicationJob


class IngestRunAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def make_signal(self, title, run, moderation):
        return Signal.objects.create(
            source=Signal.SourceKind.RSS,
            url=f"https://api.example.test/{title.lower().replace(' ', '-')}",
            title=title,
            content_hash=(title.encode().hex() + "0" * 64)[:64],
            published_at=timezone.now(),
            ingest_run=run,
            moderation=moderation,
        )

    @patch("brain.views.threading.Thread")
    def test_post_returns_202_and_durable_run_id(self, thread):
        response = self.client.post("/api/ingest/run/", {}, format="json")

        self.assertEqual(response.status_code, 202)
        self.assertIsNotNone(response.data["run_id"])
        self.assertTrue(IngestRun.objects.filter(pk=response.data["run_id"]).exists())
        thread.return_value.start.assert_called_once_with()

    def test_detail_returns_moderation_and_publication_counts(self):
        run = IngestRun.objects.create(
            status=IngestRun.Status.DONE,
            signals_fetched=4,
            signals_new=4,
            finished_at=timezone.now(),
        )
        pending = self.make_signal("Pending", run, Signal.Moderation.PENDING)
        reviewing = self.make_signal("Reviewing", run, Signal.Moderation.REVIEWING)
        approved = self.make_signal("Approved", run, Signal.Moderation.APPROVED)
        rejected = self.make_signal("Rejected", run, Signal.Moderation.REJECTED)
        SignalPublicationJob.objects.create(signal=approved, status=SignalPublicationJob.Status.QUEUED)
        ModerationDispatch.objects.create(ingest_run=run, status=ModerationDispatch.Status.ACCEPTED)

        response = self.client.get(f"/api/ingest-runs/{run.pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["pending"], 1)
        self.assertEqual(response.data["reviewing"], 1)
        self.assertEqual(response.data["approved"], 1)
        self.assertEqual(response.data["rejected"], 1)
        self.assertEqual(response.data["publishing"], 1)
        self.assertEqual(response.data["dispatch_status"], "accepted")
