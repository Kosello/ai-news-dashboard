from datetime import timedelta
from unittest.mock import patch
from pathlib import Path
import tempfile
import wave

from django.test import TestCase
from django.utils import timezone

from brain.models import Story, VoiceSummary
from brain.tts import (
    DAILY_MODEL,
    JETSON_FALLBACK_MODEL,
    JETSON_MODELS,
    TTSUnavailableError,
    _build_jetson_remote_command,
    _concat_wavs,
    _split_jetson_text,
    generate_speech,
)
from brain.voice import (
    CUSTOM_USER,
    DAILY_TARGET_MAX_WORDS,
    DAILY_TARGET_MIN_WORDS,
    DAILY_USER,
    _top_stories,
    briefing_options,
    compose_custom_script,
    compose_daily_script,
)


def make_story(title, published_at, importance=0.5):
    return Story.objects.create(
        title=title,
        summary=f'Summary for {title}.',
        category='news',
        importance=importance,
        decay='medium',
        published_at=published_at,
    )


def write_wav(path: Path, sample_rate=24_000, frames=24_000):
    with wave.open(str(path), 'wb') as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(b'\0\0' * frames)


class DailyStorySelectionTests(TestCase):
    def test_current_day_stories_are_preferred_over_old_high_score_stories(self):
        now = timezone.now()
        old = make_story('Old high score story', now - timedelta(days=5), importance=1.0)
        current = [
            make_story(f'Current story {index}', now - timedelta(hours=index), importance=0.1)
            for index in range(1, 5)
        ]
        selected = _top_stories()
        self.assertEqual({story.pk for story in selected}, {story.pk for story in current})
        self.assertNotIn(old.pk, {story.pk for story in selected})

    def test_fallback_does_not_reach_beyond_previous_48_hours(self):
        now = timezone.now()
        current = make_story('Current story', now - timedelta(hours=1))
        recent = [
            make_story(
                f'Recent story {index}', now - timedelta(hours=24 + index),
                importance=0.2 if index < 3 else 0.9,
            )
            for index in range(1, 4)
        ]
        stale = make_story('Stale story', now - timedelta(days=3))
        selected = _top_stories()
        selected_ids = {story.pk for story in selected}
        self.assertIn(current.pk, selected_ids)
        self.assertTrue({story.pk for story in recent}.issubset(selected_ids))
        self.assertNotIn(stale.pk, selected_ids)
        self.assertEqual(selected[0].pk, recent[2].pk)


class DailyPromptTests(TestCase):
    def test_daily_prompt_has_agreed_duration_target_and_ella_model(self):
        self.assertIn('two-to-three-minute', DAILY_USER)
        self.assertIn(f'{DAILY_TARGET_MIN_WORDS} to {DAILY_TARGET_MAX_WORDS} words', DAILY_USER)
        self.assertEqual(DAILY_MODEL, 'ella-v1-17b')

    def test_compose_daily_script_uses_bounded_current_stories(self):
        now = timezone.now()
        for index in range(4):
            make_story(f'Current story {index}', now - timedelta(hours=index + 1))

        class RecordingBrain:
            def __init__(self):
                self.user_prompt = ''

            def chat_json(self, system, user, **kwargs):
                self.user_prompt = user
                # Short (minutes=2) briefing: >=180 words so the under-gen guard passes
                words = ('A clear spoken briefing with enough detail. ' * 45).strip()
                return {'script': 'The briefing begins here. ' + words + ' And that concludes it.'}

        brain = RecordingBrain()
        script, stories = compose_daily_script(brain, minutes=2)
        self.assertEqual(len(stories), 3)  # Short profile caps at its story_limit
        self.assertTrue(script.startswith('The briefing begins here.'))
        self.assertIn('two-to-three-minute', brain.user_prompt)

    def test_briefing_options_highlight_dense_feed(self):
        now = timezone.now()
        stories = [make_story(f'Fresh story {index}', now - timedelta(hours=index + 1)) for index in range(12)]
        options = briefing_options(stories)
        self.assertEqual([item['minutes'] for item in options['options']], [2, 5, 15, 30])
        self.assertTrue(options['dense'])
        self.assertEqual(options['recommended_minutes'], 30)

    def test_daily_selection_excludes_previous_briefing_stories(self):
        now = timezone.now()
        previous = make_story('Already briefed', now - timedelta(hours=1), importance=1.0)
        fresh = [make_story(f'Fresh story {index}', now - timedelta(hours=index + 2)) for index in range(4)]
        VoiceSummary.objects.create(
            kind=VoiceSummary.Kind.DAILY,
            title='Previous briefing',
            script='Old',
            story_ids=[previous.pk],
        )
        selected = _top_stories(limit=4)
        self.assertNotIn(previous.pk, {story.pk for story in selected})
        self.assertTrue({story.pk for story in fresh}.issubset({story.pk for story in selected}))

    def test_compose_daily_script_rejects_too_short_script(self):
        """A Long briefing that collapses to only its closing paragraph must
        not be published as a single-chunk audio clip (regression: 'only the
        last chunk was delivered'). It must fail loudly instead."""
        now = timezone.now()
        for index in range(10):
            make_story(f'Story {index}', now - timedelta(hours=index + 1))

        class StubBrain:
            def chat_json(self, system, user, **kwargs):
                return {'script': 'So that is your briefing for today. '
                                  'The story this week is defined by capability. '
                                  'Thank you for listening, and I will be back soon.'}

        from brain.client import BrainError
        with self.assertRaises(BrainError):
            compose_daily_script(StubBrain(), minutes=15)

