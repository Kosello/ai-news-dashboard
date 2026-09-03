"""Perf-contract tests for the stories feed (N+1 fix)."""
import hashlib

from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from brain.models import IngestRun, Signal, Story
from django.db import connection
from django.test.utils import CaptureQueriesContext


def make_story(title, cat="models", **kw):
    defaults = dict(
        title=title,
        summary="A concise summary of " + title,
        category=cat,
        importance=0.5,
        url=f"https://example.com/{hashlib.sha1(title.encode()).hexdigest()[:10]}",
        published_at=timezone.now() - timezone.timedelta(hours=1),
    )
    defaults.update(kw)
    return Story.objects.create(**defaults)


def make_signal(story, title, run):
    sig = Signal.objects.create(
        source=Signal.SourceKind.RSS,
        url=f"https://example.com/sig/{hashlib.sha1(title.encode()).hexdigest()[:10]}",
        title=title,
        text="excerpt",
        content_hash=hashlib.sha256(title.encode()).hexdigest(),
        published_at=timezone.now(),
        ingest_run=run,
        moderation=Signal.Moderation.APPROVED,
    )
    story.signals.add(sig)
    return sig


class FeedPerfTests(TransactionTestCase):
    def _seed(self, n=140):
        run = IngestRun.objects.create(status=IngestRun.Status.DONE)
        for i in range(n):
            s = make_story(f"Feed story number {i}")
            make_signal(s, f"Source headline {i}", run)

    def test_feed_is_paginated_by_default(self):
        self._seed(140)
        res = self.client.get("/api/stories/")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        # envelope with items + paging metadata
        self.assertIn("items", body)
        self.assertIn("total", body)
        self.assertIn("limit", body)
        self.assertIn("offset", body)
        self.assertLessEqual(len(body["items"]), body["limit"])
        self.assertEqual(body["total"], 140)

    def test_pagination_respects_offset_and_limit(self):
        self._seed(10)
        r1 = self.client.get("/api/stories/?limit=4&offset=0")
        r2 = self.client.get("/api/stories/?limit=4&offset=4")
        b1, b2 = r1.json(), r2.json()
        ids1 = [s["id"] for s in b1["items"]]
        ids2 = [s["id"] for s in b2["items"]]
        self.assertEqual(len(b1["items"]), 4)
        self.assertEqual(len(b2["items"]), 4)
        self.assertFalse(set(ids1) & set(ids2))
        # ordering stable by signal desc
        r3 = self.client.get("/api/stories/?limit=20&offset=0")
        self.assertEqual(r3.json()["total"], 10)

    def test_full_payload_for_backcompat(self):
        """Mindmap/Header still get everything via ?full=1."""
        self._seed(5)
        res = self.client.get("/api/stories/?full=1")
        body = res.json()
        self.assertIsInstance(body, list)
        self.assertEqual(len(body), 5)

    def test_list_serializer_skips_related(self):
        """List rows MUST NOT compute per-story 'related' (the N+1 killer)."""
        self._seed(3)
        res = self.client.get("/api/stories/?limit=3")
        item = res.json()["items"][0]
        self.assertNotIn("related", item)
        # detail KEEPS related
        sid = item["id"]
        dres = self.client.get(f"/api/stories/{sid}/")
        self.assertIn("related", dres.json())

    def test_feed_query_count_is_bounded(self):
        """The whole request (scoring incl.) must stay under 60 queries for 40 rows."""
        self._seed(40)
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get("/api/stories/?limit=40")
        self.assertEqual(res.status_code, 200)
        self.assertLess(len(ctx.captured_queries), 60, f"queries={len(ctx.captured_queries)}")
