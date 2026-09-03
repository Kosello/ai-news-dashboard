
"""Spotted-field contract tests: the moderation contract accepts an optional
'spotted' boolean on each signal so the isolated service can apply the
permissive rubric only to user-triggered hunt results.
"""
from django.test import TestCase

from ingest.moderation_contract import (
    ContractError,
    canonical_json_bytes,
    parse_request,
    sha256_hex,
)


def _item(i, spotted=None):
    b = {
        "source": "RSS",
        "title": f"Signal {i}",
        "url": f"https://example.com/item-{i}",
        "author": "someone",
        "published_at": "2026-08-29T00:00:00+00:00",
        "text": "excerpt text",
        "ingest_run_id": 5,
    }
    it = {"id": 200 + i}
    it.update(b)
    if spotted is not None:
        it["spotted"] = spotted
    it["input_sha256"] = sha256_hex(canonical_json_bytes(b))
    return it


def _request(items):
    return {
        "environment": "development",
        "policy_version": "signal-desk-v1",
        "request_id": "req-12345678",
        "schema_version": 1,
        "signals": items,
    }


class SpottedContractTests(TestCase):
    def test_spotted_true_accepted(self):
        req = _request([_item(0, spotted=True)])
        parsed = parse_request(canonical_json_bytes(req))
        self.assertTrue(parsed["signals"][0]["spotted"])

    def test_spotted_false_accepted(self):
        req = _request([_item(0, spotted=False)])
        parsed = parse_request(canonical_json_bytes(req))
        self.assertFalse(parsed["signals"][0]["spotted"])

    def test_spotted_omitted_defaults_absent(self):
        req = _request([_item(0)])
        parsed = parse_request(canonical_json_bytes(req))
        self.assertNotIn("spotted", parsed["signals"][0])

    def test_spotted_non_bool_rejected(self):
        req = _request([_item(0, spotted="yes")])
        with self.assertRaises(ContractError):
            parse_request(canonical_json_bytes(req))