class CustomComposeTests(TestCase):
    def test_compose_custom_script_returns_composed_script_for_given_stories(self):
        now = timezone.now()
        stories = [make_story(f'Custom story {index}', now - timedelta(hours=index + 1)) for index in range(3)]
        script_text = ('This is a fully composed custom spoken briefing script that comfortably exceeds the minimum word floor for a real briefing covering several stories. '
                       'It introduces the day, gives one useful paragraph per story, and closes with a short summary of the key takeaways for the listener.')
        with patch('brain.voice._compose', return_value=script_text) as compose:
            script = compose_custom_script(stories)
        self.assertEqual(script, script_text)
        compose.assert_called_once()
        # The user prompt must include every given story in order.
        user = compose.call_args.args[2]
        for story in stories:
            self.assertIn(story.title, user)

    def test_compose_custom_script_rejects_empty_list(self):
        from brain.client import BrainError
        with self.assertRaises(BrainError):
            compose_custom_script([])

    def test_compose_custom_script_rejects_more_than_sixteen_stories(self):
        from brain.client import BrainError
        now = timezone.now()
        stories = [make_story(f'Story {index}', now - timedelta(hours=index + 1)) for index in range(17)]
        with self.assertRaises(BrainError):
            compose_custom_script(stories)

    def test_compose_custom_script_raises_when_brain_returns_empty_script(self):
        from brain.client import BrainError
        now = timezone.now()
        stories = [make_story('One story', now - timedelta(hours=1))]
        with patch('brain.voice._compose', return_value=''):
            with self.assertRaises(BrainError):
                compose_custom_script(stories)

    def test_compose_custom_script_raises_below_minimum_word_floor(self):
        from brain.client import BrainError
        from brain.voice import CUSTOM_MIN_WORDS
        now = timezone.now()
        stories = [make_story('One story', now - timedelta(hours=1))]
        stub = ' '.join(['word'] * (CUSTOM_MIN_WORDS - 1))
        with patch('brain.voice._compose', return_value=stub):
            with self.assertRaisesRegex(BrainError, 'too short'):
                compose_custom_script(stories)

    def test_compose_custom_script_accepts_script_at_minimum_word_floor(self):
        from brain.voice import CUSTOM_MIN_WORDS
        now = timezone.now()
        stories = [make_story('One story', now - timedelta(hours=1))]
        script_text = ' '.join(['word'] * CUSTOM_MIN_WORDS)
        with patch('brain.voice._compose', return_value=script_text):
            script = compose_custom_script(stories)
        self.assertEqual(script, script_text)

    def test_compose_custom_script_deep_uses_longer_budget_and_deep_prompt(self):
        from brain.voice import DEEP_MAX_CHARS, DEEP_MIN_WORDS
        now = timezone.now()
        stories = [make_story(f'Deep story {index}', now - timedelta(hours=index + 1)) for index in range(3)]
        script_text = ' '.join(['word'] * DEEP_MIN_WORDS)
        with patch('brain.voice._compose', return_value=script_text) as compose:
            script = compose_custom_script(stories, deep=True)
        self.assertEqual(script, script_text)
        compose.assert_called_once()
        # Deep uses a 6000-token budget and a 3000-word target.
        self.assertEqual(compose.call_args.kwargs['max_tokens'], 6000)
        self.assertEqual(compose.call_args.kwargs['target_words'], 3000)
        # The deep prompt is distinct from the brief prompt.
        user = compose.call_args.args[2]
        self.assertNotEqual(user, CUSTOM_USER.format(max_words=900, stories=''))
        for story in stories:
            self.assertIn(story.title, user)

    def test_compose_custom_script_deep_raises_below_deep_minimum_word_floor(self):
        from brain.client import BrainError
        from brain.voice import DEEP_MIN_WORDS
        now = timezone.now()
        stories = [make_story('One story', now - timedelta(hours=1))]
        stub = ' '.join(['word'] * (DEEP_MIN_WORDS - 1))
        with patch('brain.voice._compose', return_value=stub):
            with self.assertRaisesRegex(BrainError, 'too short'):
                compose_custom_script(stories, deep=True)

    def test_compose_custom_script_deep_accepts_script_at_deep_minimum_word_floor(self):
        from brain.voice import DEEP_MIN_WORDS
        now = timezone.now()
        stories = [make_story('One story', now - timedelta(hours=1))]
        script_text = ' '.join(['word'] * DEEP_MIN_WORDS)
        with patch('brain.voice._compose', return_value=script_text):
            script = compose_custom_script(stories, deep=True)
        self.assertEqual(script, script_text)

    def test_compose_custom_script_brief_path_is_unchanged(self):
        now = timezone.now()
        stories = [make_story('Brief story', now - timedelta(hours=1))]
        script_text = ' '.join(['word'] * 50)
        with patch('brain.voice._compose', return_value=script_text) as compose:
            script = compose_custom_script(stories)
        self.assertEqual(script, script_text)
        self.assertEqual(compose.call_args.kwargs['max_tokens'], 2000)
        self.assertEqual(compose.call_args.kwargs['target_words'], 900)

