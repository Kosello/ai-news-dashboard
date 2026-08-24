"""Generate voice summaries with the workstation TTS stack.

Usage:
  python manage.py voice_summary daily [--model higgs]
  python manage.py voice_summary story <story_id> [--model higgs]
  python manage.py voice_summary status
"""

from django.core.management.base import BaseCommand, CommandError

from brain.models import Story, VoiceSummary
from brain.voice import generate_daily_summary, generate_story_summary
from brain.tts import DAILY_MODEL, DEFAULT_MODEL


class Command(BaseCommand):
    help = 'Generate voice summaries (daily digest or per-story brief) via workstation TTS.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['daily', 'story', 'status'])
        parser.add_argument('story_id', nargs='?', type=int)
        parser.add_argument('--model', default=None)

    def handle(self, *args, **options):
        action = options['action']
        model = options['model'] or (DAILY_MODEL if action == 'daily' else DEFAULT_MODEL)

        if action == 'status':
            latest = VoiceSummary.objects.order_by('-created_at').first()
            if not latest:
                self.stdout.write('No voice summaries yet.')
                return
            self.stdout.write(
                f'{latest.kind} #{latest.pk} · {latest.title} · '
                f'{latest.duration_seconds:.1f}s · {latest.model} · {latest.audio}'
            )
            return

        if action == 'daily':
            try:
                summary = generate_daily_summary(model=model)
            except Exception as exc:  # noqa: BLE001 — report cleanly to the cron log
                raise CommandError(f'Daily voice summary failed: {exc}') from exc
            self.stdout.write(self.style.SUCCESS(
                f'Daily voice summary #{summary.pk}: {summary.duration_seconds:.1f}s '
                f'({summary.model}) → {summary.audio}'
            ))
            return

        if action == 'story':
            if not options['story_id']:
                raise CommandError('story action requires a story id')
            try:
                story = Story.objects.get(pk=options['story_id'])
            except Story.DoesNotExist as exc:
                raise CommandError(f'Story {options["story_id"]} not found') from exc
            try:
                summary = generate_story_summary(story, model=model)
            except Exception as exc:  # noqa: BLE001
                raise CommandError(f'Story voice summary failed: {exc}') from exc
            self.stdout.write(self.style.SUCCESS(
                f'Story voice summary #{summary.pk}: {summary.duration_seconds:.1f}s '
                f'({summary.model}) → {summary.audio}'
            ))
