"""Plan Task 13: private classifier HTTP service — tests (RED first).

moderation_service.py: stdlib http.server based single-purpose service.
- GET /healthz: local metadata only (status ok, model, policy version)
- POST /v1/classify: sole inference endpoint; bearer token via
  hmac.compare_digest; body must be exact canonical batch JSON.
"""
import json
from unittest import mock

from django.test import TestCase, override_settings

TOKEN = "test-service-token-0123456789abcdef"


def _sig(i):
    return {
        "id": i + 1,
        "source": "rss",
        "title": f"t{i}",
        "url": f"https://example.com/{i}",
        "author": None,
        "published_at": "2026-08-29T12:00:00Z",
        "text": f"body {i}",
        "input_sha256": (f"{i}" * 63 + "a"),
        "ingest_run_id": None,
    }


class ServiceTests(TestCase):
    def setUp(self):
        from django.test import override_settings as _os
        # enable the service token for all tests in this class
        self._ctx = override_settings(MODERATION_SERVICE_TOKEN=TOKEN)
        self._ctx.enable()
        self.addCleanup(self._ctx.disable)

    def _post(self, path="/v1/classify", body=None, token=TOKEN,
              headers=None, method="POST", ctype="application/json"):
        from ingest.moderation_service import ServiceError, handle_error_response, handle_request
        hdrs = {"Content-Type": ctype, "Content-Length": str(len(body or b""))}
        if token is not None:
            hdrs["Authorization"] = f"Bearer {token}"
        if headers:
            hdrs.update(headers)
        try:
            return handle_request(method, path, hdrs, body or b"")
        except ServiceError as exc:
            return handle_error_response(exc)

    def _valid_body(self, n=2):
        from ingest.moderation_contract import EXPECTED_ENVIRONMENT, SCHEMA_VERSION
        return json.dumps({
            "environment": EXPECTED_ENVIRONMENT,
            "schema_version": SCHEMA_VERSION,
            "request_id": "req-12345678",
            "policy_version": "signal-desk-v1",
            "signals": [_sig(i) for i in range(n)],
        }).encode()

    def test_missing_or_wrong_token_401(self):
        r = self._post(token=None, body=self._valid_body())
        self.assertEqual(r["status"], 401)
        r = self._post(token="wrong-token", body=self._valid_body())
        self.assertEqual(r["status"], 401)
        # error body is copyable JSON with stable code, no secrets
        self.assertEqual(json.loads(r["body"])["error_code"], "unauthorized")

    def test_wrong_method_path_ctype_bounded_4xx(self):
        self.assertEqual(self._post(method="GET")["status"], 405)
        self.assertEqual(self._post(path="/v1/other", body=self._valid_body())["status"], 404)
        self.assertEqual(
            self._post(body=self._valid_body(), ctype="text/plain")["status"], 415
        )

    def test_oversized_and_malformed_rejected_before_provider(self):
        big = b"x" * (settings_max_body() + 1) if (settings_max_body := lambda: 70000) else b""
        r = self._post(body=big)
        self.assertEqual(r["status"], 413)
        # malformed JSON
        r = self._post(body=b"{not json")
        self.assertEqual(r["status"], 400)
        # duplicate JSON keys (parse_hook rejects)
        dup = b'{"request_id":"a","request_id":"b","policy_version":"signal-desk-v1","model":"deepseek-v4-flash:0731","signals":[]}'
        r = self._post(body=dup)
        self.assertEqual(r["status"], 400)

    def test_valid_request_single_provider_call(self):
        calls = []
        body = self._valid_body()

        def fake_classify(signals, request_id=""):
            calls.append((request_id, len(signals)))
            return [
                {"id": s["id"], "decision": "approve", "reason": "ok"}
                for s in signals
            ]

        with mock.patch("ingest.moderation_service.classify_signals", fake_classify):
            r = self._post(body=body)
        self.assertEqual(r["status"], 200)
        self.assertEqual(len(calls), 1)
        out = json.loads(r["body"])
        self.assertEqual(len(out["decisions"]), 2)
        self.assertEqual(out["request_id"], "req-12345678")
        self.assertEqual(out["environment"], "development")
        self.assertEqual(out["schema_version"], 1)
        self.assertEqual(out["provider"], "ollama-cloud")
        self.assertEqual(out["tools_used"], False)
        from ingest.moderation_contract import sha256_hex
        self.assertEqual(out["request_sha256"], sha256_hex(body))

    def test_invalid_model_result_502_no_pass_through(self):
        with mock.patch(
            "ingest.moderation_service.classify_signals",
            mock.Mock(side_effect=RuntimeError("unexpected model text")),
        ):
            r = self._post(body=self._valid_body())
        self.assertEqual(r["status"], 502)
        self.assertEqual(json.loads(r["body"])["error_code"], "model_output_invalid")

    def test_typed_upstream_error_is_preserved_without_secret_detail(self):
        class FakeUpstreamError(Exception):
            error_code = "provider_rate_limited"
            detail = "status=429"

        with mock.patch(
            "ingest.moderation_service.classify_signals",
            mock.Mock(side_effect=FakeUpstreamError()),
        ):
            r = self._post(body=self._valid_body())
        self.assertEqual(r["status"], 502)
        body = json.loads(r["body"])
        self.assertEqual(body["error_code"], "provider_rate_limited")
        self.assertEqual(body["detail"], "status=429")

    def test_healthz_local_metadata_only(self):
        r = self._post(method="GET", path="/healthz", token=None, body=b"")
        self.assertEqual(r["status"], 200)
        out = json.loads(r["body"])
        self.assertEqual(out["status"], "ok")
        self.assertIn("model", out)
        self.assertNotIn("key", json.dumps(out).lower())

    def test_token_compare_uses_constant_time(self):
        # structural check: hmac.compare_digest referenced in module
        import inspect
        from ingest import moderation_service as ms
        src = inspect.getsource(ms)
        self.assertIn("compare_digest", src)
        self.assertNotIn("INSECURE_NO_AUTH", src)