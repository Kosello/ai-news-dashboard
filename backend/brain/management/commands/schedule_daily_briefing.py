"""Enqueue the nightly daily briefing for the 3-6am Jetson window."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from brain.briefing_jobs import create_or_reuse_job


class Command(BaseCommand):
    help = "Queue the daily briefing job (idempotent while one is active)."

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=15, choices=(2, 5, 15, 30))
        parser.add_argument("--kind", type=str, default="nightly", choices=("daily", "nightly"))

    def handle(self, *args, **options):
        job_kind = options.get("kind", "nightly")
        job, reused = create_or_reuse_job(minutes=options["minutes"], kind=job_kind)
        state = "reused" if reused else "created"
        self.stdout.write(f"{state} briefing job {job.pk} ({job.requested_minutes} min)")
