"""Apply one moderation decision awaiting Hermes review.

Usage: python manage.py moderate <signal_id> approve|reject [--moderator NAME]

Approval only records the editorial decision and queues classification,
summary, and research for the development content worker.
"""

from django.core.management.base import BaseCommand

from ingest.pipeline import moderate_signal


class Command(BaseCommand):
    help = "Approve or reject a signal and queue any expensive follow-up work."

    def add_arguments(self, parser):
        parser.add_argument("signal_id", type=int)
        parser.add_argument("decision", choices=["approve", "reject"])
        parser.add_argument("--moderator", default="hermes")
        parser.add_argument("--claim-token", default=None)
        parser.add_argument("--reason", default="")

    def handle(self, *args, **options):
        signal, _story, error = moderate_signal(
            options["signal_id"],
            options["decision"],
            moderator=options["moderator"],
            claim_token=options["claim_token"],
            reason=options["reason"],
        )
        if error:
            self.stderr.write(self.style.ERROR(error))
            raise SystemExit(1)
        if options["decision"] == "reject":
            self.stdout.write(self.style.SUCCESS(
                f"Rejected signal #{signal.pk}: {signal.title[:60]}"
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"Approved signal #{signal.pk}; publication queued"
            ))
