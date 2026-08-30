"""Shadow-preview moderation decisions without any database writes."""
import json

from django.core.management.base import BaseCommand, CommandError

from brain.models import Signal
from ingest.moderation_batches import _signal_entry
from ingest.moderation_contract import canonical_json_bytes, sha256_hex


MAX_PREVIEW_ITEMS = 8


class Command(BaseCommand):
    help = (
        "Read-only moderation preview: build the canonical request for the given "
        "pending Signals, call the classifier, and print decisions. Writes nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument("signal_ids", nargs="+", type=str)
        parser.add_argument("--environment", required=True, choices=["development"])
        parser.add_argument("--policy-version", default="signal-desk-v1")

    def handle(self, *args, **opts):
        import uuid

        from ingest.moderation_client import send_classify_request

        raw_ids = opts["signal_ids"]
        if len(raw_ids) > MAX_PREVIEW_ITEMS:
            raise CommandError(f"preview limited to {MAX_PREVIEW_ITEMS} signals per run")
        try:
            ids = [int(x) for x in raw_ids]
        except ValueError as exc:
            raise CommandError(f"signal ids must be integers: {exc}") from exc
        if len(set(ids)) != len(ids):
            raise CommandError("duplicate signal ids")

        signals = Signal.objects.filter(pk__in=ids, moderation=Signal.Moderation.PENDING)
        found = {s.pk for s in signals}
        missing = [i for i in ids if i not in found]
        if missing:
            raise CommandError(f"unknown or non-pending signal ids: {missing}")

        entries = [_signal_entry(s) for s in sorted(signals, key=lambda x: ids.index(x.pk))]
        payload = {
            "environment": "development",
            "policy_version": opts["policy_version"],
            "request_id": uuid.uuid4().hex,
            "schema_version": 1,
            "signals": entries,
        }
        request_bytes = canonical_json_bytes(payload)
        request_sha = sha256_hex(request_bytes)

        result = send_classify_request(request_bytes)
        decisions = {d.get("id"): d for d in (result.get("decisions") or [])}

        self.stdout.write(f"request_sha256: {request_sha}")
        self.stdout.write(f"request_id:     {payload['request_id']}")
        self.stdout.write(f"model:          {result.get('model', '')}")
        self.stdout.write(f"policy_version: {result.get('policy_version', '')}")
        self.stdout.write("")
        for sid in ids:
            d = decisions.get(sid)
            if d is None:
                self.stdout.write(f"signal {sid}: NO DECISION RETURNED")
                continue
            self.stdout.write(
                f"signal {sid}: {d.get('decision', '?')} — {d.get('reason', '')}"
            )
        self.stdout.write("")
        self.stdout.write("(read-only preview: nothing was written)")
