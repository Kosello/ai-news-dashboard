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
        parser.add_argument('--as-json', action='store_true', help='Emit JSON for scripting')

    def handle(self, *args, **options):
        pending = list(
            Signal.objects.filter(moderation=Signal.Moderation.PENDING)
            .order_by('-published_at')[: options['limit']]
        )
        entries = [
            {
                'id': signal.pk,
                'source': signal.get_source_display(),
                'title': signal.title,
                'url': signal.url,
                'author': signal.author,
                'published_at': signal.published_at.isoformat() if signal.published_at else None,
                'text': (signal.text or '')[:400],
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
