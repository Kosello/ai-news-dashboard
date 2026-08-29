"""Apply a complete Hermes moderation decision batch."""

import json
import sys

from django.core.management.base import BaseCommand, CommandError

from ingest.moderation_queue import apply_decisions


class Command(BaseCommand):
    help = "Atomically apply approve/reject decisions for one Hermes claim."

    def add_arguments(self, parser):
        parser.add_argument("--claim-token", required=True)
        parser.add_argument("--decisions", help="JSON list; defaults to stdin")
        parser.add_argument("--moderator", default="hermes")

    def handle(self, *args, **options):
        raw = options["decisions"]
        if raw is None:
            raw = sys.stdin.read()
        try:
            decisions = json.loads(raw)
            result = apply_decisions(
                decisions,
                claim_token=options["claim_token"],
                moderator=options["moderator"],
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Applied {len(result)} moderation decision(s); approvals queued for publication"
        ))