class PCPreferenceTests(TestCase):
    @patch('brain.tts.PI_CONTROL_TOKEN', 'configured')
    @patch('brain.tts.wake_pc')
    @patch('brain.tts._wait_for_pc', return_value=True)
    def test_prefer_pc_wakes_pc_when_offline(self, wait, wake):
        from brain import tts as tts_mod
        with tempfile.TemporaryDirectory() as directory:
            session = tts_mod.TTSRoutingSession(
                tts_mod.JETSON_FALLBACK_MODEL,
                prefer_host='pc',
            )
            session.pc_was_online = False
            def pc_fail(*args, **kwargs):
                if getattr(session, '_pc_attempts', 0):
                    return {'duration_seconds': 1.0, 'bytes': 4}
                session._pc_attempts = 1
                raise tts_mod.TTSUnavailableError('PC unreachable')
            session._generate_pc = pc_fail
            def jetson_fail(*args, **kwargs):
                raise AssertionError('jetson must not serve when PC wakes successfully')
            session._generate_jetson = jetson_fail
            result = session.generate('hello', Path(directory) / 'out.wav')
            self.assertEqual(result['route'], 'wol_pc')
            self.assertTrue(session.pc_woken_by_job)
            wake.assert_called_once_with()

    def test_story_speech_requests_prefer_pc(self):
        from brain import tts as tts_mod
        captured = {}
        class FakeSession:
            def __init__(self, model, timeout, prefer_host='auto'):
                captured['prefer_host'] = prefer_host
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def generate(self, text, output, timeout=None, seed=None):
                return {'duration_seconds': 1.0, 'bytes': 4, 'route': 'pc'}
        original = tts_mod.TTSRoutingSession
        tts_mod.TTSRoutingSession = FakeSession
        try:
            with tempfile.TemporaryDirectory() as directory:
                tts_mod._generate_profile_with_routing(
                    'hello', Path(directory) / 'out.wav', 'ella-v1-17b', 60,
                )
        finally:
            tts_mod.TTSRoutingSession = original
        self.assertEqual(captured['prefer_host'], 'pc')


