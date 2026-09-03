
"""Pipeline test: a spotted signal publishes into the 'spotted' category."""
from unittest import mock

from django.test import TestCase

from brain.models import Signal, Story
from ingest.pipeline import _publish_signal


class SpottedPublishTests(TestCase):
    def test_spotted_signal_publishes_as_spotted_category(self):
        signal = Signal.objects.create(
            source="rss", url="https://example.com/spotted", title="Spotted item",
            content_hash="h", moderation=Signal.Moderation.APPROVED, spotted=True,
        )
        brain = mock.Mock()
        brain.chat_json.return_value = {
            "category": "news",  # classifier guesses news, but spotted wins
            "importance": 0.7,
            "decay": "medium",
            "title": "Spotted item",
            "keywords": ["ai"],
            "is_duplicate": False,
        }
        run = mock.Mock()
        run.stories_created = 0
        run.stories_updated = 0

        story = _publish_signal(brain, signal, "", run)

        self.assertIsNotNone(story)
        self.assertEqual(story.category, "spotted")
        self.assertEqual(Story.objects.filter(category="spotted").count(), 1)
