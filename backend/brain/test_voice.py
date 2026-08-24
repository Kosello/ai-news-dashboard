from datetime import timedelta
from pathlib import Path
import tempfile
import wave
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from brain.models import Story
from brain.tts import (
    DAILY_MODEL,
    JETSON_MODELS,
    TTSUnavailableError,
    _build_jetson_remote_command,
    _concat_wavs,
    _generate_jetson_chunk,
    _split_jetson_text,
    generate_speech,
)
from brain.voice import (
    DAILY_TARGET_MAX_WORDS,
    DAILY_TARGET_MIN_WORDS,
    DAILY_USER,
    _top_stories,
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
                f'Recent story {index}',
                now - timedelta(hours=24 + index),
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
    def test_daily_prompt_has_agreed_duration_target(self):
        self.assertIn('two-to-three-minute', DAILY_USER)
        self.assertIn(f'{DAILY_TARGET_MIN_WORDS} to {DAILY_TARGET_MAX_WORDS} words', DAILY_USER)
        self.assertEqual(DAILY_MODEL, 'ella-v1-06b')

    def test_compose_daily_script_uses_bounded_current_stories(self):
        now = timezone.now()
        for index in range(4):
            make_story(f'Current story {index}', now - timedelta(hours=index + 1))

        class RecordingBrain:
            def __init__(self):
                self.user_prompt = ''

            def chat_json(self, system, user, **kwargs):
                self.user_prompt = user
                return {'script': 'A clear spoken briefing with enough detail.'}

        brain = RecordingBrain()
        script, stories = compose_daily_script(brain)

        self.assertEqual(len(stories), 4)
        self.assertEqual(script, 'A clear spoken briefing with enough detail.')
        self.assertIn('two-to-three-minute', brain.user_prompt)


class JetsonTtsTests(TestCase):
    def test_splitter_keeps_sentence_aligned_bounded_chunks(self):
        text = 'First sentence is here. Second sentence is also here. Third sentence closes the test.'
        chunks = _split_jetson_text(text, max_chars=80)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 80 for chunk in chunks))
        self.assertEqual(' '.join(chunks), text)

    def test_remote_command_passes_narration_via_stdin(self):
        command = _build_jetson_remote_command('kate-v1-06b', 'safe-name')

        self.assertEqual(command[0], 'ssh')
        self.assertIn('kate-v1-06b', command[-1])
        self.assertIn('safe-name', command[-1])
        self.assertNotIn('narration text', command[-1])

    def test_jetson_chunk_copies_and_validates_wav(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'chunk.wav'
            calls = []

            def fake_run(command, **kwargs):
                calls.append((command, kwargs))
                if command[0] == 'scp':
                    write_wav(Path(command[-1]))
                return type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()

            with patch('brain.tts.subprocess.run', side_effect=fake_run):
                metadata = _generate_jetson_chunk(
                    'Narration text.',
                    'kate-v1-06b',
                    'safe-name',
                    output,
                    60,
                )

            self.assertEqual(metadata['sample_rate'], 24_000)
            self.assertGreater(metadata['duration_seconds'], 0)
            self.assertEqual(calls[0][1]['input'], 'Narration text.')
            self.assertEqual(calls[0][0][0], 'ssh')
            self.assertEqual(calls[1][0][0], 'scp')

    def test_concat_rejects_incompatible_wav_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / 'first.wav'
            second = root / 'second.wav'
            output = root / 'joined.wav'
            write_wav(first, sample_rate=24_000)
            write_wav(second, sample_rate=16_000)

            with self.assertRaises(ValueError):
                _concat_wavs([first, second], output)

    def test_supported_model_validation_rejects_unknown_model(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(TTSUnavailableError):
                generate_speech('test', Path(directory) / 'test.wav', model='not-a-model')

    def test_pc_fallback_still_uses_workstation_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'fallback.wav'
            calls = []

            def fake_run(command, **kwargs):
                calls.append(command)
                write_wav(Path(command[command.index('--output') + 1]))
                return type(
                    'Result',
                    (),
                    {
                        'returncode': 0,
                        'stdout': '{"duration_seconds": 1.0}',
                        'stderr': '',
                    },
                )()

            with patch('brain.tts.tts_available', return_value=True), patch(
                'brain.tts.subprocess.run', side_effect=fake_run
            ):
                info = generate_speech('test', output, model='higgs')

            self.assertEqual(info['model'], 'higgs')
            self.assertEqual(len(calls), 1)
            self.assertIn('generate_workstation_tts.py', calls[0][1])

    def test_jetson_model_set_contains_selected_voices(self):
        self.assertEqual(JETSON_MODELS, {'kate-v1-06b', 'ella-v1-06b'})
