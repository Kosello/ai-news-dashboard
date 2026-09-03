from unittest.mock import Mock

from django.db.utils import OperationalError

from django.test import TestCase

from brain.job_errors import (
    SAFE_AUTOMATIC_ACTIONS,
    classify_job_error,
    diagnose_job_error,
    sanitize_error_details,
)
from brain.client import BrainError
from brain.models import BriefingJob


class JobErrorTests(TestCase):
    def test_classifies_jetson_timeout_as_retryable_with_resume_action(self):
        failure = classify_job_error(TimeoutError('Jetson TTS timed out after 600s'), stage='tts_generating')
        self.assertEqual(failure.code, 'JETSON_TIMEOUT')
        self.assertTrue(failure.retryable)
        self.assertIn('resume_chunks', failure.available_actions)

    def test_sanitizer_redacts_common_secret_key_names_and_free_form_values(self):
        clean = sanitize_error_details({
            'url': 'http://pi/wol?t=secret-value&access_token=other-secret',
            'command': 'ssh -i /run/secrets/pc-tts-key user@host',
            'token': 'abc123',
            'openai_api_key': 'sk-should-not-persist',
            'authorization': 'Bearer very-secret',
            'nested': {'access_token': 'nested-secret'},
            'log': 'OPENAI_API_KEY=sk-log-secret Authorization: Bearer header-secret',
        })
        rendered = str(clean)
        for secret in (
            'secret-value', 'other-secret', 'abc123', 'sk-should-not-persist',
            'very-secret', 'nested-secret', 'header-secret',
            '/run/secrets/pc-tts-key',
        ):
            self.assertNotIn(secret, rendered)
        self.assertIn('[REDACTED]', rendered)

    def test_llm_diagnosis_is_saved_but_system_facts_remain_authoritative(self):
        job = BriefingJob.objects.create(
            requested_minutes=30,
            idempotency_key='diagnosis-test',
            status=BriefingJob.Status.FAILED,
            stage=BriefingJob.Stage.TTS_GENERATING,
            error_code='JETSON_TIMEOUT',
            error_message='Chunk 8 timed out',
            error_details={'chunk': 8, 'total': 31},
            retryable=True,
        )
        brain = Mock()
        brain.chat_json.return_value = {
            'explanation': 'The Jetson exceeded the chunk timeout.',
            'likely_cause': 'Generation was slower than expected.',
            'evidence_used': ['chunk 8', 'timeout'],
            'solution_steps': ['Resume completed chunks on PC.'],
            'can_self_heal': True,
            'proposed_action': 'resume_on_pc',
            'question_for_user': 'Resume on PC?',
            'confidence': 0.8,
        }
        result = diagnose_job_error(job, brain=brain)
        job.refresh_from_db()
        self.assertEqual(result['proposed_action'], 'resume_on_pc')
        self.assertEqual(job.error_code, 'JETSON_TIMEOUT')
        self.assertEqual(job.llm_diagnosis['question_for_user'], 'Resume on PC?')
        self.assertFalse(job.llm_diagnosis['automatic_action_allowed'])

    def test_only_allowlisted_actions_are_automatic(self):
        self.assertIn('resume_chunks', SAFE_AUTOMATIC_ACTIONS)
        self.assertNotIn('modify_compose', SAFE_AUTOMATIC_ACTIONS)
        self.assertNotIn('touch_production', SAFE_AUTOMATIC_ACTIONS)


class DatabaseContentionClassificationTests(TestCase):
    def test_database_locked_is_retryable(self):
        from brain.job_errors import classify_job_error
        failure = classify_job_error(OperationalError('database is locked'), stage='waiting_for_moderation')
        self.assertEqual(failure.code, 'DATABASE_LOCKED')
        self.assertTrue(failure.retryable)
        self.assertIn('retry_stage', failure.available_actions)

    def test_generic_operational_error_is_retryable(self):
        from brain.job_errors import classify_job_error
        failure = classify_job_error(OperationalError('unable to open database file'), stage='composing')
        self.assertEqual(failure.code, 'DATABASE_LOCKED')
        self.assertTrue(failure.retryable)

    def test_other_db_errors_keep_generic_fallback(self):
        from brain.job_errors import classify_job_error
        failure = classify_job_error(RuntimeError('boom'), stage='composing')
        self.assertEqual(failure.code, 'GENERATION_FAILED')
        self.assertFalse(failure.retryable)


class BrainUnavailableClassificationTests(TestCase):
    def test_brain_503_is_retryable_with_retry_stage(self):
        failure = classify_job_error(
            BrainError('503 Server Error: Service Unavailable for url: https://192.168.1.3/hermes-brain/v1/chat/completions (attempt 1)'),
            stage='composing',
        )
        self.assertEqual(failure.code, 'BRAIN_UNAVAILABLE')
        self.assertTrue(failure.retryable)
        self.assertIn('retry_stage', failure.available_actions)

    def test_brain_502_and_504_are_retryable(self):
        for status_text in ('502 Bad Gateway', '504 Gateway Timeout'):
            failure = classify_job_error(
                BrainError(f'{status_text} for url: https://192.168.1.3/hermes-brain/v1/chat/completions (attempt 1)'),
                stage='composing',
            )
            self.assertEqual(failure.code, 'BRAIN_UNAVAILABLE', status_text)
            self.assertTrue(failure.retryable, status_text)

    def test_brain_rate_limit_429_is_retryable(self):
        failure = classify_job_error(
            BrainError('429 Client Error: Too Many Requests for url: https://192.168.1.3/hermes-brain/v1/chat/completions'),
            stage='composing',
        )
        self.assertEqual(failure.code, 'BRAIN_RATE_LIMITED')
        self.assertTrue(failure.retryable)

    def test_brain_connection_errors_are_retryable(self):
        for message in (
            'HTTPSConnectionPool(host=192.168.1.3, port=443): Max retries exceeded with url: /hermes-brain/v1/chat/completions',
            'all brain routes unavailable',
        ):
            failure = classify_job_error(Exception(message), stage='composing')
            self.assertEqual(failure.code, 'BRAIN_UNAVAILABLE', message)
            self.assertTrue(failure.retryable, message)

    def test_unrelated_5xx_text_is_not_misclassified_as_brain_error(self):
        failure = classify_job_error(Exception('500 Server Error from some other upstream'), stage='tts_generating')
        self.assertNotEqual(failure.code, 'BRAIN_UNAVAILABLE')


class UpstreamContentFailureTests(TestCase):
    def test_moderation_and_publication_failures_have_stable_codes(self):
        moderation = classify_job_error(RuntimeError("Moderation dispatch failed for ingest run 4"))
        publication = classify_job_error(RuntimeError("Story publication failed for ingest run 4"))
        timeout = classify_job_error(RuntimeError("Moderation timed out for ingest run 4"))

        self.assertEqual(moderation.code, "MODERATION_DISPATCH_FAILED")
        self.assertEqual(publication.code, "STORY_PUBLICATION_FAILED")
        self.assertEqual(timeout.code, "MODERATION_TIMEOUT")
        self.assertTrue(moderation.retryable)
        self.assertTrue(publication.retryable)
        self.assertTrue(timeout.retryable)
