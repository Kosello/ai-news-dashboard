"""Attach generated thumbnail images to stories.

Usage:  python manage.py link_thumbs

Reads generated images from MEDIA_ROOT/thumbs/. Expected filenames:
    story-<id>.jpg     — main thumbnail (resized to 640px wide)
    story-<id>-hero.jpg — optional hero image (larger, for the drawer)

Then sets story.thumbnail to the /media/thumbs/story-<id>.jpg URL
and optionally story.hero_thumbnail for the hero.

A manifest.json ({"<story_id>": {"thumb": "...", "hero": "..."}}) is
written next to the images for auditability and for the Pi flow.
"""

import json

from django.conf import settings
from django.core.management.base import BaseCommand
from pathlib import Path

from brain.models import Story

THUMBS_DIR = settings.MEDIA_ROOT / 'thumbs'
MANIFEST = THUMBS_DIR / 'manifest.json'


class Command(BaseCommand):
    help = 'Link generated thumbnail images to stories by filename convention.'

    def handle(self, *args, **options):
        THUMBS_DIR.mkdir(parents=True, exist_ok=True)
        manifest = {}
        linked = 0
        missing = []

        for story in Story.objects.all():
            thumb_path = THUMBS_DIR / f'story-{story.pk}.jpg'
            hero_path = THUMBS_DIR / f'story-{story.pk}-hero.jpg'
            if not thumb_path.exists():
                missing.append(story.pk)
                continue
            thumb_url = f'{settings.MEDIA_URL}thumbs/story-{story.pk}.jpg'
            hero_url = f'{settings.MEDIA_URL}thumbs/story-{story.pk}-hero.jpg' if hero_path.exists() else ''
            Story.objects.filter(pk=story.pk).update(thumbnail=thumb_url, hero_thumbnail=hero_url)
            manifest[str(story.pk)] = {'thumb': thumb_url, 'hero': hero_url}
            linked += 1

        MANIFEST.write_text(json.dumps(manifest, indent=2))
        self.stdout.write(self.style.SUCCESS(
            f'Linked {linked} thumbnails. Manifest: {MANIFEST}'
        ))
        if missing:
            self.stdout.write(self.style.WARNING(
                f'Still missing images for story ids: {", ".join(map(str, missing))}'
            ))
