"""Run the development-only moderation/content worker."""

from __future__ import annotations

import os
import socket
import time
import uuid

from django.core.management.base import BaseCommand

from ingest.content_worker import run_once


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
            result = run_once(worker_id)
            if result:
                self.stdout.write(result)
                if once:
                    return
                continue
            if once:
                self.stdout.write("No content work")
                return
            time.sleep(poll_seconds)
