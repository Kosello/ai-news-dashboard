"""Enrich existing stories with brain-generated keywords.

Usage:  python manage.py backfill_keywords [--limit N] [--force]

Classifies stories that have no keywords yet (or all, with --force) through
the brain and stores the extracted topic keywords. Runs in published_at order,
oldest-first, so recent stories benefit first.
"""

import logging

from django.core.management.base import BaseCommand

from brain.client import BrainClient
from brain.models import Story
from brain.taste import clean_keywords
from ingest.pipeline import _classify, _existing_stories_context

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Backfill brain keywords on existing stories.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100, help='Max stories to process (default 100)')
        parser.add_argument('--force', action='store_true', help='Re-classify stories that already have keywords')

    def handle(self, *args, **options):
        queryset = Story.objects.order_by('published_at')
        if not options['force']:
            queryset = queryset.filter(keywords=[])
        queryset = queryset[:options['limit']]

        brain = BrainClient()
        existing_context = _existing_stories_context()
        updated = 0
        for story in queryset:
            signal = story.signals.first()
            if not signal:
                continue
            result = _classify(brain, signal, existing_context)
            if not result:
                continue
            keywords = clean_keywords(result.get('keywords') or [])
            if keywords and (options['force'] or not story.keywords):
                story.keywords = keywords
                story.save(update_fields=['keywords', 'updated_at'])
                updated += 1
                self.stdout.write(f'  #{story.pk}: {", ".join(keywords)}')

        self.stdout.write(self.style.SUCCESS(f'Backfilled keywords for {updated} stories.'))
