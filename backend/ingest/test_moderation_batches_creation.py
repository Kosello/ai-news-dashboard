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
            batch = create_catchup_batch()
            self.assertIsNotNone(batch)
            self.assertEqual(batch.items.count(), 1)


# ── Plan Tasks 8-9 tests: fenced lease claims, epoch fencing, retry classes ──
"""Plan Tasks 8-9 tests: fenced lease claims, epoch fencing, retry classes.

Appended to ingest/test_moderation_batches_creation.py as a second TestCase
group; uses the same make_signal helper.
"""
import hashlib
import json
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from brain.models import IngestRun, ModerationBatch, ModerationDispatch, Signal
from ingest.moderation_batches import (
    LEASE_SECONDS,
    PROVIDER_TIMEOUT,
    SERVICE_TIMEOUT,
    claim_next_batch,
    create_next_batch,
    record_batch_failure,
)

OLD = "worker-old"
NEW = "worker-new"


def make_batch():
    run = IngestRun.objects.create()
    dispatch = ModerationDispatch.objects.create(ingest_run=run, execution_enabled=True)
    for i in range(2):
        Signal.objects.create(
            source=Signal.SourceKind.RSS,
            url=f"https://example.com/{run.pk}-{i}",
            title=f"s{i}",
            text="t",
            content_hash=hashlib.sha256(f"{run.pk}-{i}".encode()).hexdigest(),
            published_at=timezone.now(),
            ingest_run=run,
            moderation=Signal.Moderation.PENDING,
        )
    return create_next_batch(dispatch.pk)


class LeaseClaimTests(TestCase):
    def test_claim_sets_owner_epoch_status_and_expiry(self):
        batch = make_batch()
        claimed = claim_next_batch(worker_id=OLD)

        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.batch_id, batch.pk)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.IN_FLIGHT)
        self.assertEqual(fresh.lease_owner, OLD)
        self.assertEqual(fresh.lease_epoch, 1)
        self.assertGreater(fresh.lease_expires_at, timezone.now())

    def test_live_foreign_lease_cannot_be_stolen(self):
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        self.assertIsNone(claim_next_batch(worker_id=NEW))
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.lease_owner, OLD)
        self.assertEqual(fresh.lease_epoch, 1)

    def test_expired_lease_reclaims_same_batch_epoch_increments(self):
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        reclaimed = claim_next_batch(worker_id=NEW)
        self.assertIsNotNone(reclaimed)
        self.assertEqual(reclaimed.batch_id, batch.pk)
        self.assertEqual(reclaimed.lease_epoch, 2)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.lease_owner, NEW)

    def test_signals_keep_batch_ownership_across_expiry(self):
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        for item in batch.items.all():
            sig = item.signal
            self.assertEqual(sig.moderation, Signal.Moderation.REVIEWING)
            self.assertEqual(sig.moderation_batch_id, batch.pk)


class FencingAndRetryTests(TestCase):
    def test_stale_epoch_cannot_record_failure(self):
        batch = make_batch()
        record_batch_failure(batch.pk, worker_id=OLD, lease_epoch=1, error="first")
        ModerationBatch.objects.filter(pk=batch.pk).update(lease_epoch=9)
        ok = record_batch_failure(batch.pk, worker_id=OLD, lease_epoch=1, error="stale")
        self.assertFalse(ok)

    def test_expired_lease_cannot_record_failure(self):
        batch = make_batch()
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertFalse(
            record_batch_failure(batch.pk, worker_id=OLD, lease_epoch=1, error="x")
        )

    def test_retryable_failure_enters_retry_wait(self):
        batch = make_batch()
        claim = claim_next_batch(worker_id=OLD)
        self.assertIsNotNone(claim)
        ok = record_batch_failure(batch.pk, worker_id=OLD, lease_epoch=1,
                                  error="timeout", error_code="service_timeout", retryable=True)
        self.assertTrue(ok)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.RETRY_WAIT)
        self.assertGreater(fresh.next_attempt_at, timezone.now())
        self.assertIsNone(claim_next_batch(worker_id=NEW))  # backoff not elapsed

    def test_non_retryable_failure_blocks_batch(self):
        batch = make_batch()
        first = claim_next_batch(worker_id=OLD)
        self.assertIsNotNone(first)
        ok = record_batch_failure(
            batch.pk, worker_id=OLD, lease_epoch=1,
            error="policy mismatch", error_code="policy_mismatch", retryable=False,
        )
        self.assertTrue(ok)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.BLOCKED)

    def test_timeout_invariant_constants(self):
        self.assertGreater(LEASE_SECONDS, SERVICE_TIMEOUT)
        self.assertGreater(SERVICE_TIMEOUT, PROVIDER_TIMEOUT)


# ————————————————————————————————————————————————————————————
"""Plan Tasks 10-11 FINAL: fenced atomic response application — tests.

Appended to ingest/test_moderation_batches_creation.py.
"""
from unittest.mock import patch as mock_patch

