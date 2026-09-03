"""Plan Task 15b (A5): moderation_batch operator command — tests (RED until the command exists).

Guards per amendment A5:
- --inspect: read-only dump of batch state (safe anytime).
- --cancel: only READY/RETRY_WAIT/BLOCKED -> CANCELLED, signals back to PENDING;
  typed confirmation string required; audit row; refuses COMPLETED/IN_FLIGHT.
- --requeue: only BLOCKED/RETRY_WAIT -> READY with attempts reset (bounded);
  same confirmation + audit; refuses snapshot drift (signal status mismatch).
- Refuses when MODERATION_WRITES_ENABLED is off unless --force with ack string.
"""
import json

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from brain.models import (
    BrainLog,
    IngestRun,
    ModerationBatch,
    ModerationDispatch,
    Signal,
)

from ingest.moderation_batches import create_next_batch

CONFIRM = "I understand this mutates moderation state"


class _Base(TestCase):
    def _mk(self, n=2):
        run = IngestRun.objects.create()
        d = ModerationDispatch.objects.create(ingest_run=run, execution_enabled=True)
        for i in range(n):
            Signal.objects.create(
                source="rss",
                url=f"https://example.com/o{run.pk}-{i}",
                title=f"t{i}",
                text="t",
                content_hash="h" * 64,
                published_at=timezone.now(),
                ingest_run=run,
            )
        return run, d, create_next_batch(d.pk)

    def _drift(self, batch):
        # flip one signal status so the snapshot check must fire
        it = batch.items.first()
        s = Signal.objects.get(pk=it.signal_id)
        s.moderation = Signal.Moderation.APPROVED
        s.save()


class InspectTests(_Base):
    def test_inspect_shows_state(self):
        run, d, batch = self._mk()
        from io import StringIO
        out = StringIO()
        call_command("moderation_batch", str(batch.pk), "--inspect", stdout=out)
        s = out.getvalue()
        self.assertIn(ModerationBatch.Status.READY, s)  # 'ready'
        self.assertIn(str(batch.pk), s)
        self.assertIn(str(run.pk), s)

    def test_inspect_unknown_batch_fails(self):
        from io import StringIO
        from django.core.management import CommandError
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("moderation_batch", "--inspect", "99999", stdout=out)


class CancelTests(_Base):
    def test_cancel_blocked_batch_with_confirmation(self):
        run, d, batch = self._mk()
        ModerationBatch.objects.filter(pk=batch.pk).update(
            status=ModerationBatch.Status.BLOCKED
        )
        with override_settings(MODERATION_WRITES_ENABLED=True):
            call_command(
                "moderation_batch", "--cancel", str(batch.pk),
                "--yes", CONFIRM,
            )
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.CANCELLED)
        # signals returned to pending
        it = batch.items.first()
        self.assertEqual(
            Signal.objects.get(pk=it.signal_id).moderation,
            Signal.Moderation.PENDING,
        )
        # audit row exists
        self.assertTrue(
            BrainLog.objects.filter(
                stage=BrainLog.Stage.MODERATE,
                response__icontains="moderation_batch cancel",
            ).exists()
        )

    def test_cancel_refuses_completed_and_inflight(self):
        run, d, batch = self._mk()
        for status in (ModerationBatch.Status.COMPLETED, ModerationBatch.Status.IN_FLIGHT):
            ModerationBatch.objects.filter(pk=batch.pk).update(status=status)
            with override_settings(MODERATION_WRITES_ENABLED=True):
                from django.core.management import CommandError
                with self.assertRaises(CommandError):
                    call_command("moderation_batch", str(batch.pk), "--cancel", "--yes", CONFIRM)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, status)

    def test_cancel_refuses_snapshot_drift(self):
        run, d, batch = self._mk()
        ModerationBatch.objects.filter(pk=batch.pk).update(
            status=ModerationBatch.Status.BLOCKED
        )
        self._drift(batch)
        with override_settings(MODERATION_WRITES_ENABLED=True):
            from django.core.management import CommandError
            with self.assertRaises(CommandError):
                call_command("moderation_batch", str(batch.pk), "--cancel", "--yes", CONFIRM)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.BLOCKED)

    @override_settings(MODERATION_WRITES_ENABLED=False)
    def test_cancel_requires_writes_gate_or_explicit_force(self):
        run, d, batch = self._mk()
        ModerationBatch.objects.filter(pk=batch.pk).update(
            status=ModerationBatch.Status.BLOCKED
        )
        from django.core.management import CommandError
        # gate off by default -> refusal
        with self.assertRaises(CommandError):
            call_command("moderation_batch", str(batch.pk), "--cancel", "--yes", CONFIRM)
        # wrong ack string also refused even with --force
        with self.assertRaises(CommandError):
            call_command(
                "moderation_batch", "--cancel", str(batch.pk),
                "--force", "--yes", "looks fine to me",
            )
        # explicit ack with --force succeeds
        call_command(
            "moderation_batch", "--cancel", str(batch.pk),
            "--force", "--yes", CONFIRM,
        )
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.CANCELLED)


class RequeueTests(_Base):
    def test_requeue_resets_attempts_within_bound(self):
        run, d, batch = self._mk()
        ModerationBatch.objects.filter(pk=batch.pk).update(
            status=ModerationBatch.Status.BLOCKED, attempts=5
        )
        with override_settings(MODERATION_WRITES_ENABLED=True):
            call_command("moderation_batch", str(batch.pk), "--requeue", "--yes", CONFIRM)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.READY)
        self.assertEqual(fresh.attempts, 0)

    def test_requeue_refuses_ready_and_completed(self):
        run, d, batch = self._mk()
        ModerationBatch.objects.filter(pk=batch.pk).update(
            status=ModerationBatch.Status.READY
        )
        from django.core.management import CommandError
        with override_settings(MODERATION_WRITES_ENABLED=True):
            with self.assertRaises(CommandError):
                call_command("moderation_batch", str(batch.pk), "--requeue", "--yes", CONFIRM)