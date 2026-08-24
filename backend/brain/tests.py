"""Tests for the taste profile: interest weights, scoring factors, feedback."""

from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from brain.models import Feedback, Interest, Signal, Story
from brain.taste import (
    DISLIKE_DELTA,
    LIKE_DELTA,
    MAX_BOOST,
    MAX_PENALTY,
    apply_feedback_weights,
    clean_keywords,
    interest_factor,
    normalize_keywords,
    story_keywords,
    title_keywords,
    vote_factor,
)
from ingest.pipeline import moderate_signal, personal_signal_score, signal_score


def make_story(keywords=None, title='Test story about language models', importance=0.5):
    return Story.objects.create(
        title=title,
        category='research',
        importance=importance,
        decay='medium',
        keywords=keywords or [],
    )


class KeywordTests(TestCase):
    def test_clean_keywords_normalizes_and_dedupes(self):
        self.assertEqual(
            clean_keywords(['LLM Agents', 'llm-agents', 'Evals!', 'a', 'the', 'AI']),
            ['llm agents', 'llm-agents', 'evals'],
        )

    def test_title_keywords_fallback(self):
        keywords = title_keywords('OpenAI releases new reasoning benchmark for agents')
        self.assertIn('reasoning', keywords)
        self.assertIn('benchmark', keywords)
        self.assertNotIn('new', keywords)  # stop word
        self.assertNotIn('for', keywords)

    def test_normalize_keyword_strips_punctuation(self):
        self.assertEqual(normalize_keywords('Fine-tuning.'), 'fine-tuning')


class ScoringTests(TestCase):
    def test_neutral_with_no_profile(self):
        story = make_story(keywords=['llm-agents', 'evals'])
        self.assertEqual(interest_factor(story), 1.0)
        self.assertEqual(vote_factor(story), 1.0)
        self.assertAlmostEqual(personal_signal_score(story), signal_score(story))

    def test_liked_keywords_boost_interest_factor(self):
        Interest.objects.create(keyword='llm-agents', weight=2.5)
        story = make_story(keywords=['llm-agents', 'evals'])
        factor = interest_factor(story)
        self.assertGreater(factor, 1.0)
        self.assertLessEqual(factor, MAX_BOOST)

    def test_disliked_keywords_penalize(self):
        Interest.objects.create(keyword='evals', weight=0.2)
        story = make_story(keywords=['llm-agents', 'evals'])
        factor = interest_factor(story)
        self.assertLess(factor, 1.0)
        self.assertGreaterEqual(factor, MAX_PENALTY)

    def test_vote_factors(self):
        story = make_story()
        self.assertEqual(vote_factor(story), 1.0)
        Feedback.objects.create(story=story, value=1)
        self.assertEqual(vote_factor(story), 1.5)
        story.refresh_from_db()
        self.assertAlmostEqual(personal_signal_score(story), signal_score(story) * 1.5)

    def test_personal_score_with_vote(self):
        story = make_story(keywords=['llm-agents'], importance=0.5)
        Feedback.objects.create(story=story, value=-1)
        Interest.objects.create(keyword='llm-agents', weight=0.1)
        base = signal_score(story)
        # interest factor = 0.5 + 0.5 × 0.1 = 0.55; vote factor = 0.5
        self.assertAlmostEqual(personal_signal_score(story), base * 0.55 * 0.5)

    def test_story_keywords_fallback_to_title(self):
        story = make_story(keywords=[])
        self.assertEqual(story_keywords(story), title_keywords(story.title))


class FeedbackWeightTests(TestCase):
    def test_like_raises_weights(self):
        story = make_story(keywords=['llm-agents', 'evals'])
        apply_feedback_weights(['llm-agents', 'evals'], 1, LIKE_DELTA)
        self.assertAlmostEqual(Interest.objects.get(keyword='llm-agents').weight, 1.0 + LIKE_DELTA)

    def test_dislike_lowers_weights(self):
        apply_feedback_weights(['evals'], -1, DISLIKE_DELTA)
        self.assertAlmostEqual(Interest.objects.get(keyword='evals').weight, 1.0 + DISLIKE_DELTA)

    def test_weights_are_bounded(self):
        interest = Interest.objects.create(keyword='hot-topic', weight=2.9)
        apply_feedback_weights(['hot-topic'], 1, LIKE_DELTA)
        interest.refresh_from_db()
        self.assertEqual(interest.weight, 3.0)
        interest.weight = 0.15
        interest.save()
        apply_feedback_weights(['hot-topic'], -1, DISLIKE_DELTA)
        interest.refresh_from_db()
        self.assertEqual(interest.weight, 0.1)

    def test_multiple_votes_accumulate(self):
        apply_feedback_weights(['evals'], 1, LIKE_DELTA)
        apply_feedback_weights(['evals'], 1, LIKE_DELTA)
        apply_feedback_weights(['evals'], -1, DISLIKE_DELTA)
        self.assertAlmostEqual(Interest.objects.get(keyword='evals').weight, 1.0 + 2 * LIKE_DELTA + DISLIKE_DELTA)


class ModerationRecoveryTests(TestCase):
    def test_failed_publish_returns_signal_to_pending(self):
        signal = Signal.objects.create(
            source=Signal.SourceKind.YOUTUBE,
            url='https://www.youtube.com/watch?v=abcdefghijk',
            title='A video waiting for the brain',
            text='A concise description.',
            content_hash='a' * 64,
            video_id='abcdefghijk',
            moderation=Signal.Moderation.PENDING,
        )

        with patch('ingest.pipeline._publish_signal', return_value=None):
            returned_signal, story, error = moderate_signal(signal.pk, 'approve', moderator='hermes')

        returned_signal.refresh_from_db()
        self.assertIsNone(story)
        self.assertIsNotNone(error)
        self.assertEqual(returned_signal.moderation, Signal.Moderation.PENDING)
        self.assertFalse(returned_signal.processed)
        self.assertEqual(returned_signal.moderated_by, '')


class SettingsAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_youtube_discovery_defaults_are_exposed(self):
        response = self.client.get('/api/settings/')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['youtube_search_enabled'])
        self.assertEqual(response.data['youtube_search_max_queries'], 6)
        self.assertEqual(response.data['youtube_search_results_per_query'], 5)

    def test_youtube_discovery_settings_round_trip(self):
        response = self.client.post(
            '/api/settings/',
            {
                'youtube_search_enabled': False,
                'youtube_search_max_queries': 3,
                'youtube_search_results_per_query': 7,
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['youtube_search_enabled'])
        self.assertEqual(response.data['youtube_search_max_queries'], 3)
        self.assertEqual(response.data['youtube_search_results_per_query'], 7)

    def test_youtube_discovery_limits_are_validated(self):
        response = self.client.post(
            '/api/settings/',
            {'youtube_search_max_queries': 99},
            format='json',
        )

        self.assertEqual(response.status_code, 400)
