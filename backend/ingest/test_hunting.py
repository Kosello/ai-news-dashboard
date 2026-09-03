
"""Hunting module tests: run_hunt searches and queues spotted pending signals
that flow through normal moderation (never auto-approved).
"""
from unittest import mock

from django.test import TestCase

from brain.models import Signal
from ingest.hunting import run_hunt


class HuntTests(TestCase):
    def test_run_hunt_creates_spotted_pending_signals(self):
        fake_items = [
            {"source": "rss", "url": "https://example.com/a", "title": "New AI model X",
             "text": "body", "author": "", "published_at": None},
            {"source": "arxiv", "url": "https://arxiv.org/abs/9999.00001", "title": "A paper",
             "text": "abs", "author": "arXiv", "published_at": None},
        ]
        with mock.patch("ingest.hunting._search_all", return_value=fake_items):
            result = run_hunt("new AI model")

        self.assertEqual(result["queued"], 2)
        sigs = Signal.objects.filter(spotted=True)
        self.assertEqual(sigs.count(), 2)
        for sig in sigs:
            self.assertEqual(sig.moderation, Signal.Moderation.PENDING)
            self.assertTrue(sig.spotted)

    def test_run_hunt_dedupes_existing_url(self):
        Signal.objects.create(
            source="rss", url="https://example.com/a", title="Existing",
            content_hash="x", moderation=Signal.Moderation.PENDING,
        )
        fake_items = [
            {"source": "rss", "url": "https://example.com/a", "title": "New AI model X",
             "text": "", "author": "", "published_at": None},
        ]
        with mock.patch("ingest.hunting._search_all", return_value=fake_items):
            result = run_hunt("query")

        self.assertEqual(result["queued"], 0)
        self.assertEqual(Signal.objects.filter(spotted=True).count(), 0)

    def test_run_hunt_respects_total_limit(self):
        fake_items = [
            {"source": "rss", "url": f"https://example.com/{i}", "title": f"Item {i}",
             "text": "", "author": "", "published_at": None}
            for i in range(20)
        ]
        with mock.patch("ingest.hunting._search_all", return_value=fake_items):
            result = run_hunt("query")

        self.assertLessEqual(result["queued"], 12)
        self.assertEqual(Signal.objects.filter(spotted=True).count(), result["queued"])
