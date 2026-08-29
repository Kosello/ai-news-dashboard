import test from 'node:test'
import assert from 'node:assert/strict'
import { briefingJobView, briefingJobOutcome, isActiveBriefingJob } from '../src/viewModels/briefingJob.js'

test('briefingJobView exposes selected length, stage and bounded progress', () => {
  assert.deepEqual(briefingJobView({
    id: 'abc', requested_minutes: 30, status: 'running', stage: 'tts_generating',
    progress_current: 8, progress_total: 31, route: 'jetson', queue_position: 0,
  }), {
    id: 'abc', active: true, failed: false, completed: false,
    title: 'Around 30 min briefing', statusLabel: 'Generating audio · chunk 8 of 31',
    progressPercent: 26, routeLabel: 'NVIDIA Jetson', queuePosition: 0,
    canRetry: false, canCancel: true, canResolve: false,
    error: null, diagnosis: null,
  })
})

test('briefingJobView keeps system facts and AI diagnosis distinct on failure', () => {
  const view = briefingJobView({
    id: 'failed', requested_minutes: 15, status: 'failed', stage: 'tts_generating',
    error_code: 'JETSON_TIMEOUT', error_message: 'Chunk timed out after 600 seconds',
    retryable: true,
    diagnosis: { explanation: 'The Jetson was too slow for this chunk.', solution_steps: ['Resume on PC'], question_for_user: 'Resume on PC?', can_self_heal: true },
  })
  assert.equal(view.failed, true)
  assert.equal(view.error.code, 'JETSON_TIMEOUT')
  assert.equal(view.error.message, 'Chunk timed out after 600 seconds')
  assert.equal(view.diagnosis.explanation, 'The Jetson was too slow for this chunk.')
  assert.equal(view.diagnosis.question, 'Resume on PC?')
  assert.equal(view.canRetry, true)
  assert.equal(view.canResolve, true)
})

test('only non-terminal jobs are active', () => {
  assert.equal(isActiveBriefingJob({ status: 'queued' }), true)
  assert.equal(isActiveBriefingJob({ status: 'retrying' }), true)
  assert.equal(isActiveBriefingJob({ status: 'completed' }), false)
  assert.equal(isActiveBriefingJob({ status: 'failed' }), false)
  assert.equal(isActiveBriefingJob(null), false)
})


test('briefingJobOutcome distinguishes queued, completed, and failed jobs', () => {
  assert.deepEqual(briefingJobOutcome({ status: 'queued' }), { state: 'pending' })
  assert.deepEqual(briefingJobOutcome({ status: 'completed', completed_summary_id: 42 }), { state: 'completed', summaryId: 42 })
  assert.deepEqual(briefingJobOutcome({ status: 'failed', error_message: 'No fresh stories' }), { state: 'failed', message: 'No fresh stories' })
})


test('briefingJobView labels upstream moderation waits as non-audio work', () => {
  const view = briefingJobView({
    id: 'waiting', requested_minutes: 15, status: 'retrying', stage: 'waiting_for_moderation',
    ingest_run_id: 639, next_attempt_at: '2026-08-29T08:00:00Z', queue_position: 0,
  })
  assert.equal(view.statusLabel, 'Waiting for Hermes review')
  assert.equal(view.progressPercent, 0)
  assert.equal(view.canCancel, true)
})
