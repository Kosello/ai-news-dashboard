"""Claim a bounded pending Signal batch for Hermes moderation."""

import json

from django.core.management.base import BaseCommand, CommandError

from ingest.moderation_queue import claim_pending_signals


class Command(BaseCommand):
    help = "Atomically claim pending Signals for Hermes moderation."

    def add_arguments(self, parser):
        parser.add_argument("--ingest-run", type=int, default=None)
        parser.add_argument("--limit", type=int, default=10)
        parser.add_argument("--claim-token", default=None)
        parser.add_argument("--claimed-by", default="hermes")
        parser.add_argument("--as-json", action="store_true")

    def handle(self, *args, **options):
        try:
            result = claim_pending_signals(
                run_id=options["ingest_run"],
                limit=options["limit"],
                claim_token=options["claim_token"],
                claimed_by=options["claimed_by"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        if options["as_json"]:
            self.stdout.write(json.dumps(result, ensure_ascii=False))
            return
        self.stdout.write(
            f"Claimed {len(result['signals'])} signal(s) with token {result['claim_token']}"
        )
        for signal in result["signals"]:
            self.stdout.write(f"#{signal['id']} [{signal['source']}] {signal['title']}")
