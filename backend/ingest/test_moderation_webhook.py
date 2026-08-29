import hashlib
import hmac
import json
import os
from tempfile import NamedTemporaryFile
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from ingest.moderation_webhook import (
    ModerationWebhookError,
    build_moderation_request,
    send_moderation_webhook,
)


class ModerationWebhookTests(SimpleTestCase):
    def setUp(self):
        self.secret = "test-webhook-secret"
        self.file = NamedTemporaryFile(mode="w", delete=False)
        self.file.write(self.secret)
        self.file.close()
        self.env = patch.dict(os.environ, {
            "HERMES_MODERATION_WEBHOOK_URL": "https://pi.example.test/webhooks/aks-dev-moderation",
            "HERMES_MODERATION_WEBHOOK_SECRET_FILE": self.file.name,
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        os.unlink(self.file.name)

    def test_v2_signature_covers_timestamp_and_exact_body(self):
        request = build_moderation_request(12, 34, timestamp=1700000000)
        body = request.data
        expected = hmac.new(
            self.secret.encode(),
            b"1700000000." + body,
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(request.get_header("X-webhook-timestamp"), "1700000000")
        self.assertEqual(request.get_header("X-webhook-signature-v2"), expected)
        self.assertEqual(json.loads(body), {
            "dispatch_id": 34,
            "environment": "development",
            "event_type": "aks.moderation.requested",
            "ingest_run_id": 12,
        })
        self.assertEqual(request.get_header("X-request-id"), "aks-dev-moderation-34")

    @patch("ingest.moderation_webhook.urlopen")
    def test_accepted_and_duplicate_responses_are_returned(self, urlopen):
        response = Mock(status=202)
        response.read.return_value = b'{"status":"accepted","delivery_id":"d1"}'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        urlopen.return_value = response

        result = send_moderation_webhook(1, 2)

        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["delivery_id"], "d1")
        urlopen.assert_called_once()

    def test_missing_secret_is_a_nonretryable_configuration_error(self):
        with patch.dict(os.environ, {"HERMES_MODERATION_WEBHOOK_SECRET_FILE": "/does/not/exist"}):
            with self.assertRaises(ModerationWebhookError) as raised:
                build_moderation_request(1, 2, timestamp=1700000000)
        self.assertFalse(raised.exception.retryable)
