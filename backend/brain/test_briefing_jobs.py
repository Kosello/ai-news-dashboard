from datetime import timedelta
from unittest.mock import patch

from django.db.utils import OperationalError

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from brain.briefing_jobs import (
    BRIEFING_MAX_ATTEMPTS,
    acquire_worker_lease,
    claim_next_job,
    park_retryable_failure,
    recover_stale_jobs,
    transition_job,
    _with_sqlite_lock_retry,
)
from brain.models import BriefingChunk, BriefingJob, BriefingJobEvent, VoiceSummary


class BriefingJobModelTests(TestCase):
    def test_defaults_choices_and_deterministic_ordering(self):
        later = BriefingJob.objects.create(
            requested_minutes=30,
            idempotency_key='later',
        )
        earlier = BriefingJob.objects.create(
            requested_minutes=2,
            idempotency_key='earlier',
        )
        BriefingJob.objects.filter(pk=later.pk).update(
            requested_at=timezone.now() + timedelta(minutes=1)
        )

        self.assertEqual(list(BriefingJob.objects.values_list('pk', flat=True)), [earlier.pk, later.pk])
        self.assertEqual(earlier.kind, BriefingJob.Kind.DAILY)
        self.assertEqual(earlier.status, BriefingJob.Status.QUEUED)
        self.assertEqual(earlier.stage, BriefingJob.Stage.QUEUED)
        self.assertEqual([choice.value for choice in BriefingJob.RequestedMinutes], [2, 5, 15, 30])

    def test_active_idempotency_key_is_unique_but_terminal_key_can_be_reused(self):
        BriefingJob.objects.create(idempotency_key='same', status=BriefingJob.Status.QUEUED)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BriefingJob.objects.create(idempotency_key='same', status=BriefingJob.Status.RUNNING)

        BriefingJob.objects.filter(idempotency_key='same').update(status=BriefingJob.Status.FAILED)
        replacement = BriefingJob.objects.create(idempotency_key='same')
        self.assertIsNotNone(replacement.pk)

    def test_event_and_chunk_ordering_and_constraints(self):
        job = BriefingJob.objects.create(idempotency_key='ordered')
        second = BriefingJobEvent.objects.create(job=job, event_type='stage', sequence=2)
        first = BriefingJobEvent.objects.create(job=job, event_type='created', sequence=1)
        self.assertEqual(list(job.events.all()), [first, second])

        chunk_one = BriefingChunk.objects.create(
            job=job, ordinal=1, text='second', text_sha256='b' * 64
        )
        chunk_zero = BriefingChunk.objects.create(
            job=job, ordinal=0, text='first', text_sha256='a' * 64
        )
        self.assertEqual(list(job.chunks.all()), [chunk_zero, chunk_one])
        with self.assertRaises(IntegrityError), transaction.atomic():
            BriefingChunk.objects.create(
                job=job, ordinal=0, text='duplicate', text_sha256='c' * 64
            )

    def test_chunk_default_seeds_are_distinct_within_a_job(self):
        job = BriefingJob.objects.create(idempotency_key='unique-seeds')
        first = BriefingChunk.objects.create(job=job, ordinal=0, text='one', text_sha256='1' * 64)
        second = BriefingChunk.objects.create(job=job, ordinal=1, text='two', text_sha256='2' * 64)

        self.assertGreater(first.seed, 0)
        self.assertGreater(second.seed, 0)
        self.assertNotEqual(first.seed, second.seed)

    def test_event_history_cannot_be_changed_or_deleted_after_creation(self):
        job = BriefingJob.objects.create(idempotency_key='immutable-events')
        event = BriefingJobEvent.objects.create(job=job, event_type='created', sequence=1)

        event.message = 'rewritten'
        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()
        with self.assertRaises(ValidationError):
            BriefingJobEvent.objects.filter(pk=event.pk).update(message='bulk rewrite')
        with self.assertRaises(ValidationError):
            BriefingJobEvent.objects.filter(pk=event.pk).delete()

    def test_custom_kind_is_available_on_job_and_voice_summary(self):
        self.assertEqual(BriefingJob.Kind.CUSTOM, 'custom')
        self.assertEqual(VoiceSummary.Kind.CUSTOM, 'custom')
        job = BriefingJob.objects.create(
            kind=BriefingJob.Kind.CUSTOM,
            requested_minutes=15,
            idempotency_key='custom-kind',
            selected_story_ids=[1, 2, 3],
        )
        self.assertEqual(job.kind, 'custom')
        self.assertEqual(job.selected_story_ids, [1, 2, 3])

    def test_deep_dive_flag_defaults_false_on_job_and_voice_summary(self):
        job = BriefingJob.objects.create(
            kind=BriefingJob.Kind.CUSTOM,
            requested_minutes=15,
            idempotency_key='deep-default',
            selected_story_ids=[1, 2, 3],
        )
        self.assertFalse(job.deep_dive)
        summary = VoiceSummary.objects.create(
            kind=VoiceSummary.Kind.CUSTOM,
            title='Custom briefing',
            script='hello world',
        )
        self.assertFalse(summary.deep_dive)

    def test_deep_dive_flag_can_be_set_on_job_and_voice_summary(self):
        job = BriefingJob.objects.create(
            kind=BriefingJob.Kind.CUSTOM,
            requested_minutes=15,
            idempotency_key='deep-set',
            selected_story_ids=[1, 2, 3],
            deep_dive=True,
        )
        self.assertTrue(job.deep_dive)
        summary = VoiceSummary.objects.create(
            kind=VoiceSummary.Kind.CUSTOM,
            title='Deep dive',
            script='hello world',
            deep_dive=True,
        )
        self.assertTrue(summary.deep_dive)

    def test_stage_enum_exposes_explicit_resumable_pipeline_stages(self):
        stages = {choice.value for choice in BriefingJob.Stage}
        self.assertTrue({
            'queued', 'refreshing', 'selecting', 'composing', 'tts_planning',
            'tts_generating', 'validating', 'publishing', 'completed', 'failed', 'cancelled',
        }.issubset(stages))

    def test_job_models_are_registered_in_admin(self):
        self.assertTrue(admin.site.is_registered(BriefingJob))
        self.assertTrue(admin.site.is_registered(BriefingJobEvent))
        self.assertTrue(admin.site.is_registered(BriefingChunk))


