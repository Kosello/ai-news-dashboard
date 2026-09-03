"""Run the development-only moderation/content worker."""

from __future__ import annotations

import os
import socket
import time
import uuid

from django.core.management.base import BaseCommand

from ingest.content_worker import run_once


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
    help = "Dispatch Hermes moderation and process durable Story work."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--poll-seconds", type=float, default=2.0)

    def handle(self, *args, **options):
        once = options["once"]
        poll_seconds = max(0.2, float(options["poll_seconds"]))
        worker_id = f"content-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:10]}"
        while True:
            _touch_heartbeat()
            try:
                result = run_once(worker_id)
            except Exception as exc:  # transient DB locks must not kill the worker
                self.stderr.write(f"content worker iteration failed: {exc}")
                if once:
                    return
                time.sleep(poll_seconds)
                continue
            if result:
                self.stdout.write(result)
                if once:
                    return
                continue
            if once:
                self.stdout.write("No content work")
                return
            time.sleep(poll_seconds)
