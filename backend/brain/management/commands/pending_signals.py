"""List signals awaiting Hermes moderation.

Usage:  python manage.py pending_signals [--limit N] [--as-json]

Designed for the Hermes cron moderation job: the output is the queue the
cron agent reads, decides on, and acts on via `moderate`.
"""

import json

from django.core.management.base import BaseCommand

from brain.models import Signal


class Command(BaseCommand):
    help = 'List signals awaiting Hermes moderation.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=10)
        parser.add_argument('--ingest-run', type=int, default=None)
        parser.add_argument('--include-reviewing', action='store_true')
        parser.add_argument('--as-json', action='store_true', help='Emit JSON for scripting')

    def handle(self, *args, **options):
        statuses = [Signal.Moderation.PENDING]
        if options['include_reviewing']:
            statuses.append(Signal.Moderation.REVIEWING)
        queryset = Signal.objects.filter(moderation__in=statuses)
        if options['ingest_run'] is not None:
            queryset = queryset.filter(ingest_run_id=options['ingest_run'])
        pending = list(queryset.order_by('-published_at', '-pk')[: options['limit']])
        entries = [
            {
                'id': signal.pk,
                'source': signal.get_source_display(),
                'title': signal.title,
                'url': signal.url,
                'author': signal.author,
                'published_at': signal.published_at.isoformat() if signal.published_at else None,
                'text': (signal.text or '')[:400],
                'ingest_run_id': signal.ingest_run_id,
                'moderation': signal.moderation,
            }
            for signal in pending
        ]

        if options['as_json']:
            self.stdout.write(json.dumps(entries, indent=2))
            return

        if not entries:
            self.stdout.write(self.style.SUCCESS('No signals awaiting moderation.'))
            return

        self.stdout.write(f'{len(entries)} signals awaiting moderation:\n')
        for entry in entries:
            self.stdout.write(f'#{entry["id"]} [{entry["source"]}] {entry["title"]}')
            self.stdout.write(f'   URL: {entry["url"]}')
            if entry['text']:
                self.stdout.write(f'   TEXT: {entry["text"][:200]}')