class SQLiteLockRetryTests(TestCase):
    def test_locked_write_retries_with_bounded_backoff(self):
        calls = []

        def operation():
            calls.append(len(calls) + 1)
            if len(calls) < 3:
                raise OperationalError('database is locked')
            return 'written'

        with patch('brain.briefing_jobs.time.sleep') as sleep:
            result = _with_sqlite_lock_retry(operation, label='test_write')

        self.assertEqual(result, 'written')
        self.assertEqual(calls, [1, 2, 3])
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(all(call.args[0] > 0 for call in sleep.call_args_list))

    def test_non_lock_operational_errors_are_not_retried(self):
        operation = patch(
            'brain.briefing_jobs.time.sleep'
        )
        with operation as sleep, self.assertRaisesRegex(OperationalError, 'disk I/O'):
            _with_sqlite_lock_retry(
                lambda: (_ for _ in ()).throw(OperationalError('disk I/O error')),
                label='test_write',
            )
        sleep.assert_not_called()


class BriefingQueueTests(TestCase):
    def test_claim_is_fifo_and_uses_conditional_state_change(self):
        first = BriefingJob.objects.create(idempotency_key='first')
        second = BriefingJob.objects.create(idempotency_key='second')

        claimed = claim_next_job()

        self.assertEqual(claimed.pk, first.pk)
        claimed.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(claimed.status, BriefingJob.Status.RUNNING)
        self.assertIsNotNone(claimed.started_at)
        self.assertEqual(second.status, BriefingJob.Status.QUEUED)
        self.assertEqual(claimed.events.get().event_type, 'claimed')

    def test_claim_refuses_a_second_worker_while_first_lease_is_active(self):
        first = BriefingJob.objects.create(idempotency_key='single-worker-first')
        BriefingJob.objects.create(idempotency_key='single-worker-second')

        self.assertEqual(claim_next_job('worker-a').pk, first.pk)
        self.assertIsNone(claim_next_job('worker-b'))

    def test_active_worker_lease_prevents_live_work_from_being_recovered(self):
        job = BriefingJob.objects.create(
            idempotency_key='lease-protected',
            status=BriefingJob.Status.RUNNING,
            worker_id='worker-live',
            started_at=timezone.now() - timedelta(hours=2),
            heartbeat_at=timezone.now() - timedelta(hours=2),
        )
        self.assertTrue(acquire_worker_lease('worker-live'))

        self.assertEqual(recover_stale_jobs(stale_after=timedelta(minutes=1)), 0)
        job.refresh_from_db()
        self.assertEqual(job.status, BriefingJob.Status.RUNNING)

    def test_cancelled_job_cannot_be_overwritten_by_worker_transition(self):
        job = BriefingJob.objects.create(
            idempotency_key='cancel-terminal',
            status=BriefingJob.Status.CANCELLED,
            stage=BriefingJob.Stage.CANCELLED,
        )
        changed = transition_job(
            job.pk,
            status=BriefingJob.Status.FAILED,
            stage=BriefingJob.Stage.FAILED,
            worker_id='obsolete-worker',
            expected_statuses=[BriefingJob.Status.RUNNING],
            event_type='failed',
        )
        self.assertIsNone(changed)
        job.refresh_from_db()
        self.assertEqual(job.status, BriefingJob.Status.CANCELLED)
        self.assertEqual(job.stage, BriefingJob.Stage.CANCELLED)

    def test_stale_running_job_is_recovered_as_retrying(self):
        stale = BriefingJob.objects.create(
            idempotency_key='stale',
            status=BriefingJob.Status.RUNNING,
            started_at=timezone.now() - timedelta(hours=2),
        )
        fresh = BriefingJob.objects.create(
            idempotency_key='fresh-running',
            status=BriefingJob.Status.RUNNING,
            started_at=timezone.now(),
        )

        recovered = recover_stale_jobs(stale_after=timedelta(minutes=30))

        stale.refresh_from_db()
        fresh.refresh_from_db()
        self.assertEqual(recovered, 1)
        self.assertEqual(stale.status, BriefingJob.Status.RETRYING)
        self.assertEqual(stale.retry_count, 1)
        self.assertTrue(stale.retryable)
        self.assertEqual(stale.events.get().event_type, 'stale_recovered')
        self.assertEqual(fresh.status, BriefingJob.Status.RUNNING)

    def test_retryable_failure_is_parked_for_automatic_retry(self):
        job = BriefingJob.objects.create(
            idempotency_key='retry-park',
            status=BriefingJob.Status.FAILED,
            stage=BriefingJob.Stage.FAILED,
            retryable=True,
            retry_count=0,
        )
        parked = park_retryable_failure(job.pk)

        self.assertIsNotNone(parked)

        job.refresh_from_db()
        self.assertEqual(job.status, BriefingJob.Status.RETRYING)
        self.assertEqual(job.stage, BriefingJob.Stage.QUEUED)
        self.assertEqual(job.worker_id, '')
        self.assertIsNotNone(job.next_attempt_at)
        self.assertGreater(job.next_attempt_at, timezone.now())
        self.assertEqual(job.retry_count, 1)
        self.assertEqual(job.events.latest('sequence').event_type, 'retry_scheduled')

    def test_retryable_failure_stays_failed_after_max_attempts(self):
        job = BriefingJob.objects.create(
            idempotency_key='retry-max',
            status=BriefingJob.Status.FAILED,
            stage=BriefingJob.Stage.FAILED,
            retryable=True,
            retry_count=BRIEFING_MAX_ATTEMPTS,
        )
        parked = park_retryable_failure(job.pk)

        self.assertIsNone(parked)

        job.refresh_from_db()
        # Attempt budget exhausted: the failure stays terminal with its diagnosis.
        self.assertEqual(job.status, BriefingJob.Status.FAILED)
        self.assertIsNone(job.next_attempt_at)
        self.assertFalse(
            job.events.filter(event_type='retry_scheduled').exists(),
            'no retry may be scheduled once the attempt budget is exhausted',
        )



