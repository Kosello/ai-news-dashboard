"""Task 5 TDD: canonical moderation contract tests (ingest.test_moderation_contract)."""

from django.test import TestCase

from ingest.moderation_contract import (
    MAX_BATCH_ITEMS,
    MAX_BODY_BYTES,
    ContractError,
    canonical_json_bytes,
    input_sha256,
    parse_model_decisions,
    parse_request,
    parse_service_response,
    sha256_hex,
)

MODEL = "deepseek-v4-flash:0731"
REQUEST_ID = "req-12345678"


def body(i):
    return {
        "source": "RSS",
        "title": f"Signal {i}",
        "url": f"https://example.com/item-{i}",
        "author": "someone",
        "published_at": "2026-08-29T00:00:00+00:00",
        "text": "excerpt text",
        "ingest_run_id": 5,
    }


def item(i, id_=None, env=None):
    b = body(i)
    it = {"id": (200 + i) if id_ is None else id_}
    it.update(b)
    it["input_sha256"] = sha256_hex(canonical_json_bytes(b))
    return it


def make_request(n=2, request_id=REQUEST_ID, environment="development", policy="signal-desk-v1", ids=None):
    signals = []
    for i in range(n):
        signals.append(item(i, id_=(None if ids is None else ids[i])))
    return {
        "environment": environment,
        "policy_version": policy,
        "request_id": request_id,
        "schema_version": 1,
        "signals": signals,
    }


def decisions_for(items):
    return [
        {"id": it["id"], "decision": "approve" if k % 2 == 0 else "reject", "reason": f"reason {k}"}
        for k, it in enumerate(items)
    ]


def service_payload(request_bytes, decisions, **overrides):
    req = request_bytes if isinstance(request_bytes, dict) else json_loads(request_bytes)
    payload = {
        "environment": "development",
        "model": MODEL,
        "policy_version": "signal-desk-v1",
        "provider": "ollama-cloud",
        "request_id": req["request_id"],
        "request_sha256": sha256_hex(canonical_json_bytes(req)),
        "schema_version": 1,
        "tools_used": False,
        "decisions": decisions,
    }
    payload.update(overrides)
    return payload


class CanonicalJsonTests(TestCase):
    def test_stable_sorted_compact(self):
        self.assertEqual(canonical_json_bytes({"b": 1, "a": 2}), b'{"a":2,"b":1}')

    def test_nan_infinity_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ContractError):
                canonical_json_bytes({"x": bad})

    def test_oversized_body_rejected(self):
        with self.assertRaises(ContractError):
            canonical_json_bytes({"s": "x" * (MAX_BODY_BYTES + 1)})


class ParseRequestTests(TestCase):
    def test_valid_round_trip_binds_hashes(self):
        raw = canonical_json_bytes(make_request())
        parsed = parse_request(raw)
        self.assertEqual(parsed["request_id"], REQUEST_ID)
        self.assertEqual(len(parsed["signals"]), 2)
        for sig in parsed["signals"]:
            self.assertEqual(sig["input_sha256"], input_sha256(sig))

    def test_duplicate_keys_rejected(self):
        with self.assertRaises(ContractError):
            parse_request(b'{"request_id":"a","request_id":"b"}')

    def test_unknown_field_rejected(self):
        req = make_request()
        req["extra"] = True
        with self.assertRaises(ContractError):
            parse_request(canonical_json_bytes(req))

    def test_missing_field_rejected(self):
        req = make_request(n=1)
        del req["policy_version"]
        with self.assertRaises(ContractError):
            parse_request(canonical_json_bytes(req))

    def test_nan_rejected(self):
        bad = b'{"request_id":"a","schema_version":1,"policy_version":"signal-desk-v1","environment":"development","signals":[],"bad":NaN}'
        with self.assertRaises(ContractError):
            parse_request(bad)

    def test_batch_size_bounds_rejected(self):
        with self.assertRaises(Exception):
            parse_request(canonical_json_bytes(make_request(n=0)))
        with self.assertRaises(Exception):
            parse_request(canonical_json_bytes(make_request(n=MAX_BATCH_ITEMS + 1)))

    def test_duplicate_ids_rejected(self):
        req = make_request(n=2)
        import json as _json
        parsed = _json.loads(canonical_json_bytes(req))
        parsed["signals"][1]["id"] = parsed["signals"][0]["id"]
        with self.assertRaises(Exception):
            parse_request(canonical_json_bytes(parsed))

    def test_wrong_environment_rejected(self):
        req = make_request(environment="production")
        with self.assertRaises(ContractError):
            parse_request(canonical_json_bytes(req))

    def test_wrong_policy_rejected(self):
        req = make_request(policy="bogus-v9")
        with self.assertRaises(ContractError):
            parse_request(canonical_json_bytes(req))


