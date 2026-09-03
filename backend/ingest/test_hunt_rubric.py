
"""Hunting moderation rubric tests: the upstream system prompt must include the
permissive rubric for spotted signals, and the serialized payload must carry
the spotted flag.
"""
from django.test import TestCase

from ingest.moderation_upstream import SYSTEM_PROMPT, build_messages


class SpottedRubricTests(TestCase):
    def test_system_prompt_mentions_permissive_rubric(self):
        self.assertIn("PERMISSIVE rubric", SYSTEM_PROMPT)
        self.assertIn("spotted", SYSTEM_PROMPT)
        self.assertIn("never auto-approved", SYSTEM_PROMPT)

    def test_build_messages_serializes_spotted_flag(self):
        signals = [
            {"id": 1, "title": "A", "source": "rss", "text": "x", "spotted": True},
            {"id": 2, "title": "B", "source": "arxiv", "text": "y", "spotted": False},
        ]
        messages = build_messages(signals)
        user = messages[1]["content"]
        self.assertIn('"spotted": true', user)
        self.assertIn('"spotted": false', user)