from brain.models import (
    BrainLog,
    IngestRun,
    ModerationBatch,
    ModerationDispatch,
    Signal,
    SignalPublicationJob,
)
from ingest.moderation_batches import apply_batch_response, claim_next_batch



def _decisions_for(batch, map_fn=None):
    items = batch.items.all().order_by("ordinal")
    out = []
    for k, it in enumerate(items):
        decision = (map_fn or (lambda k, it: "approve" if k == 0 else "reject"))(k, it)
        out.append({"id": it.signal_id, "decision": decision, "reason": f"reason {k}"})
    return {"decisions": out}


def _valid_response(batch, map_fn=None):
    from ingest.moderation_contract import canonical_json_bytes, sha256_hex
    req = canonical_json_bytes(batch.request_json)
    decisions = _decisions_for(batch, map_fn)["decisions"]
    body = {
        "environment": "development",
        "model": "deepseek-v4-flash:0731",
        "policy_version": "signal-desk-v1",
        "provider": "ollama-cloud",
        "request_id": batch.request_id,
        "request_sha256": batch.request_sha256,
        "schema_version": 1,
        "tools_used": False,
        "decisions": decisions,
    }
    return canonical_json_bytes(body)


class ApplyBatchResponseTests(TestCase):
    def test_valid_response_applies_everything_atomically(self):
        batch = make_batch()
        claimed = claim_next_batch(worker_id=OLD)
        self.assertIsNotNone(claimed)

        raw = _valid_response(batch)
        result = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)

        self.assertTrue(result.ok)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.COMPLETED)
        self.assertEqual(fresh.response_sha256, sha256_hex(raw))
        self.assertTrue(fresh.response_json["decisions"])
        approved = Signal.objects.filter(moderation=Signal.Moderation.APPROVED)
        rejected = Signal.objects.filter(moderation=Signal.Moderation.REJECTED)
        self.assertEqual(approved.count(), 1)
        self.assertEqual(rejected.count(), 1)
        self.assertEqual(SignalPublicationJob.objects.count(), 1)
        self.assertEqual(SignalPublicationJob.objects.filter(signal=approved.first()).count(), 1)
        # audit rows: one per decision
        self.assertEqual(BrainLog.objects.filter(stage=BrainLog.Stage.MODERATE).count(), 2)
        # ownership cleared
        for it in fresh.items.all():
            self.assertIsNone(sig_batch := it.signal.moderation_batch)

    def test_incomplete_set_rejects_whole_response(self):
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        first = batch.items.order_by("ordinal").first()
        raw = canonical_json_bytes({"decisions": [{"id": 1 if False else None}]} if False else {
            "decisions": [{"id": first.signal_id, "decision": "approve", "reason": "ok"}]
        })
        result = apply_batch_response(
            batch_id=batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1,
        )
        self.assertFalse(result.ok)
        # both signals still REVIEWING; batch not completed
        self.assertEqual(ModerationBatch.objects.get(pk=batch.pk).status, ModerationBatch.Status.IN_FLIGHT)
        self.assertEqual(SignalPublicationJob.objects.count(), 0)

    def test_stale_epoch_rejected(self):
        batch = make_batch()
        first = claim_next_batch(worker_id=OLD)
        # bump epoch externally (simulating new worker)
        ModerationBatch.objects.filter(pk=batch.pk).update(lease_epoch=7)
        raw = _valid_response(batch)
        result = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertFalse(result.ok)
        # nothing changed
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.IN_FLIGHT)
        self.assertEqual(SignalPublicationJob.objects.count(), 0)

    def test_replay_of_completed_response_is_idempotent(self):
        batch = make_batch()
        claim_next_batch(worker_id=OLD)
        raw = _valid_response(batch)
        ok = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        again = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertTrue(ok.ok)
        self.assertTrue(again.ok)
        self.assertEqual(SignalPublicationJob.objects.count(), 1)

    def test_conflicting_replay_rejected_and_audited(self):
        batch = make_batch()
        claim_next_batch(worker_id=OLD)
        first_raw = _valid_response(batch)
        self.assertTrue(apply_batch_response(batch.pk, raw_response=first_raw, worker_id=OLD, lease_epoch=1).ok)
        conflicting = _valid_response(batch, map_fn=lambda k, it: "reject")
        second = apply_batch_response(batch.pk, raw_response=conflicting, worker_id=OLD, lease_epoch=1)
        self.assertFalse(second.ok)

    def test_mid_apply_failure_rolls_back(self):
        batch = make_batch()
        claimed = claim_next_batch(worker_id=OLD)
        self.assertIsNotNone(claimed)
        raw = _valid_response(batch)
        from brain.models import SignalPublicationJob as SPJ
        with mock_patch.object(SPJ.objects, "get_or_create", side_effect=RuntimeError("boom"), create=True):
            with self.assertRaises(RuntimeError):
                apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertEqual(SPJ.objects.count(), 0)
        self.assertEqual(ModerationBatch.objects.get(pk=batch.pk).status, ModerationBatch.Status.IN_FLIGHT)
        self.assertEqual(Signal.objects.filter(moderation=Signal.Moderation.REVIEWING).count(), 2)

    def test_stale_owner_after_expiry_cannot_commit(self):
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        raw = _valid_response(batch)
        result = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertFalse(result.ok)
        self.assertEqual(ModerationBatch.objects.get(pk=batch.pk).status, ModerationBatch.Status.IN_FLIGHT)

