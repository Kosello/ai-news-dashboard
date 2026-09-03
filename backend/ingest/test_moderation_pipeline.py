from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from brain.models import IngestRun, ModerationDispatch, Setting, Signal, SignalPublicationJob, Story
from ingest.moderation_queue import decide_signal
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

    def test_decide_signal_is_run_scoped_and_atomic(self):
        run = IngestRun.objects.create()
        newest = self.make_signal("Newest", run, timezone.now())
        other = self.make_signal("Other run", IngestRun.objects.create(), timezone.now())

        signal, _story, error = decide_signal(newest.pk, "approve", moderator="operator")

        self.assertIsNone(error)
        newest.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(newest.moderation, Signal.Moderation.APPROVED)
        self.assertEqual(other.moderation, Signal.Moderation.PENDING)

    def test_decide_signal_reject_does_not_queue_publication(self):
        run = IngestRun.objects.create()
        sig = self.make_signal("Only", run)
        from brain.models import SignalPublicationJob

        signal, _story, error = decide_signal(sig.pk, "reject", moderator="operator")
        self.assertIsNone(error)
        sig.refresh_from_db()
        self.assertEqual(sig.moderation, Signal.Moderation.REJECTED)
        self.assertEqual(SignalPublicationJob.objects.filter(signal=sig).count(), 0)

    def test_decide_signal_approval_queues_publication(self):
        run = IngestRun.objects.create()
        sig = self.make_signal("Only", run)
        from brain.models import SignalPublicationJob

        signal, _story, error = decide_signal(sig.pk, "approve", moderator="operator")
        self.assertIsNone(error)
        self.assertEqual(SignalPublicationJob.objects.filter(signal=sig).count(), 1)

    def test_decide_signal_rejects_unknown_ids(self):
        _signal, _story, error = decide_signal(999999, "approve")
        self.assertIn("not found", error)

    def test_decide_signal_wrong_claim_refused(self):
        run = IngestRun.objects.create()
        sig = self.make_signal("Claimed", run)
        sig.moderation = Signal.Moderation.REVIEWING
        sig.moderation_claim_token = "tok-1"
        sig.save(update_fields=["moderation", "moderation_claim_token"])

        _s, _story, error = decide_signal(sig.pk, "approve", claim_token="wrong")
        self.assertIn("owned by another moderation claim", error)
        sig.refresh_from_db()
        self.assertEqual(sig.moderation, Signal.Moderation.REVIEWING)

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

    @override_settings(MODERATION_WRITES_ENABLED=True)
    @patch("ingest.pipeline.fetch_all")
    def test_live_gate_enables_only_new_dispatches(self, fetch_all):
        old_run = IngestRun.objects.create()
        old_dispatch = ModerationDispatch.objects.create(ingest_run=old_run)
        fetch_all.return_value = ([
            {
                "source": "rss",
                "url": "https://example.com/live-gate-item",
                "title": "Live gate item",
                "text": "A source excerpt.",
                "author": "author",
                "published_at": timezone.now(),
            }
        ], [])
        Setting.set("moderation_mode", "hermes")

        run_ingest()

        new_dispatch = ModerationDispatch.objects.get(
            ingest_run__signals__url="https://example.com/live-gate-item"
        )
        old_dispatch.refresh_from_db()
        self.assertTrue(new_dispatch.execution_enabled)
        self.assertFalse(old_dispatch.execution_enabled)

class FailClosedInsertionTests(TestCase):
    """Task 1 RED: initial INSERT must be fail-closed; stored 'hermes' reads as worker.

    These tests fail before Task 2 because Signal.moderation defaults to APPROVED
    and run_ingest only pins PENDING in a later save.
    """

    def _item(self, url, title):
        return {
            "source": "rss",
            "url": url,
            "title": title,
            "text": "A source excerpt.",
            "author": "author",
            "published_at": timezone.now(),
        }

    @patch("ingest.pipeline.fetch_all")
    def test_worker_mode_signal_is_pending_in_initial_insert_defaults(self, fetch_all):
        """The PENDING value must be inside get_or_create defaults, not a later save."""
        fetch_all.return_value = ([self._item("https://example.com/initial", "Initial")], [])
        Setting.set("moderation_mode", "worker")

        captured = {}
        original_get_or_create = Signal.objects.get_or_create

        def capturing_get_or_create(*args, **kwargs):
            captured.update(kwargs.get("defaults") or {})
            return original_get_or_create(*args, **kwargs)

        with patch.object(Signal.objects, "get_or_create", side_effect=capturing_get_or_create):
            run = run_ingest()

        self.assertEqual(run.signals_new, 1)
        self.assertIn("moderation", captured, "moderation must be set in initial INSERT defaults")
        self.assertEqual(captured["moderation"], Signal.Moderation.PENDING)

    @patch("ingest.pipeline.fetch_all")
    def test_auto_mode_signal_inserts_approved_explicitly(self, fetch_all):
        fetch_all.return_value = ([self._item("https://example.com/auto", "Auto")], [])
        Setting.set("moderation_mode", "auto")

        with patch("ingest.pipeline.BrainClient"), patch("ingest.pipeline._publish_signal"):
            run_ingest()

        signal = Signal.objects.get(url="https://example.com/auto")
        self.assertEqual(signal.moderation, Signal.Moderation.APPROVED)
        self.assertEqual(signal.moderated_by, "auto")

    def test_stored_hermes_setting_reads_as_worker_alias(self):
        Setting.set("moderation_mode", "hermes")
        from ingest.pipeline import moderation_mode

        self.assertEqual(moderation_mode(), "worker")
        self.assertEqual(Setting.get("moderation_mode"), "hermes")  # stored value untouched

    def test_find_more_signal_creation_is_fail_closed(self):
        """find_more creates run-less Signals; its INSERT must pin moderation=PENDING."""
        from unittest.mock import patch as patch_fn

        import brain.find_more as find_more_module

        captured = {}
        original_get_or_create = Signal.objects.get_or_create

        def capturing_get_or_create(*args, **kwargs):
            captured.update(kwargs.get("defaults") or {})
            return original_get_or_create(*args, **kwargs)

        story = Story.objects.create(title="Anchor story", published_at=timezone.now())
        with patch_fn.object(Signal.objects, "get_or_create", side_effect=capturing_get_or_create), \
                patch_fn.object(find_more_module, "_search_arxiv", return_value=[]), \
                patch_fn.object(find_more_module, "_search_reddit", return_value=[{
                    "source": "reddit",
                    "url": "https://example.com/found-more",
                    "title": "Found more",
                    "text": "An excerpt.",
                    "author": "someone",
                    "published_at": None,
                }]), \
                patch_fn.object(find_more_module, "story_keywords", return_value=["keyword"]):
            result = find_more_module.find_more(story)

        self.assertEqual(result["queued"], 1)
        self.assertIn("moderation", captured, "find_more must set moderation in initial INSERT defaults")
        self.assertEqual(captured["moderation"], Signal.Moderation.PENDING)
        signal = Signal.objects.get(url="https://example.com/found-more")
        self.assertIsNone(signal.ingest_run_id)