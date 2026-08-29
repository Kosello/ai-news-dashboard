from django.core.management.base import BaseCommand, CommandError

from ingest.moderation_queue import release_claim


class Command(BaseCommand):
    help = "Return a failed Hermes moderation claim to pending."

    def add_arguments(self, parser):
        parser.add_argument("--claim-token", required=True)

    def handle(self, *args, **options):
        try:
            count = release_claim(options["claim_token"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Released {count} moderation signal(s)")
