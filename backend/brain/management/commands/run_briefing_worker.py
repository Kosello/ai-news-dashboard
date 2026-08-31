"""Run the development-only database-backed daily-briefing worker."""

from __future__ import annotations

import os
import socket
import time
import uuid

from django.core.management.base import BaseCommand, CommandError

from brain.briefing_config import briefing_jobs_enabled
from brain.briefing_jobs import (
    claim_next_job,
    recover_stale_jobs,
    release_worker_lease,
)
from brain.briefing_pipeline import execute_briefing_job


def _touch_heartbeat() -> None:
    """Refresh the optional liveness heartbeat file for container healthchecks."""
    import os
    import time
    path = os.environ.get("BRIEFING_WORKER_HEARTBEAT", "")
    if not path:
        return
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(str(int(time.time())))
        os.replace(tmp, path)
    except OSError:
        pass


class Command(BaseCommand):
    help = "Claim and execute durable daily-briefing jobs from the development database queue."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Recover stale work and process at most one queued job, then exit.",
        )
        parser.add_argument(
            "--poll-seconds",
            type=float,
            default=2.0,
            help="Idle poll interval for the long-running worker (default: 2).",
        )

    def handle(self, *args, **options):
        if not briefing_jobs_enabled():
            raise CommandError(
                "Durable briefing jobs are disabled. Set BRIEFING_JOBS_ENABLED=1 only in development."
            )
        once = options["once"]
        poll_seconds = max(0.2, float(options["poll_seconds"]))
        worker_id = f"briefing-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:10]}"
        while True:
            _touch_heartbeat()
            recovered = recover_stale_jobs()
            if recovered:
                self.stdout.write(f"Recovered {recovered} stale briefing job(s)")
            job = claim_next_job(worker_id)
            if job:
                self.stdout.write(f"Claimed briefing job {job.pk}")
                try:
                    final = execute_briefing_job(job.pk, worker_id)
                    self.stdout.write(f"Briefing job {job.pk} finished as {final.status}")
                finally:
                    release_worker_lease(worker_id)
                if once:
                    return
                continue
            release_worker_lease(worker_id)
            if once:
                self.stdout.write("No queued briefing jobs")
                return
            time.sleep(poll_seconds)