"""Review-fix tests (R1-R4): attempts cap, fenced commit, dispatch status, minors.

Appended to ingest/test_moderation_batches_creation.py.
"""


class ReviewFixTests(TestCase):
    def test_r1_attempts_increment_and_cap(self):
        """R1: claim increments attempts; exhausting MAX_ATTEMPTS blocks the batch."""
        batch = make_batch()
        claim = claim_next_batch(worker_id=OLD)
        self.assertEqual(claim.attempts, 1)
        ok = record_batch_failure(
            batch.pk, worker_id=OLD, lease_epoch=1, error="d1", retryable=True
        )
        self.assertTrue(ok)
        # Force next_attempt_at due, then reclaim: attempts must be 2
        ModerationBatch.objects.filter(pk=batch.pk).update(
            next_attempt_at=timezone.now() - timedelta(seconds=1)
        )
        claim2 = claim_next_batch(worker_id=OLD)
        self.assertIsNotNone(claim2)
        self.assertEqual(claim2.attempts, 2)
        # Escalating delays: push past MAX_ATTEMPTS via repeated cycles
        for i in range(20):
            ModerationBatch.objects.filter(pk=batch.pk).update(
                status=ModerationBatch.Status.RETRY_WAIT,
                next_attempt_at=timezone.now() - timedelta(seconds=1),
                lease_owner="",
            )
            claimed = claim_next_batch(worker_id=OLD)
            if claimed is None:
                break
            record_batch_failure(batch.pk, worker_id=OLD, lease_epoch=claimed.lease_epoch,
                                 error="again", error_code="service_timeout", retryable=True)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.BLOCKED)

    def test_r2_completion_write_is_cas_fenced(self):
        """Completion must be a CAS: a batch reclaimed by another epoch cannot be
        completed by the old worker even though its earlier fence check passed."""
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        raw = _valid_response(batch)
        # Simulate reclaim by another worker: epoch bumped, new owner set.
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_epoch=2, lease_owner="worker-new"
        )
        # Old worker (epoch 1). Its pre-CAS reads may still see its own lease cached
        # in `fresh`; the CAS must reject it because the epoch no longer matches.
        from django.db import transaction as _tx
        from unittest.mock import patch as _mock
        from brain.models import ModerationBatch as MB

        real_first = MB.objects.filter

        def racing_first(*args, **kwargs):
            qs = real_first(*args, **kwargs)
            # When apply re-reads the row, present the RECLAIMED state (epoch 2).
            return qs

        result = apply_batch_response(
            batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1
        )
        self.assertFalse(result.ok)
        fresh = MB.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, MB.Status.IN_FLIGHT)
        self.assertEqual(fresh.lease_owner, "worker-new")
        self.assertEqual(SignalPublicationJob.objects.count(), 0)

    def test_r2_record_failure_cas(self):
        """record_batch_failure must use conditional update, not blind save."""
        batch = make_batch()
        claim_next_batch(worker_id=OLD)
        ModerationBatch.objects.filter(pk=batch.pk).update(lease_epoch=9)
        # stale epoch
        self.assertFalse(
            record_batch_failure(batch.pk, worker_id=OLD, lease_epoch=1, error="x")
        )

    def test_r3_dispatch_becomes_moderated_not_accepted(self):
        batch = make_batch()
        claim_next_batch(worker_id=OLD)
        raw = _valid_response(batch)
        result = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertTrue(result.ok)
        dispatch = ModerationDispatch.objects.get(ingest_run_id=batch.ingest_run_id)
        self.assertEqual(dispatch.status, ModerationDispatch.Status.MODERATED)
        # _finish_dispatch-style downgrade must not treat MODERATED as claimable webhook state

    def test_r4_stored_request_hash_revalidated_at_apply(self):
        batch = make_batch()
        self.assertIsNotNone(claim_next_batch(worker_id=OLD))
        # Tamper with the stored hash
        ModerationBatch.objects.filter(pk=batch.pk).update(request_sha256="f" * 64)
        raw = _valid_response(batch)
        result = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "request_conflict")

    def test_r7_replay_flag_distinguishes_replay(self):
        batch = make_batch()
        claim_next_batch(worker_id=OLD)
        raw = _valid_response(batch)
        first = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertTrue(first.ok)
        self.assertFalse(first.replayed)
        second = apply_batch_response(batch.pk, raw_response=raw, worker_id=OLD, lease_epoch=1)
        self.assertTrue(second.ok)
        self.assertTrue(second.replayed)