@override_settings(BRIEFING_JOBS_ENABLED=True)
class BriefingJobAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_post_returns_202_and_reuses_equivalent_active_job(self):
        first = self.client.post(
            '/api/briefing-jobs/', {'minutes': 5, 'refresh': False}, format='json'
        )
        second = self.client.post(
            '/api/briefing-jobs/', {'minutes': 5, 'refresh': False}, format='json'
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(first.data['id'], second.data['id'])
        self.assertFalse(first.data['reused'])
        self.assertTrue(second.data['reused'])
        self.assertEqual(BriefingJob.objects.count(), 1)

    @patch('brain.views.run_ingest')
    @patch('brain.voice.generate_daily_summary')
    def test_voice_post_delegates_to_job_creation_without_generating(self, generate, ingest):
        response = self.client.post(
            '/api/voice/', {'minutes': 15, 'refresh': True}, format='json'
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['status'], BriefingJob.Status.QUEUED)
        self.assertEqual(BriefingJob.objects.count(), 1)
        generate.assert_not_called()

    def test_collection_and_detail_return_queue_contract(self):
        job = BriefingJob.objects.create(idempotency_key='payload-contract')

        collection = self.client.get('/api/briefing-jobs/')
        detail = self.client.get(f'/api/briefing-jobs/{job.pk}/')

        self.assertEqual(collection.status_code, 200)
        self.assertEqual(collection.data['jobs'][0]['id'], str(job.pk))
        self.assertEqual(collection.data['jobs'][0]['queue_position'], 1)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data['requested_minutes'], 15)
        self.assertIn('available_actions', detail.data)

    def test_custom_post_returns_202_with_custom_job(self):
        response = self.client.post(
            '/api/briefing-jobs/',
            {'kind': 'custom', 'story_ids': [1, 2, 3]},
            format='json',
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['kind'], BriefingJob.Kind.CUSTOM)
        self.assertEqual(response.data['selected_story_ids'], [1, 2, 3])
        self.assertFalse(response.data['reused'])
        job = BriefingJob.objects.get()
        self.assertEqual(job.kind, BriefingJob.Kind.CUSTOM)
        self.assertEqual(job.selected_story_ids, [1, 2, 3])

    def test_custom_post_rejects_empty_story_ids(self):
        response = self.client.post(
            '/api/briefing-jobs/',
            {'kind': 'custom', 'story_ids': []},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_custom_post_rejects_non_list_story_ids(self):
        response = self.client.post(
            '/api/briefing-jobs/',
            {'kind': 'custom', 'story_ids': '1,2,3'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('story_ids', response.data['detail'])
        self.assertEqual(BriefingJob.objects.count(), 0)

    def test_cancel_retry_and_guarded_self_heal_transitions(self):
        active = BriefingJob.objects.create(idempotency_key='cancel-active')
        cancelled = self.client.post(f'/api/briefing-jobs/{active.pk}/cancel/', {}, format='json')
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.data['status'], BriefingJob.Status.CANCELLED)

        failed = BriefingJob.objects.create(
            idempotency_key='retry-failed',
            status=BriefingJob.Status.FAILED,
            stage=BriefingJob.Stage.FAILED,
            retryable=True,
        )
        resolved = self.client.post(
            f'/api/briefing-jobs/{failed.pk}/resolve/', {'action': 'self_heal'}, format='json'
        )
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.data['status'], BriefingJob.Status.RETRYING)
        self.assertEqual(resolved.data['retry_count'], 1)

        not_retryable = BriefingJob.objects.create(
            idempotency_key='no-retry',
            status=BriefingJob.Status.FAILED,
            stage=BriefingJob.Stage.FAILED,
            retryable=False,
        )
        blocked = self.client.post(
            f'/api/briefing-jobs/{not_retryable.pk}/resolve/', {'action': 'self_heal'}, format='json'
        )
        self.assertEqual(blocked.status_code, 409)


@override_settings(BRIEFING_JOBS_ENABLED=False)
class BriefingJobFeatureScopeTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_durable_job_endpoints_and_voice_post_are_dev_opt_in(self):
        jobs = self.client.post('/api/briefing-jobs/', {'minutes': 2}, format='json')
        voice = self.client.post('/api/voice/', {'minutes': 2}, format='json')
        self.assertEqual(jobs.status_code, 404)
        self.assertEqual(voice.status_code, 404)


class BriefingRoutingTests(TestCase):
    """Manual jobs default to PC routing; nightly cron jobs honor the env (Jetson)."""

    def test_job_has_tts_prefer_host_field_with_default_empty(self):
        job = BriefingJob.objects.create(
            requested_minutes=15, refresh=True, idempotency_key="routing-1"
        )
        self.assertEqual(job.tts_prefer_host, "")

    def test_create_manual_job_routes_pc(self):
        from brain.briefing_jobs import create_or_reuse_job
        with override_settings(BRIEFING_TTS_DEFAULT_MANUAL_HOST="pc"):
            job, reused = create_or_reuse_job(15, refresh=True, kind="daily")
        self.assertFalse(reused)
        self.assertEqual(job.kind, "daily")
        self.assertEqual(job.tts_prefer_host, "pc")

    def test_create_nightly_job_routes_from_env_default_jetson(self):
        from brain.briefing_jobs import create_or_reuse_job
        with override_settings(BRIEFING_TTS_DEFAULT_MANUAL_HOST="pc", BRIEFING_TTS_PREFER_HOST="jetson"):
            job, reused = create_or_reuse_job(15, refresh=True, kind="nightly")
        self.assertFalse(reused)
        self.assertEqual(job.kind, "nightly")
        self.assertEqual(job.tts_prefer_host, "jetson")

    def test_idempotency_key_distinguishes_kinds(self):
        from brain.briefing_jobs import briefing_idempotency_key
        a = briefing_idempotency_key(15, True, kind="daily")
        b = briefing_idempotency_key(15, True, kind="nightly")
        self.assertNotEqual(a, b)

    def test_pipeline_resolves_job_route_overriding_env(self):
        from brain.briefing_pipeline import resolve_tts_prefer_host
        job = BriefingJob.objects.create(
            requested_minutes=15, refresh=True, idempotency_key="routing-2",
            tts_prefer_host="pc",
        )
        with override_settings(BRIEFING_TTS_PREFER_HOST="jetson"):
            self.assertEqual(resolve_tts_prefer_host(job), "pc")
        job2 = BriefingJob.objects.create(
            requested_minutes=15, refresh=True, idempotency_key="routing-3",
            tts_prefer_host="",
        )
        with override_settings(BRIEFING_TTS_PREFER_HOST="jetson"):
            self.assertEqual(resolve_tts_prefer_host(job2), "jetson")

    def test_manual_setting_overrides_default_host(self):
        from brain.briefing_jobs import create_or_reuse_job
        from brain.models import Setting
        Setting.set('manual_briefing_tts_host', 'jetson')
        job, reused = create_or_reuse_job(15, refresh=True, kind="daily")
        self.assertFalse(reused)
        self.assertEqual(job.tts_prefer_host, "jetson")


class CustomJobCreationTests(TestCase):
    def test_create_custom_job_persists_kind_and_selected_story_ids(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        job, reused = create_or_reuse_custom_job([10, 20, 30])
        self.assertFalse(reused)
        self.assertEqual(job.kind, BriefingJob.Kind.CUSTOM)
        self.assertEqual(job.requested_minutes, 15)
        self.assertFalse(job.refresh)
        self.assertEqual(job.selected_story_ids, [10, 20, 30])
        self.assertEqual(job.status, BriefingJob.Status.QUEUED)

    def test_create_custom_job_reuses_equivalent_active_job(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        first, _ = create_or_reuse_custom_job([1, 2, 3])
        second, reused = create_or_reuse_custom_job([3, 2, 1])
        self.assertTrue(reused)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(BriefingJob.objects.count(), 1)

    def test_create_custom_job_rejects_empty_or_too_many_stories(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        with self.assertRaises(ValueError):
            create_or_reuse_custom_job([])
        with self.assertRaises(ValueError):
            create_or_reuse_custom_job(list(range(17)))

    def test_create_custom_job_coerces_string_ids_and_dedupes(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        job, reused = create_or_reuse_custom_job(['3', '1', '1', '2', '3'])
        self.assertFalse(reused)
        # Stored ids are ints, deduped, preserving first-seen order.
        self.assertEqual(job.selected_story_ids, [3, 1, 2])
        # A duplicate-only request reuses the same job (same coerced set).
        second, reused = create_or_reuse_custom_job(['1', '2', '3'])
        self.assertTrue(reused)
        self.assertEqual(second.pk, job.pk)
        self.assertEqual(BriefingJob.objects.count(), 1)

    def test_create_custom_job_rejects_non_integer_story_ids(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        with self.assertRaises(ValueError):
            create_or_reuse_custom_job(['1', 'not-an-int'])

    def test_create_custom_job_deep_sets_deep_dive_flag(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        job, reused = create_or_reuse_custom_job([10, 20, 30], deep=True)
        self.assertFalse(reused)
        self.assertTrue(job.deep_dive)
        self.assertEqual(job.kind, BriefingJob.Kind.CUSTOM)

    def test_create_custom_job_brief_and_deep_are_distinct_jobs(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        brief, _ = create_or_reuse_custom_job([1, 2, 3])
        deep, _ = create_or_reuse_custom_job([1, 2, 3], deep=True)
        self.assertFalse(brief.deep_dive)
        self.assertTrue(deep.deep_dive)
        self.assertNotEqual(brief.pk, deep.pk)
        self.assertEqual(BriefingJob.objects.count(), 2)

    def test_create_custom_job_deep_reuses_equivalent_active_deep_job(self):
        from brain.briefing_jobs import create_or_reuse_custom_job
        first, _ = create_or_reuse_custom_job([1, 2, 3], deep=True)
        second, reused = create_or_reuse_custom_job([3, 2, 1], deep=True)
        self.assertTrue(reused)
        self.assertEqual(first.pk, second.pk)
        self.assertTrue(second.deep_dive)
        self.assertEqual(BriefingJob.objects.count(), 1)


class CustomJobPipelineTests(TestCase):
    def test_custom_job_composes_from_given_ids_and_skips_daily_composer(self):
        from brain.briefing_jobs import claim_next_job, create_or_reuse_custom_job
        from brain.briefing_pipeline import execute_briefing_job
        from brain.models import Story
        now = timezone.now()
        stories = [
            Story.objects.create(
                title=f'Custom story {index}', summary=f'Summary {index}.',
                category='news', importance=0.5, decay='medium', published_at=now,
            )
            for index in range(3)
        ]
        create_or_reuse_custom_job([s.pk for s in stories])
        job = claim_next_job('worker-custom')
        self.assertIsNotNone(job)
        with patch('brain.briefing_pipeline.compose_custom_script', return_value='Custom script') as custom, \
             patch('brain.briefing_pipeline.compose_daily_script', side_effect=AssertionError('daily composer must not run for custom jobs')) as daily, \
             patch('brain.briefing_pipeline._plan_chunks', return_value=[]), \
             patch('brain.briefing_pipeline.open_briefing_tts_session'), \
             patch('brain.briefing_pipeline._publish', return_value=job):
            execute_briefing_job(job.pk, 'worker-custom')
        custom.assert_called_once()
        daily.assert_not_called()
        passed_stories = custom.call_args.args[0]
        self.assertEqual([s.pk for s in passed_stories], [s.pk for s in stories])
        job.refresh_from_db()
        self.assertEqual(job.script, 'Custom script')
        self.assertEqual(job.selected_story_ids, [s.pk for s in stories])
