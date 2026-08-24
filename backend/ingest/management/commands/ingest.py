"""Management command: run one ingestion cycle.

Usage:  python manage.py ingest [--dry-run]
"""

from django.core.management.base import BaseCommand

from ingest.pipeline import run_ingest


class Command(BaseCommand):
    help = 'Fetch, dedupe, classify, summarize and rank AI news signals.'

    def handle(self, *args, **options):
        run = run_ingest()
        self.stdout.write(self.style.SUCCESS(
            f'IngestRun #{run.pk}: {run.signals_fetched} fetched, '
            f'{run.signals_new} new, {run.stories_created} stories created, '
            f'{run.stories_updated} updated'
        ))
        if run.errors:
            self.stdout.write(self.style.WARNING(f'Errors:\n{run.errors}'))