class ModelDecisionTests(TestCase):
    def test_exact_cover_normalized(self):
        req = make_request()
        items = req["signals"]
        raw = canonical_json_bytes({"decisions": [
            {"id": 200, "decision": "approve", "reason": "material"},
            {"id": 201, "decision": "reject", "reason": "low"},
        ]})
        import json as _json
        raw = _json.dumps(_json.loads(raw))
        decisions = parse_model_decisions(raw, items)
        self.assertEqual([d["id"] for d in decisions], [200, 201])
        self.assertEqual(decisions[0]["decision"], "approved")
        self.assertEqual(decisions[1]["decision"], "rejected")

    def test_missing_id_rejected(self):
        req = make_request()
        items = req["signals"]
        import json as _json
        raw = _json.dumps({"decisions": [{"id": 200, "decision": "approve", "reason": "r"}]})
        with self.assertRaises(ContractError):
            parse_model_decisions(raw, items)

    def test_extra_id_rejected(self):
        items = make_request()["signals"]
        import json as _json
        raw = _json.dumps({"decisions": [
            {"id": 200, "decision": "approve", "reason": "r"},
            {"id": 201, "decision": "approve", "reason": "r"},
            {"id": 999, "decision": "approve", "reason": "x"},
        ]})
        with self.assertRaises(ContractError):
            parse_model_decisions(raw, items)

    def test_duplicate_ids_rejected(self):
        items = make_request()["signals"]
        import json as _json
        raw = _json.dumps({"decisions": [
            {"id": 200, "decision": "approve", "reason": "r"},
            {"id": 200, "decision": "reject", "reason": "again"},
        ]})
        with self.assertRaises(ContractError):
            parse_model_decisions(raw, items)

    def test_invalid_decision_rejected(self):
        items = make_request(n=1)["signals"]
        import json as _json
        raw = _json.dumps({"decisions": [{"id": 200, "decision": "maybe", "reason": "r"}]})
        with self.assertRaises(ContractError):
            parse_model_decisions(raw, items)

    def test_oversized_reason_rejected(self):
        items = make_request(n=1)["signals"]
        import json as _json
        raw = _json.dumps({"decisions": [{"id": 200, "decision": "approve", "reason": "x" * 501}]})
        with self.assertRaises(ContractError):
            parse_model_decisions(raw, items)

    def test_non_json_rejected(self):
        items = make_request(n=1)["signals"]
        with self.assertRaises(ContractError):
            parse_model_decisions("looks fine to me, approve 200", items)


class ServiceResponseTests(TestCase):
    def test_valid_round_trip(self):
        req_bytes = canonical_json_bytes(make_request())
        items = json_loads(req_bytes)["signals"]
        payload = service_payload(req_bytes, decisions_for(items))
        parsed = parse_service_response(canonical_json_bytes(payload), req_bytes)
        self.assertEqual([d["id"] for d in parsed["decisions"]], [200, 201])
        self.assertEqual(parsed["model"], MODEL)
        self.assertFalse(parsed["tools_used"])

    def test_wrong_request_hash_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        payload = service_payload(req_bytes, decisions_for(json_loads(req_bytes)["signals"]))
        payload["request_sha256"] = "0" * 64
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)

    def test_wrong_model_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        payload = service_payload(req_bytes, decisions_for(json_loads(req_bytes)["signals"]), model="other:latest")
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)

    def test_wrong_environment_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        payload = service_payload(req_bytes, decisions_for(json_loads(req_bytes)["signals"]), environment="production")
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)

    def test_wrong_policy_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        payload = service_payload(req_bytes, decisions_for(json_loads(req_bytes)["signals"]), policy_version="bogus")
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)

    def test_tools_used_true_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        payload = service_payload(req_bytes, decisions_for(json_loads(req_bytes)["signals"]), tools_used=True)
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)

    def test_incomplete_decisions_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        partial = decisions_for(json_loads(req_bytes)["signals"])[:1]
        payload = service_payload(req_bytes, partial)
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)

    def test_unknown_field_rejected(self):
        req_bytes = canonical_json_bytes(make_request())
        payload = service_payload(req_bytes, decisions_for(json_loads(req_bytes)["signals"]))
        payload["surprise"] = 1
        with self.assertRaises(ContractError):
            parse_service_response(canonical_json_bytes(payload), req_bytes)


class InputHashTests(TestCase):
    def test_hash_excludes_id_binds_content(self):
        a = {"id": 1, "source": "RSS", "title": "A", "url": "https://e.com/1",
             "author": "", "published_at": None, "text": "one", "ingest_run_id": None}
        other = dict(a)
        other["id"] = 999
        self.assertEqual(input_sha256(a), input_sha256(other))
        changed = dict(a)
        changed["text"] = "changed"
        self.assertNotEqual(input_sha256(a), input_sha256(changed))


def json_loads(raw):
    import json
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)