from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from brain.models import IngestRun, ModerationDispatch, Signal, SignalPublicationJob, Story, StoryResearchJob
from ingest.content_worker import run_once


class ContentWorkerTests(TestCase):
    def make_signal(self, title="Signal", run=None, moderation=Signal.Moderation.APPROVED):
        return Signal.objects.create(
            source=Signal.SourceKind.RSS,
            url=f"https://example.com/{title.lower().replace(' ', '-')}",
            title=title,
            text="A source excerpt.",
            content_hash=(title.encode().hex() + "0" * 64)[:64],
            published_at=timezone.now(),
            ingest_run=run,
            moderation=moderation,
        )

    def test_dispatch_has_priority_over_publication(self):
        run = IngestRun.objects.create()
        signal = self.make_signal(run=run)
        SignalPublicationJob.objects.create(signal=signal)
        # Task 19: only execution_enabled dispatches are eligible; a disabled
        # dispatch is invisible to the worker, which falls through to
        # publication ("story_published"), not "moderation_dispatch_skipped".
        dispatch = ModerationDispatch.objects.create(ingest_run=run)
        self.assertFalse(dispatch.execution_enabled)

        with patch("ingest.content_worker._publish_signal") as publish, \
             patch("brain.client.BrainClient"):
            def fake_publish(_brain, current_signal, _context, _run):
                current_signal.processed = True
                current_signal.save(update_fields=["processed", "updated_at"])
                return Story.objects.create(
                    title="Disabled-dispatch fallthrough story",
                    published_at=current_signal.published_at,
                )
            publish.side_effect = fake_publish
            result = run_once("worker-one")

        self.assertEqual(result, "story_published")

        dispatch.refresh_from_db()
        # execution_enabled=False dispatches are never advanced to ACCEPTED or
        # MODERATED by the batch pipeline; they remain legacy rows.
        self.assertIn(
            dispatch.status,
            (ModerationDispatch.Status.SENDING, ModerationDispatch.Status.QUEUED),
        )
        # Task 15: no Hermes webhook — delivery_id is no longer written by the
        # content worker; it keeps its previous value (empty for new runs).
        self.assertNotEqual(dispatch.delivery_id, "delivery-1")
        job = SignalPublicationJob.objects.get(signal=signal)
        self.assertEqual(job.status, SignalPublicationJob.Status.COMPLETED)

    def test_enabled_dispatch_seeds_the_next_moderation_batch(self):
        run = IngestRun.objects.create()
        signal = self.make_signal(
            run=run, moderation=Signal.Moderation.PENDING
        )
        ModerationDispatch.objects.create(
            ingest_run=run, execution_enabled=True
        )

        result = run_once("worker-five")

        self.assertEqual(result, "moderation_batch_created")
        signal.refresh_from_db()
        self.assertEqual(signal.moderation, Signal.Moderation.REVIEWING)
        from brain.models import ModerationBatch
        self.assertTrue(
            ModerationBatch.objects.filter(ingest_run_id=run.pk).exists()
        )

    @patch("ingest.content_worker._publish_signal")
    @patch("brain.client.BrainClient")
    def test_publication_creates_a_usable_story_and_completes_job(self, brain, publish):
        run = IngestRun.objects.create()
        signal = self.make_signal("Publication", run=run)
        job = SignalPublicationJob.objects.create(signal=signal)
        story = Story.objects.create(title="Published story", published_at=signal.published_at)

        def fake_publish(_brain, current_signal, _context, _run):
            current_signal.processed = True
            current_signal.duplicate_of = story
            current_signal.save(update_fields=["processed", "duplicate_of", "updated_at"])
            story.signals.add(current_signal)
            return story

        publish.side_effect = fake_publish
        result = run_once("worker-two")

        self.assertEqual(result, "story_published")
        job.refresh_from_db()
        signal.refresh_from_db()
        self.assertEqual(job.status, SignalPublicationJob.Status.COMPLETED)
        self.assertEqual(job.story_id, story.pk)
        self.assertTrue(signal.processed)
        brain.assert_called_once()

    @patch("ingest.research.research_story")
    def test_research_is_lower_priority_and_does_not_remove_story(self, research):
        story = Story.objects.create(title="Ready story", summary="A brief summary")
        job = StoryResearchJob.objects.create(story=story)
        research.return_value = None

        result = run_once("worker-three")

        self.assertEqual(result, "research_completed")
        job.refresh_from_db()
        self.assertEqual(job.status, StoryResearchJob.Status.COMPLETED)
        self.assertTrue(Story.objects.filter(pk=story.pk).exists())
        research.assert_called_once_with(story)

    @patch("ingest.content_worker._publish_signal", return_value=None)
    def test_failed_publication_is_retried_without_losing_the_job(self, publish):
        signal = self.make_signal("Retry")
        job = SignalPublicationJob.objects.create(signal=signal)

        result = run_once("worker-four")

        self.assertEqual(result, "publication_failed")
        job.refresh_from_db()
        self.assertEqual(job.status, SignalPublicationJob.Status.RETRYING)
        self.assertTrue(job.next_attempt_at)
        publish.assert_called_once()

    @patch("ingest.content_worker._publish_signal")
    @patch("brain.client.BrainClient")
    def test_newer_publication_is_claimed_before_recovery_backlog(self, brain, publish):
        older = self.make_signal("Older publication")
        newer = self.make_signal("Newer publication")
        older.published_at = timezone.now() - timedelta(days=2)
        older.save(update_fields=["published_at", "updated_at"])
        newer.published_at = timezone.now()
        newer.save(update_fields=["published_at", "updated_at"])
        SignalPublicationJob.objects.create(signal=older)
        SignalPublicationJob.objects.create(signal=newer)

        story = Story.objects.create(title="Newest story", published_at=newer.published_at)

        def fake_publish(_brain, signal, _context, _run):
            signal.processed = True
            signal.save(update_fields=["processed", "updated_at"])
            story.signals.add(signal)
            return story

        publish.side_effect = fake_publish
        result = run_once("newest-first-worker")

        self.assertEqual(result, "story_published")
        newer.refresh_from_db()
        older.refresh_from_db()
        self.assertTrue(newer.processed)
        self.assertFalse(older.processed)
        brain.assert_called_once()


    def test_stale_worker_cannot_finish_reclaimed_publication_job(self):
        from ingest.content_worker import _finish_job

        signal = self.make_signal("Reclaimed")
        job = SignalPublicationJob.objects.create(
            signal=signal,
            status=SignalPublicationJob.Status.RUNNING,
            claimed_by="worker-two",
        )

        changed = _finish_job(job, worker_id="worker-one", success=True)

        self.assertFalse(changed)
        job.refresh_from_db()
        self.assertEqual(job.status, SignalPublicationJob.Status.RUNNING)
        self.assertEqual(job.claimed_by, "worker-two")
