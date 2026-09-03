from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from brain.models import Story, VoiceSummary
from brain.voice import generate_daily_summary


class VoiceArchiveAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.story = Story.objects.create(
            title='Archive story',
            summary='A story with more than one generated brief.',
            category='research',
            importance=0.5,
            decay='medium',
        )

    def make_summary(self, kind, title, created_at, story=None):
        summary = VoiceSummary.objects.create(
            kind=kind,
            story=story,
            title=title,
            script='Spoken script.',
            audio=f'voice/{kind}-{title.replace(" ", "-")}.wav',
            duration_seconds=42,
            model='test-tts',
            story_ids=[story.pk] if story else [],
        )
        VoiceSummary.objects.filter(pk=summary.pk).update(created_at=created_at)
        return summary

    def test_get_returns_latest_items_and_playable_archive(self):
        now = timezone.now()
        old_daily = self.make_summary('daily', 'Old briefing', now - timedelta(days=2))
        new_daily = self.make_summary('daily', 'New briefing', now - timedelta(days=1))
        old_story = self.make_summary('story', 'Old story brief', now - timedelta(hours=2), self.story)
        new_story = self.make_summary('story', 'New story brief', now, self.story)

        response = self.client.get('/api/voice/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['daily']['id'], new_daily.pk)
        self.assertEqual(response.data['stories'][str(self.story.pk)]['id'], new_story.pk)
        self.assertEqual({item['id'] for item in response.data['archive']}, {
            old_daily.pk, new_daily.pk, old_story.pk, new_story.pk,
        })
        self.assertEqual(response.data['archive'][0]['id'], new_story.pk)
        self.assertEqual(response.data['archive'][0]['story_id'], self.story.pk)
        self.assertEqual(response.data['archive'][0]['story_title'], self.story.title)

    def test_get_returns_latest_custom_summary_under_custom_key(self):
        now = timezone.now()
        old_custom = self.make_summary('custom', 'Old custom brief', now - timedelta(hours=3), self.story)
        new_custom = self.make_summary('custom', 'New custom brief', now, self.story)

        response = self.client.get('/api/voice/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['custom']['id'], new_custom.pk)
        self.assertEqual(response.data['custom']['kind'], 'custom')
        self.assertEqual(response.data['custom']['story_ids'], [self.story.pk])

    def test_get_returns_none_custom_when_no_custom_summary(self):
        self.make_summary('daily', 'Only daily', timezone.now())

        response = self.client.get('/api/voice/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['custom'])


class VoiceGenerationArchiveTests(TestCase):
    def test_generating_a_new_daily_summary_keeps_previous_audio(self):
        story = Story.objects.create(
            title='Generated story',
            summary='Summary',
            category='research',
            importance=0.5,
            decay='medium',
        )

        with patch('brain.voice.tts_available', return_value=True), patch(
            'brain.voice.compose_daily_script', return_value=('New script', [story])
        ), patch('brain.voice._save_audio', side_effect=lambda summary, script, model=None: summary):
            first = generate_daily_summary()
            second = generate_daily_summary()

        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(VoiceSummary.objects.filter(kind=VoiceSummary.Kind.DAILY).count(), 2)
