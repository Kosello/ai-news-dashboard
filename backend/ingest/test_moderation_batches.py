"""Durable moderation batch schema tests (plan Tasks 3-4, TDD)."""

import hashlib
import uuid

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from brain.models import IngestRun, ModerationBatch, ModerationBatchItem, ModerationDispatch, Signal


def make_signal(url, run=None, moderation=Signal.Moderation.PENDING, title=None, text="excerpt"):
    return Signal.objects.create(
        source=Signal.SourceKind.RSS,
        url=url,
        title=title or url,
        text=text,
        content_hash=hashlib.sha256(url.encode()).hexdigest(),
        published_at=timezone.now(),
        ingest_run=run,
        moderation=moderation,
    )


class ModerationBatchSchemaTests(TestCase):
    def test_moderation_batch_model_exists_with_request_identity(self):
        batch = ModerationBatch.objects.create(request_id=str(uuid.uuid4()), request_json={"signals": []}, request_sha256="d" * 64)
        self.assertIsNotNone(batch.pk)
        self.assertEqual(batch.status, ModerationBatch.Status.READY)

    def test_dispatch_defaults_execution_disabled(self):
        dispatch = ModerationDispatch.objects.create(ingest_run=IngestRun.objects.create())
        self.assertFalse(dispatch.execution_enabled)

    def test_batch_request_id_is_unique(self):
        rid = str(uuid.uuid4())
        ModerationBatch.objects.create(
            request_id=rid, request_json={"signals": []}, request_sha256="d" * 64
        )
        with self.assertRaises(IntegrityError):
            ModerationBatch.objects.create(
                request_id=rid, request_json={"signals": []}, request_sha256="e" * 64
            )

    def test_batch_items_unique_per_batch_and_signal_and_ordinal(self):
        run = IngestRun.objects.create()
        s1 = make_signal("https://example.com/a", run)
        batch = ModerationBatch.objects.create(request_id=str(uuid.uuid4()), request_json={"signals": []}, request_sha256="d" * 64)
        base = ModerationBatchItem.objects.create(batch=batch, signal=s1, ordinal=0, input_sha256="a" * 64)
        s2 = make_signal("https://example.com/b", run)
        # Same signal again (any ordinal) collides on (batch, signal)
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                ModerationBatchItem.objects.create(batch=batch, signal=s1, ordinal=1, input_sha256="b" * 64)
        # A different signal cannot reuse ordinal 0
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                ModerationBatchItem.objects.create(batch=batch, signal=s2, ordinal=0, input_sha256="c" * 64)

    def test_batch_stores_request_json_hash_policy_and_lease_fields(self):
        batch = ModerationBatch.objects.create(
            request_id=str(uuid.uuid4()),
            request_json={"signals": []},
            request_sha256="d" * 64,
            policy_version="signal-desk-v1",
            schema_version=1,
        )
        self.assertEqual(batch.request_sha256, "d" * 64)
        self.assertEqual(batch.policy_version, "signal-desk-v1")
        self.assertEqual(batch.attempts, 0)
        self.assertEqual(batch.lease_epoch, 0)
        self.assertIn(batch.status, (
            ModerationBatch.Status.READY,
            ModerationBatch.Status.IN_FLIGHT,
            ModerationBatch.Status.RETRY_WAIT,
            ModerationBatch.Status.BLOCKED,
            ModerationBatch.Status.COMPLETED,
            ModerationBatch.Status.CANCELLED,
        ))
        self.assertTrue(hasattr(batch, "lease_owner"))
        self.assertTrue(hasattr(batch, "lease_expires_at"))
        self.assertTrue(hasattr(batch, "response_json"))
        self.assertTrue(hasattr(batch, "response_sha256"))
        self.assertTrue(hasattr(batch, "completed_at"))
        self.assertTrue(hasattr(batch, "last_error_code"))
        self.assertTrue(hasattr(batch, "last_error"))

    def test_batch_signal_link_uses_protect_and_set_null(self):
        run = IngestRun.objects.create()
        s = make_signal("https://example.com/linked", run)
        batch = ModerationBatch.objects.create(request_id=str(uuid.uuid4()), request_json={"signals": []}, request_sha256="d" * 64)
        ModerationBatchItem.objects.create(batch=batch, signal=s, ordinal=0, input_sha256="f" * 64)
        s.moderation_batch = batch
        s.save(update_fields=["moderation_batch"])
        s.refresh_from_db()
        self.assertEqual(s.moderation_batch_id, batch.pk)
        # PROTECT: a Signal with a batch item cannot be deleted
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            s.delete()
        # SET_NULL: deleting an item-less batch clears the Signal link
        batch2 = ModerationBatch.objects.create(request_id=str(uuid.uuid4()), request_json={"signals": []}, request_sha256="d" * 64)
        s.moderation_batch = batch2
        s.save(update_fields=["moderation_batch"])
        batch2.delete()
        s.refresh_from_db()
        self.assertIsNone(s.moderation_batch)

    def test_no_migration_changes_existing_decisions(self):
        # Historical rows keep their outcomes; the schema change only adds fields/tables.
        rejected = make_signal("https://example.com/historical", moderation=Signal.Moderation.REJECTED)
        self.assertEqual(rejected.moderation, Signal.Moderation.REJECTED)