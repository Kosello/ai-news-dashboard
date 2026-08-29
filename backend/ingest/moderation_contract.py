"""Canonical moderation contract: deterministic serialization, strict parsing.

Shared by the Django worker and the private classifier service:
- canonical_json_bytes: byte-stable JSON (sort_keys, compact, UTF-8, no NaN/Inf)
- signal_snapshot / input_sha256: per-signal content binding
- parse_request: strict request validation (exact fields, bounds, duplicate-key rejection)
- parse_model_decisions: model output -> decisions bound to expected items
- parse_service_response: strict service response validation against the stored request
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

MAX_BATCH_ITEMS = 8
MAX_BODY_BYTES = 64 * 1024
MAX_TITLE = 500
MAX_TEXT = 4000
MAX_AUTHOR = 200
MAX_URL = 2048
MAX_REASON = 500
POLICY_VERSION = "signal-desk-v1"
SCHEMA_VERSION = 1
EXPECTED_ENVIRONMENT = "development"


class ContractError(ValueError):
    """Raised for any request/response contract violation."""


def _reject_constant(name: str):
    def _hook(value):
        raise ContractError(f"invalid JSON constant: {name}")
    return _hook


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise ContractError(f"duplicate JSON object key: {key}")
        seen[key] = value
    return seen


def canonical_json_bytes(value: Any) -> bytes:
    """Byte-stable canonical JSON: sorted keys, compact separators, UTF-8."""
    try:
        text = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except ValueError as exc:
        raise ContractError(str(exc)) from exc
    data = text.encode("utf-8")
    if len(data) > MAX_BODY_BYTES:
        raise ContractError("canonical body exceeds 64 KiB")
    return data


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def signal_snapshot(signal: Any) -> dict[str, Any]:
    """Bounded per-signal content snapshot used for hashing and prompting."""
    return {
        "id": int(signal.pk),
        "source": str(signal.get_source_display() if hasattr(signal, "get_source_display") else signal.source),
        "title": (signal.title or "")[:MAX_TITLE],
        "url": (signal.url or "")[:MAX_URL],
        "author": (signal.author or "")[:MAX_AUTHOR],
        "published_at": signal.published_at.isoformat() if signal.published_at else None,
        "text": (signal.text or "")[:MAX_TEXT],
        "ingest_run_id": signal.ingest_run_id,
    }


def input_sha256(snapshot: dict[str, Any]) -> str:
    """Content hash of one signal snapshot (excluding the id field binding)."""
    payload = {k: v for k, v in snapshot.items() if k not in ("id", "input_sha256")}
    return sha256_hex(canonical_json_bytes(payload))


def _check_bounded_str(value: Any, field: str, maximum: int, required: bool = False) -> None:
    if value is None:
        if required:
            raise ContractError(f"{field} is required")
        return
    if not isinstance(value, str):
        raise ContractError(f"{field} must be a string")
    if required and not value.strip():
        raise ContractError(f"{field} must not be empty")
    if len(value) > maximum:
        raise ContractError(f"{field} exceeds maximum length {maximum}")


def parse_request(raw: bytes) -> dict[str, Any]:
    """Parse and strictly validate one canonical request payload."""
    if not isinstance(raw, (bytes, bytearray)):
        raise ContractError("request must be bytes")
    if len(raw) > MAX_BODY_BYTES:
        raise ContractError("request body exceeds 64 KiB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError("request is not valid UTF-8") from exc
    try:
        value = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant("NaN/Infinity"),
        )
    except ContractError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ContractError(f"invalid request JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("request must be a JSON object")

    required = {"environment", "policy_version", "request_id", "schema_version", "signals"}
    unknown = set(value) - required
    if unknown:
        raise ContractError(f"unknown request fields: {sorted(unknown)}")
    missing = required - set(value)
    if missing:
        raise ContractError(f"missing request fields: {sorted(missing)}")
    if value["environment"] != EXPECTED_ENVIRONMENT:
        raise ContractError(f"environment must be {EXPECTED_ENVIRONMENT!r}")
    if value["policy_version"] != POLICY_VERSION:
        raise ContractError(f"policy_version must be {POLICY_VERSION!r}")
    if value["schema_version"] != SCHEMA_VERSION:
        raise ContractError(f"schema_version must be {SCHEMA_VERSION}")
    request_id = value["request_id"]
    if not isinstance(request_id, str) or not (8 <= len(request_id) <= 64):
        raise ContractError("request_id must be an 8-64 char string")

    signals = value["signals"]
    if not isinstance(signals, list) or not (1 <= len(signals) <= MAX_BATCH_ITEMS):
        raise ContractError(f"signals must be a list of 1-{MAX_BATCH_ITEMS} items")

    seen_ids = set()
    for item in signals:
        if not isinstance(item, dict):
            raise ContractError("each signal must be an object")
        allowed = {"id", "source", "title", "url", "author", "published_at", "text", "input_sha256", "ingest_run_id"}
        extra = set(item) - allowed
        if extra:
            raise ContractError(f"unknown signal fields: {sorted(extra)}")
        for field in ("id", "source", "title", "url", "input_sha256"):
            if field not in item:
                raise ContractError(f"signal missing required field: {field}")
        if not isinstance(item["id"], int) or isinstance(item["id"], bool) or item["id"] <= 0:
            raise ContractError("signal id must be a positive integer")
        if item["id"] in seen_ids:
            raise ContractError(f"duplicate signal id: {item['id']}")
        seen_ids.add(item["id"])
        _check_signal_fields(item)
    return value


def _check_signal_fields(item: dict[str, Any]) -> None:
    _check_bounded(item.get("source"), "source", 32, True)
    _check_bounded(item.get("title"), "title", MAX_TITLE, True)
    _check_bounded(item.get("url"), "url", MAX_URL, True)
    _check_bounded(item.get("author"), "author", MAX_AUTHOR)
    _check_bounded(item.get("text"), "text", MAX_TEXT)
    digest = item.get("input_sha256")
    if not isinstance(digest, str) or len(item.get("input_sha256", "")) != 64 \
            or any(c not in "0123456789abcdef" for c in item["input_sha256"]):
        raise ContractError("input_sha256 must be 64 lowercase hex chars")
    published = item.get("published_at")
    if published is not None and not isinstance(published, str):
        raise ContractError("published_at must be a string or null")
    run_id = item.get("ingest_run_id")
    if run_id is not None and not isinstance(run_id, int):
        raise ContractError("ingest_run_id must be an integer or null")


def _check_bounded(value: Any, field: str, maximum: int, required: bool = False) -> None:
    if value is None:
        if required:
            raise ContractError(f"{field} is required")
        return
    if not isinstance(value, str):
        raise ContractError(f"{field} must be a string")
    if required and not value.strip():
        raise ContractError(f"{field} must not be empty")
    if len(value) > maximum:
        raise ContractError(f"{field} exceeds maximum length {maximum}")


def parse_model_decisions(raw_text: str, expected_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate the model's decision list against the exact expected item set.

    Returns normalized [{id, decision, reason}] for every expected item or raises.
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ContractError("model output is empty")
    try:
        value = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ContractError(f"model output is not JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("model output must be an object")
    if set(value.keys()) != {"decisions"}:
        raise ContractError("model output must contain exactly key: decisions")
    decisions = value["decisions"]
    if not isinstance(decisions, list) or len(decisions) != len(expected_items):
        raise ContractError("decisions length must equal the requested item count")

    expected_ids = {item["id"] for item in expected_items}
    seen_ids = set()
    by_id: dict[int, dict[str, Any]] = {}
    for entry in decisions:
        if not isinstance(entry, dict):
            raise ContractError("each decision must be an object")
        if set(entry.keys()) != {"id", "decision", "reason"}:
            raise ContractError("decision keys must be exactly id, decision, reason")
        entry_id = entry["id"]
        if not isinstance(entry_id, int) or isinstance(entry_id, bool):
            raise ContractError("decision id must be an integer")
        if entry_id in seen_ids:
            raise ContractError(f"duplicate decision id: {entry_id}")
        seen_ids.add(entry_id)
        decision = str(entry["decision"]).strip().lower()
        if decision == "approve":
            decision = "approved"
        elif decision == "reject":
            decision = "rejected"
        if decision not in {"approved", "rejected"}:
            raise ContractError(f"invalid decision for id {entry_id}: {decision}")
        reason = entry["reason"]
        if reason is None or not isinstance(reason, str):
            raise ContractError(f"reason must be a string for id {entry_id}")
        if len(reason) > MAX_REASON:
            raise ContractError(f"reason exceeds {MAX_REASON} chars for id {entry_id}")
        by_id[entry_id] = {"id": entry_id, "decision": decision, "reason": reason.strip()[:MAX_REASON]}

    if seen_ids != expected_ids:
        raise ContractError("decisions must cover exactly the requested IDs")
    ordered = [by_id[item["id"]] for item in expected_items]
    return ordered


def parse_service_response(raw: bytes, expected_request: bytes, *,
                           expected_model: str = "deepseek-v4-flash:0731",
                           expected_provider: str = "ollama-cloud") -> dict[str, Any]:
    """Validate one service response against the exact stored request bytes."""
    if not isinstance(raw, (bytes, bytearray)):
        raise ContractError("response must be bytes")
    if len(raw) > MAX_BODY_BYTES:
        raise ContractError("response body exceeds 64 KiB")
    try:
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"invalid service response JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("service response must be an object")

    required = {
        "environment", "model", "policy_version", "provider", "request_id",
        "request_sha256", "schema_version", "tools_used", "decisions",
    }
    unknown = set(value) - required
    if unknown:
        raise ContractError(f"unknown response fields: {sorted(unknown)}")
    missing = required - set(value)
    if missing:
        raise ContractError(f"missing response fields: {sorted(missing)}")
    req = json.loads(expected_request.decode("utf-8"))
    if value["environment"] != req["environment"]:
        raise ContractError("response environment mismatch")
    if value["policy_version"] != req["policy_version"]:
        raise ContractError("response policy_version mismatch")
    if value["model"] != expected_model:
        raise ContractError("response model mismatch")
    if value["provider"] != expected_provider:
        raise ContractError("response provider mismatch")
    if value["request_id"] != req["request_id"]:
        raise ContractError("response request_id mismatch")
    if value["request_sha256"] != sha256_hex(expected_request):
        raise ContractError("response request_sha256 mismatch")
    if value["tools_used"] is not False:
        raise ContractError("tools_used must be false")

    expected_items = _request_items(expected_request)
    decisions = parse_model_decisions(json.dumps({"decisions": value["decisions"]}), expected_items)
    return {
        "decisions": decisions,
        "request_sha256": value["request_sha256"],
        "policy_version": value["policy_version"],
        "model": value["model"],
        "provider": value["provider"],
        "tools_used": value["tools_used"],
    }


def _request_items(request_bytes: bytes) -> list[dict[str, Any]]:
    return json.loads(request_bytes.decode("utf-8"))["signals"]