class RoutingPreferenceTests(TestCase):
    def test_prefer_jetson_routes_jetson_first_and_does_not_wake_pc(self):
        from brain import tts as tts_mod
        with tempfile.TemporaryDirectory() as directory:
            session = tts_mod.TTSRoutingSession(
                tts_mod.JETSON_FALLBACK_MODEL,
                prefer_host='jetson',
            )
            self.assertIsNone(session._preferred_route)
            calls = []

            def fake_jetson(text, output, timeout):
                output.write_bytes(b'RIFF')
                return {'duration_seconds': 1.0, 'bytes': 4}

            def fake_pc(*args, **kwargs):
                calls.append('pc')
                raise AssertionError('PC must not be used when jetson preferred')

            session._generate_jetson = fake_jetson
            session._generate_pc = fake_pc
            result = session.generate(
                'hello', Path(directory) / 'out.wav',
            )
            self.assertEqual(result['route'], 'jetson')
            self.assertEqual(calls, [])

    @patch('brain.tts.PI_CONTROL_TOKEN', 'configured')
    @patch('brain.tts.wake_pc')
    @patch('brain.tts._wait_for_pc', return_value=True)
    def test_prefer_jetson_falls_back_to_wol_pc_when_jetson_fails(self, wait, wake):
        from brain import tts as tts_mod
        with tempfile.TemporaryDirectory() as directory:
            session = tts_mod.TTSRoutingSession(
                tts_mod.JETSON_FALLBACK_MODEL,
                prefer_host='jetson',
            )

            def jetson_fail(*args, **kwargs):
                raise tts_mod.TTSUnavailableError('jetson down')

            session._generate_jetson = jetson_fail
            session._generate_pc = lambda *a, **k: {'duration_seconds': 1.0, 'bytes': 4}
            session.pc_was_online = False
            session.wake_pc = lambda: None
            session._wait_for_pc = lambda: True
            result = session.generate(
                'hello', Path(directory) / 'out.wav',
            )
            self.assertEqual(result['route'], 'wol_pc')
            self.assertTrue(session.pc_woken_by_job)


class EllaJetsonTransportTests(TestCase):
    def test_only_ella_is_available_on_jetson(self):
        self.assertEqual(JETSON_MODELS, {'ella-v1-06b'})
        self.assertEqual(JETSON_FALLBACK_MODEL, 'ella-v1-06b')

    def test_remote_command_maps_public_ella_model_to_harness_name(self):
        command = _build_jetson_remote_command('ella-v1-06b', 'safe-name')
        self.assertIn('"ella-v1-06b"', command[-1])
        self.assertNotIn('narration text', command[-1])

    def test_splitter_keeps_sentence_aligned_bounded_chunks(self):
        text = 'First sentence is here. Second sentence is also here. Third sentence closes the test.'
        chunks = _split_jetson_text(text, max_chars=80)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 80 for chunk in chunks))
        self.assertEqual(' '.join(chunks), text)

    def test_concat_rejects_incompatible_wav_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second, output = root / 'first.wav', root / 'second.wav', root / 'joined.wav'
            write_wav(first, sample_rate=24_000)
            write_wav(second, sample_rate=16_000)
            with self.assertRaises(ValueError):
                _concat_wavs([first, second], output)

    def test_non_ella_model_is_rejected_before_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(TTSUnavailableError):
                generate_speech('test', Path(directory) / 'test.wav', model='higgs')
