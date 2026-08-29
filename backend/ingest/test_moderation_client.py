"""Plan Task 14: Django service client — tests (RED until moderation_client.py exists).

Sends EXACT stored request bytes; token read from file (fail closed); bounded
timeouts; no redirects; strict response validation; typed outcomes.
"""
import json
from unittest import mock

from django.test import TestCase, override_settings

TOKEN = "svc-token-abcdef0123456789"
TOKEN_FILE = "/tmp/test-svc-token"


class ModerationClientTests(TestCase):
    def setUp(self):
        with open(TOKEN_FILE, "w") as fh:
            fh.write(TOKEN + "\n")

    def _body(self):
        return json.dumps({
            "environment": "prod",
            "schema_version": 1,
            "request_id": "req-00000042",
            "policy_version": "signal-desk-v1",
            "signals": [],
        }).encode()

    def test_sends_exact_stored_bytes(self):
        import requests as rq
        captured = {}

        def fake_post(url, data=None, headers=None, timeout=None, **kw):
            captured.update(url=url, data=data, headers=headers, timeout=timeout)
            resp = mock.Mock()
            resp.status_code = 200
            resp.json.return_value = {"request_id": "req-00000042", "decisions": []}
            resp.headers = {"Content-Type": "application/json"}
            return resp

        with override_settings(
            MODERATION_SERVICE_URL="http://moderation-service:8090",
            MODERATION_SERVICE_TOKEN_FILE=TOKEN_FILE,
        ):
            from ingest.moderation_client import send_classify_request
            with mock.patch("ingest.moderation_client.requests.post", fake_post):
                send_classify_request(self._body())
        self.assertEqual(captured["data"], self._body())
        self.assertEqual(captured["headers"]["Authorization"], f"Bearer {TOKEN}")

    def test_token_file_missing_fails_closed(self):
        with override_settings(
            MODERATION_SERVICE_URL="http://x:8090",
            MODERATION_SERVICE_TOKEN_FILE="/nonexistent-token",
        ):
            from ingest.moderation_client import send_classify_request, ClientError
            with self.assertRaises(ClientError) as ctx:
                send_classify_request(self._body())
            self.assertEqual(ctx.exception.error_code, "token_unavailable")

    def test_bounded_timeout(self):
        captured = {}

        def fake_post(url, **kw):
            captured["timeout"] = kw.get("timeout")
            resp = mock.Mock()
            resp.status_code = 200
            resp.json.return_value = {"request_id": "req-00000042", "decisions": []}
            resp.headers = {"Content-Type": "application/json"}
            return resp

        with override_settings(
            MODERATION_SERVICE_URL="http://x:8090",
            MODERATION_SERVICE_TOKEN_FILE=TOKEN_FILE,
        ):
            from ingest.moderation_client import send_classify_request
            with mock.patch("ingest.moderation_client.requests.post", fake_post):
                send_classify_request(self._body())
        self.assertEqual(captured["timeout"], (5, 95))

    def test_redirects_and_bad_content_type_rejected(self):
        def redirect_resp(*a, **kw):
            resp = mock.Mock()
            resp.status_code = 302
            resp.headers = {"Location": "http://evil/"}
            return resp

        def html_resp(*a, **kw):
            resp = mock.Mock()
            resp.status_code = 200
            resp.headers = {"Content-Type": "text/html"}
            return resp

        with override_settings(
            MODERATION_SERVICE_URL="http://x:8090",
            MODERATION_SERVICE_TOKEN_FILE=TOKEN_FILE,
        ):
            from ingest.moderation_client import send_classify_request, ClientError
            with mock.patch("ingest.moderation_client.requests.post", redirect_resp):
                with self.assertRaises(ClientError) as ctx:
                    send_classify_request(self._body())
                self.assertEqual(ctx.exception.error_code, "unexpected_redirect")
            with mock.patch("ingest.moderation_client.requests.post", html_resp):
                with self.assertRaises(ClientError) as ctx:
                    send_classify_request(self._body())
                self.assertEqual(ctx.exception.error_code, "bad_content_type")

    def test_outcome_labels(self):
        from ingest.moderation_client import label_from_status
        self.assertTrue(label_from_status(200).retryable is False)
        self.assertEqual(label_from_status(502).error_code, "model_output_invalid")
        self.assertTrue(label_from_status(503).retryable)
        self.assertTrue(label_from_status(429).retryable)
        self.assertFalse(label_from_status(400).retryable)