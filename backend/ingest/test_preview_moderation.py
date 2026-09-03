"""Task 18: read-only moderation shadow preview (plan; amendment m2)."""
import hashlib
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from brain.models import IngestRun, ModerationBatch, Signal


def make_signal(url, i, run=None):
    return Signal.objects.create(
        source=Signal.SourceKind.RSS,
        url=url,
        title=f"Signal {url}",
        text="excerpt text",
        content_hash=hashlib.sha256(url.encode()).hexdigest(),
        published_at=timezone.now(),
        ingest_run=run,
        moderation=Signal.Moderation.PENDING,
    )


class PreviewGuardTests(TestCase):
    def _sig(self, i=0):
        return make_signal(f"http://x/{i}", i)

    def test_requires_environment_flag(self):
        s = self._sig()
        with self.assertRaises(Exception):
            call_command("preview_moderation_batch", str(s.pk))

    def test_refuses_more_than_eight(self):
        ids = [str(self._sig(i).pk) for i in range(9)]
        out = StringIO()
        with self.assertRaises(Exception):
            call_command("preview_moderation_batch", *ids, environment="development", stdout=out)

    def test_unknown_signal_id_refuses(self):
        with self.assertRaises(Exception):
            call_command("preview_moderation_batch", "999999", environment="development")

    def test_non_pending_signal_refuses(self):
        s = self._sig()
        s.moderation = Signal.Moderation.APPROVED
        s.save(update_fields=["moderation"])
        with self.assertRaises(Exception):
            call_command("preview_moderation_batch", str(s.pk), environment="development")


class PreviewNoWriteTests(TestCase):
    def test_counts_and_rows_unchanged_after_preview(self):
        run = IngestRun.objects.create(status=IngestRun.Status.DONE)
        sigs = [make_signal(f"http://p/{i}", i, run=run) for i in range(2)]
        signals_before = list(Signal.objects.values_list("pk", "moderation"))
        batches_before = ModerationBatch.objects.count()

        with mock.patch(
            "ingest.moderation_client.send_classify_request",
            return_value={
                "policy_version": "signal-desk-v1",
                "model": "deepseek-v4-flash:0731",
                "request_id": "req_test",
                "decisions": [
                    {"id": sigs[0].pk, "decision": "approve", "reason": "ok"},
                    {"id": sigs[1].pk, "decision": "reject", "reason": "spam"},
                ],
            },
        ) as fake_send:
            out = StringIO()
            call_command(
                "preview_moderation_batch",
                *[str(s.pk) for s in sigs],
                environment="development",
                stdout=out,
            )

        self.assertEqual(list(Signal.objects.values_list("pk", "moderation")), signals_before)
        self.assertEqual(ModerationBatch.objects.count(), batches_before)

        rendered = out.getvalue()
        self.assertIn("request_sha256", rendered)
        self.assertIn("approve", rendered)
        self.assertIn("reject", rendered)
        # exactly one provider POST, bytes == canonical of printed hash
        self.assertEqual(fake_send.call_count, 1)

    def test_reported_sha_matches_request_bytes(self):
        s = make_signal("http://sha/0", 0)
        captured = {}

        def fake_post(request_bytes):
            captured["b"] = request_bytes
            return {
                "policy_version": "signal-desk-v1",
                "model": "deepseek-v4-flash:0731",
                "request_id": "req_x",
                "decisions": [{"id": s.pk, "decision": "approve", "reason": "ok"}],
            }

        with mock.patch("ingest.moderation_client.send_classify_request", side_effect=fake_post):
            out = StringIO()
            call_command("preview_moderation_batch", str(s.pk), environment="development", stdout=out)
        import re
        m = re.search(r"request_sha256:\s*([0-9a-f]{64})", out.getvalue())
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), hashlib.sha256(captured["b"]).hexdigest())
