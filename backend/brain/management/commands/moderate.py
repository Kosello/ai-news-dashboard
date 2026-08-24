"""Approve or reject a signal awaiting Hermes moderation.

Usage:  python manage.py moderate <signal_id> approve|reject [--moderator NAME]

Approving runs the brain (classify + summarize) and publishes the story.
Rejecting just marks the signal rejected — it never appears in the feed.
"""

from django.core.management.base import BaseCommand

from ingest.pipeline import moderate_signal


class Command(BaseCommand):
    help = 'Approve or reject a pending signal (Hermes moderation).'

    def add_arguments(self, parser):
        parser.add_argument('signal_id', type=int)
        parser.add_argument('decision', choices=['approve', 'reject'])
        parser.add_argument('--moderator', default='hermes', help='Moderator label (default: hermes)')

    def handle(self, *args, **options):
        signal, story, error = moderate_signal(
            options['signal_id'], options['decision'], moderator=options['moderator']
        )
        if error:
            self.stderr.write(self.style.ERROR(error))
            return

        if options['decision'] == 'reject':
            self.stdout.write(self.style.SUCCESS(
                f'Rejected signal #{signal.pk}: {signal.title[:60]}'
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f'Approved signal #{signal.pk} → story #{story.pk}: {story.title[:60]}'
            ))
