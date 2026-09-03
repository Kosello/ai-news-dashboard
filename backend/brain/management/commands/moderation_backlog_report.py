"""Report, but never mutate, the Hermes moderation backlog."""

import json
from collections import Counter
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from brain.models import Signal


class Command(BaseCommand):
    help = "Report pending/reviewing moderation Signals grouped by age and source."

    def add_arguments(self, parser):
        parser.add_argument("--as-json", action="store_true")

    def handle(self, *args, **options):
        now = timezone.now()
        signals = list(Signal.objects.filter(
            moderation__in=(Signal.Moderation.PENDING, Signal.Moderation.REVIEWING)
        ).order_by("-published_at", "-pk"))
        age_buckets = Counter()
        sources = Counter()
        runs = Counter()
        for signal in signals:
            age = now - (signal.published_at or signal.created_at)
            if age < timedelta(hours=24):
                bucket = "under_24h"
            elif age < timedelta(days=2):
                bucket = "24h_to_2d"
            elif age < timedelta(days=7):
                bucket = "2d_to_7d"
            else:
                bucket = "over_7d"
            age_buckets[bucket] += 1
            sources[signal.get_source_display()] += 1
            runs[str(signal.ingest_run_id) if signal.ingest_run_id else "unlinked"] += 1
        report = {
            "total": len(signals),
            "age_buckets": dict(age_buckets),
            "sources": dict(sources),
            "ingest_runs": dict(runs),
        }
        if options["as_json"]:
            self.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True))
            return
        self.stdout.write(f"Pending/reviewing Signals: {report['total']}")
        self.stdout.write("Age: " + ", ".join(f"{key}={value}" for key, value in sorted(age_buckets.items())))
        self.stdout.write("Sources: " + ", ".join(f"{key}={value}" for key, value in sorted(sources.items())))
        self.stdout.write("No records were changed.")
