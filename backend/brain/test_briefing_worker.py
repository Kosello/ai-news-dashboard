import wave
from django.utils import timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from brain.models import BriefingChunk, BriefingJob, IngestRun, Story, VoiceSummary
from brain.tts import TTSUnavailableError


def write_test_wav(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(24000)
        wav_file.writeframes(b'\x00\x00' * 2400)


@override_settings(BRIEFING_JOBS_ENABLED=True)
class BriefingWorkerTests(TestCase):
    @patch('brain.briefing_pipeline.open_briefing_tts_session')
    @patch('brain.briefing_pipeline.compose_daily_script')
    @patch('brain.briefing_pipeline.run_ingest')
    def test_once_publishes_only_after_chunks_are_valid(
        self, run_ingest, compose_daily_script, open_session
    ):
        compose_daily_script.return_value = ('First sentence. Second sentence.', [])
        run_ingest.return_value = IngestRun.objects.create(
            status=IngestRun.Status.DONE, finished_at=timezone.now()
        )

        def generate(text, output, model=None, timeout=None, seed=None):
            write_test_wav(Path(output))
            return {
                'duration_seconds': 0.1,
                'bytes': Path(output).stat().st_size,
                'model': model,
                'route': 'jetson',
                'host': 'jetson',
            }

        session = Mock()
        session.generate.side_effect = generate
        session.pc_was_online = False
        session.pc_woken_by_job = False
        open_session.return_value = session
        job = BriefingJob.objects.create(idempotency_key='worker-success', requested_minutes=2, refresh=True)

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            call_command('run_briefing_worker', '--once')

            job.refresh_from_db()
            self.assertEqual(job.status, BriefingJob.Status.COMPLETED)
            self.assertEqual(job.stage, BriefingJob.Stage.COMPLETED)
            self.assertIsNotNone(job.completed_summary)
            self.assertTrue(job.completed_summary.audio)
            self.assertTrue((Path(media_root) / job.completed_summary.audio.name).is_file())
            self.assertEqual(VoiceSummary.objects.count(), 1)
            self.assertTrue(BriefingChunk.objects.filter(job=job, status=BriefingChunk.Status.COMPLETED).exists())
            self.assertIn('published', list(job.events.values_list('event_type', flat=True)))
            run_ingest.assert_called_once()
            self.assertGreaterEqual(session.generate.call_count, 1)
            session.close.assert_called_once_with()

    @patch('brain.briefing_pipeline.diagnose_job_error')
    @patch('brain.briefing_pipeline.compose_daily_script', return_value=('A bounded test script.', []))
    @patch('brain.briefing_pipeline.open_briefing_tts_session')
    def test_once_records_typed_failure_without_creating_phantom_audio(
        self, open_session, compose_daily_script, diagnose
    ):
        session = Mock()
        session.generate.side_effect = TTSUnavailableError('Jetson TTS timed out after 41s')
        session.pc_was_online = False
        session.pc_woken_by_job = False
        open_session.return_value = session
        job = BriefingJob.objects.create(idempotency_key='worker-failure', requested_minutes=2, refresh=False)

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            call_command('run_briefing_worker', '--once')

        job.refresh_from_db()
        # Retryable failures now park in RETRYING for automatic retry; the factual
        # error fields, failed chunk, and diagnosis remain persisted on the row.
        self.assertEqual(job.status, BriefingJob.Status.RETRYING)
        self.assertEqual(job.stage, BriefingJob.Stage.QUEUED)
        self.assertEqual(job.error_code, 'JETSON_TIMEOUT')
        self.assertTrue(job.retryable)
        self.assertIsNotNone(job.next_attempt_at)
        self.assertIsNone(job.completed_summary)
        self.assertEqual(VoiceSummary.objects.count(), 0)
        chunk = BriefingChunk.objects.get(job=job)
        self.assertEqual(chunk.status, BriefingChunk.Status.FAILED)
        self.assertEqual(chunk.error_code, 'JETSON_TIMEOUT')
        self.assertTrue(chunk.error_message)
        diagnose.assert_called_once()
        event_types = list(job.events.values_list('event_type', flat=True))
        self.assertIn('chunk_failed', event_types)
        self.assertIn('failed', event_types)


@override_settings(BRIEFING_JOBS_ENABLED=True)
class CustomBriefingWorkerTests(TestCase):
    @patch('brain.briefing_pipeline.open_briefing_tts_session')
    @patch('brain.briefing_pipeline.compose_custom_script')
    def test_custom_job_publishes_custom_voice_summary_with_story_ids(
        self, compose_custom_script, open_session
    ):
        from brain.briefing_jobs import create_or_reuse_custom_job
        now = timezone.now()
        stories = [
            Story.objects.create(
                title=f'Custom story {index}', summary=f'Summary {index}.',
                category='news', importance=0.5, decay='medium', published_at=now,
            )
            for index in range(3)
        ]
        compose_custom_script.return_value = 'First custom sentence. Second custom sentence.'

        def generate(text, output, model=None, timeout=None, seed=None):
            write_test_wav(Path(output))
            return {
                'duration_seconds': 0.1,
                'bytes': Path(output).stat().st_size,
                'model': model,
                'route': 'jetson',
                'host': 'jetson',
            }

        session = Mock()
        session.generate.side_effect = generate
        session.pc_was_online = False
        session.pc_woken_by_job = False
        open_session.return_value = session
        job, _ = create_or_reuse_custom_job([s.pk for s in stories])

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            call_command('run_briefing_worker', '--once')

            job.refresh_from_db()
            self.assertEqual(job.status, BriefingJob.Status.COMPLETED)
            self.assertIsNotNone(job.completed_summary)
            summary = job.completed_summary
            self.assertEqual(summary.kind, VoiceSummary.Kind.CUSTOM)
            self.assertEqual(summary.story_ids, [s.pk for s in stories])
            self.assertEqual(summary.title, f'Custom briefing · {len(stories)} stories')
            self.assertTrue(summary.audio)
            self.assertTrue((Path(media_root) / summary.audio.name).is_file())
            self.assertEqual(VoiceSummary.objects.count(), 1)
            compose_custom_script.assert_called_once()

    @patch('brain.briefing_pipeline.open_briefing_tts_session')
    @patch('brain.briefing_pipeline.compose_custom_script')
    def test_deep_custom_job_composes_deep_and_publishes_deep_dive_summary(
        self, compose_custom_script, open_session
    ):
        from brain.briefing_jobs import create_or_reuse_custom_job
        now = timezone.now()
        stories = [
            Story.objects.create(
                title=f'Deep story {index}', summary=f'Summary {index}.',
                category='news', importance=0.5, decay='medium', published_at=now,
            )
            for index in range(3)
        ]
        compose_custom_script.return_value = 'First deep sentence. Second deep sentence.'

        def generate(text, output, model=None, timeout=None, seed=None):
            write_test_wav(Path(output))
            return {
                'duration_seconds': 0.1,
                'bytes': Path(output).stat().st_size,
                'model': model,
                'route': 'jetson',
                'host': 'jetson',
            }

        session = Mock()
        session.generate.side_effect = generate
        session.pc_was_online = False
        session.pc_woken_by_job = False
        open_session.return_value = session
        job, _ = create_or_reuse_custom_job([s.pk for s in stories], deep=True)

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            call_command('run_briefing_worker', '--once')

            job.refresh_from_db()
            self.assertEqual(job.status, BriefingJob.Status.COMPLETED)
            self.assertIsNotNone(job.completed_summary)
            summary = job.completed_summary
            self.assertEqual(summary.kind, VoiceSummary.Kind.CUSTOM)
            self.assertTrue(summary.deep_dive)
            self.assertEqual(summary.story_ids, [s.pk for s in stories])
            self.assertEqual(summary.title, f'Deep dive · {len(stories)} stories')
            self.assertTrue(summary.audio)
            self.assertTrue((Path(media_root) / summary.audio.name).is_file())
            self.assertEqual(VoiceSummary.objects.count(), 1)
            compose_custom_script.assert_called_once()
            self.assertEqual(compose_custom_script.call_args.kwargs.get('deep'), True)

    @patch('brain.briefing_pipeline.open_briefing_tts_session')
    @patch('brain.briefing_pipeline.compose_custom_script')
    def test_brief_custom_job_publishes_brief_title_and_deep_dive_false(
        self, compose_custom_script, open_session
    ):
        from brain.briefing_jobs import create_or_reuse_custom_job
        now = timezone.now()
        stories = [
            Story.objects.create(
                title=f'Brief story {index}', summary=f'Summary {index}.',
                category='news', importance=0.5, decay='medium', published_at=now,
            )
            for index in range(2)
        ]
        compose_custom_script.return_value = 'First brief sentence. Second brief sentence.'

        def generate(text, output, model=None, timeout=None, seed=None):
            write_test_wav(Path(output))
            return {
                'duration_seconds': 0.1,
                'bytes': Path(output).stat().st_size,
                'model': model,
                'route': 'jetson',
                'host': 'jetson',
            }

        session = Mock()
        session.generate.side_effect = generate
        session.pc_was_online = False
        session.pc_woken_by_job = False
        open_session.return_value = session
        job, _ = create_or_reuse_custom_job([s.pk for s in stories])

        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            call_command('run_briefing_worker', '--once')

            job.refresh_from_db()
            summary = job.completed_summary
            self.assertFalse(summary.deep_dive)
            self.assertEqual(summary.title, f'Custom briefing · {len(stories)} stories')
            compose_custom_script.assert_called_once()
            self.assertEqual(compose_custom_script.call_args.kwargs.get('deep'), False)
