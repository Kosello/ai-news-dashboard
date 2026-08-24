import json
import subprocess
from unittest.mock import patch

from django.test import TestCase

from brain.models import Interest
from ingest import fetchers
from ingest.youtube_discovery import build_queries, parse_search_payload, search_youtube


class YouTubeDiscoveryTests(TestCase):
    def test_build_queries_uses_boosted_interests_and_respects_cap(self):
        Interest.objects.create(keyword='blender', weight=2.0)
        Interest.objects.create(keyword='motion-capture', weight=1.5)
        Interest.objects.create(keyword='spam-topic', weight=0.5)

        queries = build_queries(max_queries=4)

        self.assertEqual(len(queries), 4)
        self.assertTrue(any('blender' in query for query in queries))
        self.assertTrue(any('motion-capture' in query for query in queries))
        self.assertFalse(any('spam-topic' in query for query in queries))

    def test_parse_search_payload_maps_video_metadata(self):
        payload = {
            'entries': [
                {
                    'id': 'abcdefghijk',
                    'title': 'A useful AI animation tutorial',
                    'description': 'Learn the workflow.',
                    'channel': 'Creator',
                    'timestamp': 1785600000,
                },
                {'id': 'too-short', 'title': 'Ignore me'},
                {'id': '12345678901', 'title': ''},
            ],
        }

        items = parse_search_payload(payload)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['url'], 'https://www.youtube.com/watch?v=abcdefghijk')
        self.assertEqual(items[0]['video_id'], 'abcdefghijk')
        self.assertEqual(items[0]['author'], 'Creator')
        self.assertEqual(items[0]['text'], 'Learn the workflow.')
        self.assertIsNotNone(items[0]['published_at'])

    @patch('ingest.youtube_discovery.subprocess.run')
    def test_search_youtube_uses_safe_metadata_only_command(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({'entries': [{'id': 'abcdefghijk', 'title': 'Video', 'channel': 'Creator'}]}),
            stderr='',
        )

        items, error = search_youtube('local AI animation', limit=2)

        self.assertIsNone(error)
        self.assertEqual(len(items), 1)
        command = run.call_args.args[0]
        self.assertIn('--flat-playlist', command)
        self.assertIn('--skip-download', command)
        self.assertIn('--extractor-args', command)
        self.assertIn('youtube:player_client=android', command)
        self.assertEqual(command[-1], 'ytsearch2:local AI animation')
        self.assertFalse(run.call_args.kwargs.get('shell', False))

    @patch('ingest.youtube_discovery.fetch_youtube_discovery')
    def test_fetch_all_includes_interest_search_results(self, discovery):
        discovery.return_value = ([
            {
                'source': 'youtube',
                'url': 'https://www.youtube.com/watch?v=abcdefghijk',
                'title': 'Discovered video',
                'text': 'Description',
                'author': 'Creator',
                'published_at': None,
                'video_id': 'abcdefghijk',
            },
        ], [])
        with patch.dict(fetchers.FETCHERS, {}, clear=True):
            items, errors = fetchers.fetch_all(
                include_youtube=True,
                include_youtube_search=True,
                youtube_search_max_queries=2,
                youtube_search_results_per_query=3,
            )

        self.assertEqual(errors, [])
        self.assertEqual(items[0]['video_id'], 'abcdefghijk')
        discovery.assert_called_once_with(max_queries=2, results_per_query=3)

    @patch('ingest.youtube_discovery.fetch_youtube_discovery')
    def test_fetch_all_can_disable_interest_search(self, discovery):
        with patch.dict(fetchers.FETCHERS, {}, clear=True):
            items, errors = fetchers.fetch_all(include_youtube=True, include_youtube_search=False)

        self.assertEqual(items, [])
        self.assertEqual(errors, [])
        discovery.assert_not_called()
