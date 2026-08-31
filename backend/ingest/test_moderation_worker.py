"""Plan Task 15: dedicated moderation worker — tests (RED until moderation_worker.py)."""
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from brain.models import (
    IngestRun,
    ModerationBatch,
    ModerationDispatch,
    Signal,
    SignalPublicationJob,
)

from ingest.moderation_batches import create_next_batch


OLD = "worker-old"


class WorkerTests(TestCase):
    def _mk_run(self, n=2):
        run = IngestRun.objects.create()
        d = ModerationDispatch.objects.create(ingest_run=run, execution_enabled=True)
        for i in range(n):
            Signal.objects.create(
                source="rss",
                url=f"https://example.com/w{run.pk}-{i}",
                title=f"t{i}",
                text="t",
                content_hash="h" * 64,
                published_at=timezone.now(),
                ingest_run=run,
            )
        return run, d

    def _ok_response(self, batch):
        from ingest.moderation_contract import canonical_json_bytes
        req = json.loads(canonical_json_bytes(batch.request_json))
        return json.dumps({
            "request_id": req["request_id"],
            "policy_version": req["policy_version"],
            "environment": req["environment"],
            "tools_used": False,
            "decisions": [
                {"id": s["id"], "decision": "approve", "reason": "ok"}
                for s in req["signals"]
            ],
        }).encode()

    def test_disabled_worker_claims_nothing(self):
        run = self._mk_run()
        from ingest.moderation_batches import create_next_batch
        # a batch exists but the worker is disabled
        run, d = self._mk_run()
        b = create_next_batch(d.pk)
        self.assertIsNotNone(b)
        with override_settings(MODERATION_WORKER_ENABLED=False):
            from ingest.moderation_worker import process_one_batch
            self.assertFalse(process_one_batch())
        fresh = ModerationBatch.objects.get(pk=b.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.READY)

    def test_claim_http_apply_cycle(self):
        from ingest.moderation_client import Outcome
        run, d = self._mk_run()
        from ingest.moderation_batches import create_next_batch
        batch = create_next_batch(d.pk)
        self.assertIsNotNone(batch)
        raw = self._ok_response(batch)

        sent = {}

        # Build a fully contract-shaped service response bound to the request.
        from ingest.moderation_contract import (
            canonical_json_bytes, sha256_hex, parse_request,
        )
        req_view = parse_request(canonical_json_bytes(
            ModerationBatch.objects.get(pk=batch.pk).request_json
        ))
        service_payload = {
            "environment": req_view["environment"],
            "model": "deepseek-v4-flash:0731",
            "policy_version": req_view["policy_version"],
            "provider": "ollama-cloud",
            "request_id": req_view["request_id"],
            "request_sha256": sha256_hex(canonical_json_bytes(
                ModerationBatch.objects.get(pk=batch.pk).request_json
            )),
            "schema_version": req_view["schema_version"],
            "tools_used": False,
            "decisions": [
                {"id": s["id"], "decision": "approve", "reason": "ok"}
                for s in req_view["signals"]
            ],
        }

        def fake_send(request_bytes):
            sent["bytes"] = request_bytes
            out = dict(service_payload)
            out["_status"] = 200
            return out

        with override_settings(MODERATION_WORKER_ENABLED=True):
            from ingest.moderation_worker import process_one_batch
            with mock.patch("ingest.moderation_worker.send_classify_request", fake_send):
                with mock.patch(
                    "ingest.moderation_worker.label_from_status",
                    mock.Mock(return_value=Outcome(
                        ok=True, retryable=False,
                        response_json=dict(decisions=json.loads(raw)["decisions"],
                                           request_id=json.loads(raw)["request_id"]),
                    )),
                ):
                    self.assertTrue(process_one_batch())
        self.assertIn("bytes", sent)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.COMPLETED)
        # signals approved -> publication jobs queued
        self.assertEqual(SignalPublicationJob.objects.count(), 2)

    def test_crash_before_http_leaves_reclaimable(self):
        run, d = self._mk_run()
        from ingest.moderation_batches import create_next_batch, claim_next_batch
        batch = create_next_batch(d.pk)
        with override_settings(MODERATION_WORKER_ENABLED=True):
            from ingest.moderation_worker import process_one_batch
            with mock.patch(
                "ingest.moderation_worker.send_classify_request",
                mock.Mock(side_effect=KeyboardInterrupt("simulated crash")),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    process_one_batch()
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        # after crash the lease is still recorded; batch remains IN_FLIGHT until
        # lease expiry makes it claimable again by epoch bump
        self.assertEqual(fresh.status, ModerationBatch.Status.IN_FLIGHT)
        # simulate expiry -> claimable again
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        again = claim_next_batch(worker_id="worker-b")
        self.assertIsNotNone(again)
        self.assertEqual(again.lease_epoch, fresh.lease_epoch + 1)

    def test_runless_catchup_batch_is_claimed_before_http(self):
        from ingest.moderation_client import Outcome
        from ingest.moderation_contract import sha256_hex

        for i in range(2):
            Signal.objects.create(
                source="rss",
                url=f"https://example.com/catchup-{i}",
                title=f"catchup-{i}",
                text="t",
                content_hash=(str(i) * 64),
                published_at=timezone.now(),
            )

        sent = {}

        def fake_send(request_bytes):
            request = json.loads(request_bytes)
            sent["request"] = request
            response = {
                "environment": request["environment"],
                "model": "deepseek-v4-flash:0731",
                "policy_version": request["policy_version"],
                "provider": "ollama-cloud",
                "request_id": request["request_id"],
                "request_sha256": sha256_hex(request_bytes),
                "schema_version": request["schema_version"],
                "tools_used": False,
                "decisions": [
                    {"id": signal["id"], "decision": "approve", "reason": "ok"}
                    for signal in request["signals"]
                ],
            }
            response["_status"] = 200
            return response

        with override_settings(
            MODERATION_WORKER_ENABLED=True,
            MODERATION_WRITES_ENABLED=True,
        ):
            from ingest.moderation_worker import process_one_batch

            with mock.patch("ingest.moderation_worker.send_classify_request", fake_send):
                with mock.patch(
                    "ingest.moderation_worker.label_from_status",
                    mock.Mock(return_value=Outcome(ok=True, retryable=False, response_json={})),
                ):
                    self.assertTrue(process_one_batch())

        self.assertIn("request", sent)
        batch = ModerationBatch.objects.get(
            coordination=ModerationBatch.CoordinationKind.CATCHUP,
        )
        self.assertEqual(batch.status, ModerationBatch.Status.COMPLETED)
        self.assertEqual(SignalPublicationJob.objects.count(), 2)

    def test_stale_apply_after_expiry_has_no_effect(self):
        from ingest.moderation_client import Outcome
        run, d = self._mk_run()
        from ingest.moderation_batches import (
            apply_batch_response,
            claim_next_batch,
            create_next_batch,
        )
        batch = create_next_batch(d.pk)
        raw = self._ok_response(batch)
        claim = claim_next_batch(worker_id=OLD)
        # lease expires, another worker reclaims with a bumped epoch
        ModerationBatch.objects.filter(pk=batch.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        claim2 = claim_next_batch(worker_id="worker-b")
        self.assertIsNotNone(claim2)
        # the OLD worker finally applies: must be rejected
        with override_settings(MODERATION_WRITES_ENABLED=True):
            res = apply_batch_response(
                batch.pk, raw_response=raw, worker_id=OLD,
                lease_epoch=claim.lease_epoch,
            )
        self.assertFalse(res.ok)
        fresh = ModerationBatch.objects.get(pk=batch.pk)
        self.assertEqual(fresh.status, ModerationBatch.Status.IN_FLIGHT)
        self.assertEqual(fresh.lease_owner, "worker-b")

    def test_publication_worker_does_not_import_moderation_webhook(self):
        import inspect
        import ingest.content_worker as cw
        src = inspect.getsource(cw)
        self.assertNotIn("moderation_webhook", src)
        import ingest.moderation_worker as mw
        self.assertNotIn("moderation_webhook", inspect.getsource(mw))

    def test_heartbeat_written_and_staleness_detectable(self):
        import os
        import tempfile
        from ingest.moderation_worker import write_heartbeat, heartbeat_is_stale
        with tempfile.TemporaryDirectory() as tmp:
            hb = os.path.join(tmp, "hb")
            self.assertFalse(os.path.exists(hb))
            write_heartbeat(hb)
            self.assertTrue(os.path.exists(hb))
            self.assertFalse(heartbeat_is_stale(hb, max_age_seconds=60))
            # future-dated mtime far in the past -> stale
            old = timezone.now() - timedelta(seconds=600)
            os.utime(hb, (old.timestamp(), old.timestamp()))
            self.assertTrue(heartbeat_is_stale(hb, max_age_seconds=60))
            self.assertTrue(heartbeat_is_stale("/nonexistent/hb", max_age_seconds=60))

class WorkerLockResilienceTests(TestCase):
    """SQLite-lock resilience: claim lock swallowed; apply lock parks via ladder."""

    def _mk_run(self, n=2):
        run = IngestRun.objects.create()
        d = ModerationDispatch.objects.create(ingest_run=run, execution_enabled=True)
        for i in range(n):
            Signal.objects.create(
                source="rss",
                url=f"https://example.com/w{run.pk}-{i}",
                title=f"t{i}",
                text="t",
                content_hash="h" * 64,
                published_at=timezone.now(),
                ingest_run=run,
            )
        return run, d

    def _claim(self, batch):
        from ingest.moderation_batches import claim_next_batch
        return claim_next_batch(worker_id="worker-test")

    def _ok_response(self, batch):
        import json
        from ingest.moderation_contract import canonical_json_bytes
        req = json.loads(canonical_json_bytes(batch.request_json))
        return {
            "request_id": req["request_id"],
            "policy_version": req["policy_version"],
            "environment": req["environment"],
            "tools_used": False,
            "decisions": [
                {"id": s["id"], "decision": "approve", "reason": "ok"}
                for s in req["signals"]
            ],
            "_status": 200,
        }

    @override_settings(MODERATION_WORKER_ENABLED=True)
    def test_claim_lock_is_swallowed_and_poll_continues(self):
        from django.db.utils import OperationalError
        from ingest.moderation_worker import process_one_batch
        with mock.patch(
            "ingest.moderation_worker.claim_next_batch",
            side_effect=OperationalError("database is locked"),
        ):
            self.assertFalse(process_one_batch())

    @override_settings(MODERATION_WORKER_ENABLED=True)
    def test_apply_lock_parks_batch_for_retry_via_ladder(self):
        from django.db.utils import OperationalError
        from ingest.moderation_worker import process_one_batch
        run, dispatch = self._mk_run(n=1)
        batch = create_next_batch(dispatch.pk)
        self.assertEqual(batch.status, ModerationBatch.Status.READY)
        with mock.patch(
            "ingest.moderation_worker._worker_id",
            return_value="worker-test",
        ), mock.patch(
            "ingest.moderation_worker.claim_next_batch",
            return_value=self._claim(batch),
        ), mock.patch(
            "ingest.moderation_worker.send_classify_request",
            return_value=self._ok_response(batch),
        ), mock.patch(
            "ingest.moderation_worker.apply_batch_response",
            side_effect=OperationalError("database is locked"),
        ):
            self.assertFalse(process_one_batch())
        batch.refresh_from_db()
        self.assertEqual(batch.status, ModerationBatch.Status.RETRY_WAIT)
        self.assertIsNotNone(batch.next_attempt_at)
        self.assertEqual(batch.last_error_code, "DATABASE_LOCKED")
        self.assertEqual(batch.lease_owner, "")
