from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from brain.models import IngestRun, ModerationDispatch, Signal, SignalPublicationJob, Setting
from ingest.moderation_queue import apply_decisions, claim_pending_signals
from ingest.pipeline import moderate_signal, run_ingest


class ModerationQueueTests(TestCase):
    def make_signal(self, title, run=None, published_at=None):
        return Signal.objects.create(
            source=Signal.SourceKind.RSS,
            url=f"https://example.com/{title.replace(' ', '-').lower()}",
            title=title,
            text="A short source excerpt.",
            content_hash=(title.encode().hex() + "0" * 64)[:64],
            published_at=published_at or timezone.now(),
            ingest_run=run,
            moderation=Signal.Moderation.PENDING,
        )

    def test_claim_is_run_scoped_and_newest_first(self):
        run = IngestRun.objects.create()
        self.make_signal("Older", run, timezone.now() - timedelta(hours=1))
        newest = self.make_signal("Newest", run, timezone.now())
        other = self.make_signal("Other run", IngestRun.objects.create(), timezone.now())

        result = claim_pending_signals(run_id=run.pk, limit=10, claimed_by="webhook:test")

        self.assertEqual([item["id"] for item in result["signals"]], [newest.pk, 1])
        newest.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(newest.moderation, Signal.Moderation.REVIEWING)
        self.assertEqual(other.moderation, Signal.Moderation.PENDING)

    def test_decisions_are_atomic_and_approval_queues_publication(self):
        run = IngestRun.objects.create()
        first = self.make_signal("First", run)
        second = self.make_signal("Second", run)
        claim = claim_pending_signals(run_id=run.pk, claim_token="claim-one")

        applied = apply_decisions(
            [
                {"id": first.pk, "decision": "approve", "reason": "material"},
                {"id": second.pk, "decision": "reject", "reason": "low signal"},
            ],
            claim_token=claim["claim_token"],
        )

        self.assertEqual({signal.pk for signal in applied}, {first.pk, second.pk})
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.moderation, Signal.Moderation.APPROVED)
        self.assertEqual(second.moderation, Signal.Moderation.REJECTED)
        self.assertTrue(SignalPublicationJob.objects.filter(signal=first).exists())
        self.assertFalse(SignalPublicationJob.objects.filter(signal=second).exists())

    def test_invalid_batch_rolls_back_every_decision(self):
        run = IngestRun.objects.create()
        first = self.make_signal("First", run)
        second = self.make_signal("Second", run)
        claim = claim_pending_signals(run_id=run.pk, claim_token="claim-two")

        with self.assertRaises(ValueError):
            apply_decisions(
                [
                    {"id": first.pk, "decision": "approve"},
                    {"id": second.pk, "decision": "maybe"},
                ],
                claim_token=claim["claim_token"],
            )

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.moderation, Signal.Moderation.REVIEWING)
        self.assertEqual(second.moderation, Signal.Moderation.REVIEWING)
        self.assertEqual(SignalPublicationJob.objects.count(), 0)

    @patch("ingest.pipeline.BrainClient")
    def test_legacy_moderate_command_only_queues_approval(self, brain):
        signal = self.make_signal("Legacy command")

        returned, story, error = moderate_signal(signal.pk, "approve")

        self.assertIsNone(error)
        self.assertIsNone(story)
        self.assertEqual(returned.moderation, Signal.Moderation.APPROVED)
        self.assertTrue(SignalPublicationJob.objects.filter(signal=signal).exists())
        brain.assert_not_called()


class IngestDispatchTests(TestCase):
    @patch("ingest.pipeline.fetch_all")
    def test_hermes_ingest_links_new_signals_and_creates_dispatch(self, fetch_all):
        fetch_all.return_value = ([
            {
                "source": "rss",
                "url": "https://example.com/new-item",
                "title": "New item",
                "text": "A source excerpt.",
                "author": "author",
                "published_at": timezone.now(),
            }
        ], [])
        Setting.set("moderation_mode", "hermes")

        run = run_ingest()

        signal = Signal.objects.get(url="https://example.com/new-item")
        self.assertEqual(signal.ingest_run_id, run.pk)
        self.assertEqual(signal.moderation, Signal.Moderation.PENDING)
        self.assertEqual(run.signals_new, 1)
        self.assertEqual(ModerationDispatch.objects.get(ingest_run=run).status, ModerationDispatch.Status.QUEUED)
