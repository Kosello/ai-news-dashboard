"""Plan Task 15b (A5): moderation_batch operator command — implementation.

--inspect: read-only dump (safe anytime, unknown batch -> CommandError).
--cancel:  READY/RETRY_WAIT/BLOCKED -> CANCELLED; signals back to PENDING;
           typed confirmation string; BrainLog audit row.
--requeue: BLOCKED/RETRY_WAIT -> READY, attempts reset to 0; same guards.
Guards: refuses COMPLETED/IN_FLIGHT; refuses snapshot drift (any item's
signal no longer in the batch's expected pending state); refuses when
MODERATION_WRITES_ENABLED is off unless --force + explicit ack string.
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from brain.models import BrainLog, ModerationBatch, Signal

from ingest.moderation_contract import canonical_json_bytes, parse_request

CONFIRM = "I understand this mutates moderation state"
CANCELLABLE = (
    ModerationBatch.Status.READY,
    ModerationBatch.Status.RETRY_WAIT,
    ModerationBatch.Status.BLOCKED,
)
REQUEUEABLE = (
    ModerationBatch.Status.BLOCKED,
    ModerationBatch.Status.RETRY_WAIT,
)


def _expected_signal_ids(batch) -> set:
    """The exact signal set recorded in the immutable snapshot."""
    payload = json.loads(canonical_json_bytes(batch.request_json))
    try:
        view = parse_request(canonical_json_bytes(batch.request_json))
    except Exception:
        return {int(s["id"]) for s in payload.get("signals", [])}
    return {int(s["id"]) for s in view["signals"]}


def _check_gate(force: bool, ack: str) -> None:
    if getattr(settings, "MODERATION_WRITES_ENABLED", False):
        return
    if not force:
        raise CommandError(
            "MODERATION_WRITES_ENABLED is off — this mutation requires the "
            "live-write gate or --force with the explicit acknowledgment"
        )
    if ack != CONFIRM:
        raise CommandError(
            "--force requires the exact acknowledgment string: " + CONFIRM
        )


def _audit(batch, action: str, detail: str) -> None:
    BrainLog.objects.create(
        stage=BrainLog.Stage.MODERATE,
        signal=None,
        ok=True,
        response=f"moderation_batch {action} batch={batch.pk}: {detail}",
    )


class Command(BaseCommand):
    help = "Operator inspection and bounded recovery for durable moderation batches."

    def add_arguments(self, parser):
        parser.add_argument("batch_id", type=int)
        parser.add_argument("--inspect", action="store_true")
        parser.add_argument("--cancel", action="store_true")
        parser.add_argument("--requeue", action="store_true")
        parser.add_argument("--yes", help="explicit acknowledgment string")
        parser.add_argument(
            "--force",
            action="store_true",
            help="act while MODERATION_WRITES_ENABLED is off (requires --yes ack)",
        )

    def handle(self, *args, **opts):
        batch = ModerationBatch.objects.filter(pk=opts["batch_id"]).first()
        if batch is None:
            raise CommandError(f"batch {opts['batch_id']} does not exist")

        action = (
            "inspect" if opts["inspect"]
            else "cancel" if opts["cancel"]
            else "requeue" if opts["requeue"]
            else None
        )
        if action is None:
            raise CommandError("choose one of --inspect, --cancel, --requeue")
        if sum(1 for k in ("inspect", "cancel", "requeue") if opts[k]) > 1:
            raise CommandError("choose only ONE of --inspect, --cancel, --requeue")

        if action == "inspect":
            return self._inspect(batch)

        ack = opts.get("yes") or ""
        _check_gate(bool(opts["force"]), ack)

        if action == "cancel":
            return self._cancel(batch)
        return self._requeue(batch)

    # ── actions ──────────────────────────────────────────────────────────────
    def _inspect(self, batch):
        items = [
            (it.ordinal, it.signal_id, it.input_sha256[:12])
            for it in batch.items.order_by("ordinal")
        ]
        self.stdout.write(f"batch       {batch.pk}")
        self.stdout.write(f"status      {batch.status}")
        self.stdout.write(f"ingest_run   {batch.ingest_run_id or '—'}")
        self.stdout.write(f"attempts    {batch.attempts}  epoch {batch.lease_epoch}")
        self.stdout.write(f"lease       owner={batch.lease_owner or '—'} expires={batch.lease_expires_at or '—'}")
        self.stdout.write(f"last_error  code={batch.last_error_code or '—'}: {(batch.last_error or '')[:160]}")
        self.stdout.write(f"request     sha256={batch.request_sha256[:16]}… items={len(items)}")
        for ordinal, sid, h in items:
            sig = Signal.objects.filter(pk=sid).first()
            state = sig.moderation if sig else "MISSING"
            self.stdout.write(f"  item {ordinal}: signal={sid} moderation={state} input={h}")
        self.stdout.write("note        inspect is read-only")

    def _guard_mutable_state(self, batch, allowed):
        if batch.status not in allowed:
            raise CommandError(
                f"refusing: batch {batch.pk} status is {batch.status}; "
                f"allowed for this action: {','.join(s for s in allowed)}"
            )
        expected = _expected_signal_ids(batch)
        actual = {
            it.signal_id
            for it in batch.items.all()
        }
        if expected != actual:
            raise CommandError("refusing: batch item set does not match snapshot")
        for it in batch.items.all():
            sig = Signal.objects.filter(pk=it.signal_id).first()
            if sig is None:
                raise CommandError(f"refusing: signal {it.signal_id} missing")
            if sig.moderation_batch_id not in (batch.pk, None):
                raise CommandError(
                    f"refusing: signal {it.signal_id} is attached to batch "
                    f"{sig.moderation_batch_id}, not {batch.pk} (snapshot drift)"
                )
            if sig.moderation not in (
                Signal.Moderation.PENDING, Signal.Moderation.REVIEWING,
            ):
                raise CommandError(
                    f"refusing: signal {it.signal_id} is {sig.moderation} "
                    "(decided since snapshot)"
                )

    def _cancel(self, batch):
        self._guard_mutable_state(batch, CANCELLABLE)
        with_dropped = 0
        for it in batch.items.select_related("signal"):
            sig = it.signal
            # only reset signals this batch still owns
            if sig.moderation_batch_id == batch.pk and sig.moderation in (
                Signal.Moderation.REVIEWING,
                Signal.Moderation.PENDING,
            ):
                sig.moderation = Signal.Moderation.PENDING
                sig.moderation_batch = None
                sig.save(update_fields=["moderation", "moderation_batch", "updated_at"])
                with_dropped += 1
        batch.status = ModerationBatch.Status.CANCELLED
        batch.lease_owner = ""
        batch.lease_expires_at = None
        batch.save(update_fields=["status", "lease_owner", "lease_expires_at", "updated_at"])
        _audit(batch, "cancel", f"{with_dropped} signal(s) returned to pending")
        self.stdout.write(
            f"cancelled batch {batch.pk}; {with_dropped} signal(s) returned to pending"
        )

    def _requeue(self, batch):
        self._guard_mutable_state(batch, REQUEUEABLE)
        batch.status = ModerationBatch.Status.READY
        batch.attempts = 0
        batch.next_attempt_at = None
        batch.lease_owner = ""
        batch.lease_expires_at = None
        batch.save(update_fields=[
            "status", "attempts", "next_attempt_at",
            "lease_owner", "lease_expires_at", "updated_at",
        ])
        _audit(batch, "requeue", f"status={batch.status} attempts=0")
        self.stdout.write(f"requeued batch {batch.pk} as READY (attempts reset)")