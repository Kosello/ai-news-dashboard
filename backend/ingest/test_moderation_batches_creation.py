"""Plan Tasks 6-7 (plus amendment A2) tests: immutable batch creation.

RED until backend/ingest/moderation_batches.py exists with create_next_batch
and create_catchup_batch.
"""
import hashlib
import json

from django.test import TestCase, override_settings
from django.utils import timezone

from brain.models import IngestRun, ModerationBatch, ModerationDispatch, Signal
from ingest.moderation_batches import create_catchup_batch, create_next_batch
from ingest.moderation_contract import canonical_json_bytes, sha256_hex


def make_signal(url, run=None, moderation=Signal.Moderation.PENDING):
    return Signal.objects.create(
        source=Signal.SourceKind.RSS,
        url=url,
        title=f"Signal {url}",
        text="excerpt text",
        content_hash=hashlib.sha256(url.encode()).hexdigest(),
        published_at=timezone.now(),
        ingest_run=run,
        moderation=moderation,
    )


def make_dispatch(run, enabled=True):
    return ModerationDispatch.objects.create(ingest_run=run, execution_enabled=enabled)


class CreateNextBatchTests(TestCase):
    def test_claims_bounded_pending_and_binds_ownership(self):
        run = IngestRun.objects.create()
        dispatch = make_dispatch(run)
        for i in range(3):
            make_signal(f"https://example.com/{i}", run=run)

        batch = create_next_batch(dispatch_id=dispatch.pk, limit=2)

        self.assertIsNotNone(batch)
        self.assertEqual(batch.items.count(), 2)
        self.assertEqual(batch.ingest_run_id, run.pk)
        for link in batch.items.all():
            self.assertEqual(link.signal.moderation, Signal.Moderation.REVIEWING)
            self.assertEqual(link.signal.moderation_batch_id, batch.pk)
        self.assertEqual(
            Signal.objects.filter(ingest_run=run, moderation=Signal.Moderation.PENDING).count(),
            1,
        )

    def test_batch_stores_immutable_request_hash_and_item_hashes(self):
        run = IngestRun.objects.create()
        dispatch = make_dispatch(run)
        make_signal("https://example.com/a", run=run)
        make_signal("https://example.com/b", run=run)

        batch = create_next_batch(dispatch.pk)

        self.assertEqual(batch.status, ModerationBatch.Status.READY)
        self.assertEqual(batch.coordination, ModerationBatch.CoordinationKind.DISPATCH)
        self.assertEqual(len(batch.request_id), 32)
        self.assertEqual(batch.request_sha256, sha256_hex(canonical_json_bytes(batch.request_json)))
        stored = json.loads(json.dumps(batch.request_json))
        self.assertEqual(stored["request_id"], batch.request_id)
        self.assertEqual(batch.request_json["environment"], "development")
        self.assertEqual(batch.items.count(), 2)
        for link in batch.items.all():
            self.assertEqual(len(link.input_sha256), 64)

    def test_second_creator_never_reclaims_claimed_signals(self):
        run = IngestRun.objects.create()
        dispatch = make_dispatch(run)
        make_signal("https://example.com/one", run=run)
        make_signal("https://example.com/two", run=run)

        first = create_next_batch(dispatch_id=dispatch.pk)
        second = create_next_batch(dispatch_id=dispatch.pk)

        first_ids = {it.signal_id for it in first.items.all()}
        if second is None:
            # nothing left to claim
            total = Signal.objects.filter(ingest_run=run).count()
            self.assertEqual(len(first_ids), 2)
        else:
            second_ids = {it.signal_id for it in second.items.all()}
            self.assertEqual(first_ids & second_ids, set())

    def test_disabled_dispatch_never_claims(self):
        run = IngestRun.objects.create()
        held = make_signal("https://example.com/held", run=run)
        dispatch = make_dispatch(run, enabled=False)

        self.assertIsNone(create_next_batch(dispatch_id=dispatch.pk))

        held = Signal.objects.get(pk=held.pk)
        self.assertEqual(held.moderation, Signal.Moderation.PENDING)
        self.assertIsNone(held.moderation_batch)

    def test_failed_claim_rolls_back_atomically(self):
        run = IngestRun.objects.create()
        dispatch = make_dispatch(run)
        make_signal("https://example.com/one", run=run)

        from unittest.mock import patch as mock_patch
        with mock_patch.object(
            ModerationBatch.objects, "create", side_effect=RuntimeError("boom")
        ):
            with self.assertRaises(RuntimeError):
                create_next_batch(dispatch.pk)

        self.assertEqual(ModerationBatch.objects.count(), 0)
        self.assertEqual(
            Signal.objects.filter(moderation=Signal.Moderation.REVIEWING).count(),
            0,
        )


class CatchupBatchTests(TestCase):
    """Amendment A2: the run-less find_more Signals need a documented claim path."""

    @override_settings(MODERATION_WRITES_ENABLED=True)
    def test_run_less_signals_are_claimable(self):
        a = make_signal("https://example.com/orphan-1", run=None)
        b = make_signal("https://example.com/orphan-2", run=None)

        batch = create_catchup_batch()

        self.assertIsNotNone(batch)
        self.assertEqual(batch.coordination, ModerationBatch.CoordinationKind.CATCHUP)
        self.assertEqual(batch.items.count(), 2)
        a = Signal.objects.get(pk=a.pk)
        self.assertEqual(a.moderation, Signal.Moderation.REVIEWING)
        self.assertEqual(a.moderation_batch_id, batch.pk)
        self.assertEqual(
            Signal.objects.filter(ingest_run__isnull=True, moderation=Signal.Moderation.PENDING).count(),
            0,
        )

    @override_settings(MODERATION_WRITES_ENABLED=True)
    def test_catchup_spares_run_bound_and_historical_rows(self):
        run = IngestRun.objects.create()
        held = make_signal("https://example.com/run-held", run=run)
        rejected = make_signal("https://example.com/old", moderation=Signal.Moderation.REJECTED)

        batch = create_catchup_batch()

        self.assertIsNone(batch)  # nothing run-less and pending -> nothing to claim
        held = Signal.objects.get(pk=held.pk)
        self.assertEqual(held.moderation, Signal.Moderation.PENDING)
        rejected = Signal.objects.get(pk=rejected.pk)
        self.assertEqual(rejected.moderation, Signal.Moderation.REJECTED)

    def test_catchup_gate_follows_live_writes_setting(self):
        make_signal("https://example.com/gated", run=None)

        from django.test import override_settings as _ov

        with override_settings(MODERATION_WRITES_ENABLED=False):
            self.assertIsNone(create_catchup_batch())
        with override_settings(MODERATION_WRITES_ENABLED=True):
            batch = create_catchup_batch() if False else self._catchup_allowed()
            self.assertIsNotNone(batch)
            self.assertEqual(batch.items.count(), 1)

    def _catchup_allowed(self):
        return create_catchup_batch()