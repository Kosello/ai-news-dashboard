"""Plan Task 15: run the dedicated moderation worker loop."""
import time

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Durable moderation worker: claim -> classify -> apply, fenced."

    def add_arguments(self, parser):
        parser.add_argument("--poll-seconds", type=int, default=3)
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **opts):
        from django.conf import settings

        from ingest.moderation_worker import heartbeat_is_stale, process_one_batch

        if not getattr(settings, "MODERATION_WORKER_ENABLED", False):
            self.stdout.write("moderation worker disabled (MODERATION_WORKER_ENABLED != 1); idling")
        poll = max(1, int(opts["poll_seconds"]))
        self.stdout.write(f"moderation worker polling every {poll}s")
        while True:
            try:
                process_one_batch()
            except Exception:
                import logging
                logging.getLogger(__name__).exception("worker loop iteration failed")
            if opts["once"]:
                return
            time.sleep(poll)
