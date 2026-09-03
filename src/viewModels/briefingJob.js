const ACTIVE_STATUSES = new Set(['queued', 'running', 'retrying'])

const STAGE_LABELS = {
  queued: 'Waiting in queue',
  refreshing: 'Refreshing news',
  waiting_for_moderation: 'Waiting for model review',
  waiting_for_publication: 'Publishing approved stories',
  selecting: 'Selecting stories',
  composing: 'Writing briefing',
  tts_planning: 'Planning audio route',
  validating: 'Validating audio',
  publishing: 'Publishing briefing',
}

export function isActiveBriefingJob(job) {
  return Boolean(job && ACTIVE_STATUSES.has(job.status))
}

function statusLabel(job) {
  if (job.status === 'completed') return 'Ready to play'
  if (job.status === 'failed') return 'Generation failed'
  if (job.status === 'cancelled') return 'Cancelled'
  if (job.stage === 'tts_generating' && job.progress_total) {
    return `Generating audio · chunk ${job.progress_current || 0} of ${job.progress_total}`
  }
  if (job.status === 'queued' && Number(job.queue_position) > 0) {
    return `Waiting in queue · position ${job.queue_position}`
  }
  return STAGE_LABELS[job.stage] || (job.status === 'retrying' ? 'Retrying safely' : 'Preparing briefing')
}

function routeLabel(route) {
  if (route === 'pc') return 'PC workstation'
  if (route === 'jetson') return 'NVIDIA Jetson'
  if (route === 'wol_pc') return 'Woken PC workstation'
  return 'Selecting route'
}

const LENGTH_NAMES = { 2: 'Short', 5: 'Medium', 15: 'Long', 30: 'Very long' }

export function briefingJobView(job) {
  if (!job) return null
  const current = Math.max(0, Number(job.progress_current) || 0)
  const total = Math.max(0, Number(job.progress_total) || 0)
  const progressPercent = total ? Math.min(100, Math.round((current / total) * 100)) : 0
  const diagnosis = job.diagnosis || job.llm_diagnosis || null
  return {
    id: job.id,
    active: isActiveBriefingJob(job),
    failed: job.status === 'failed',
    completed: job.status === 'completed',
    title: job.length_label
      ? `${job.length_label} briefing`
      : LENGTH_NAMES[Number(job.requested_minutes) || 15]
        ? `${LENGTH_NAMES[Number(job.requested_minutes) || 15]} briefing`
        : 'Daily briefing',
    statusLabel: statusLabel(job),
    progressPercent,
    routeLabel: routeLabel(job.route),
    queuePosition: Number(job.queue_position) || 0,
    canRetry: job.status === 'failed' && Boolean(job.retryable),
    canCancel: isActiveBriefingJob(job),
    canResolve: job.status === 'failed' && Boolean(diagnosis?.can_self_heal || job.available_actions?.length),
    error: job.error_code || job.error_message ? {
      code: job.error_code || 'GENERATION_FAILED',
      message: job.error_message || 'The briefing could not be generated.',
      stage: job.stage || '',
    } : null,
    diagnosis: diagnosis ? {
      explanation: diagnosis.explanation || '',
      likelyCause: diagnosis.likely_cause || '',
      steps: diagnosis.solution_steps || [],
      question: diagnosis.question_for_user || '',
      confidence: diagnosis.confidence,
    } : null,
  }
}


export function briefingJobOutcome(job) {
  if (!job) return { state: 'pending' }
  if (job.status === 'completed') {
    return { state: 'completed', summaryId: job.completed_summary_id ?? job.completed_summary?.id ?? null }
  }
  if (job.status === 'failed' || job.status === 'cancelled') {
    return { state: 'failed', message: job.error_message || (job.status === 'cancelled' ? 'Briefing generation was cancelled.' : 'Briefing generation failed.') }
  }
  return { state: 'pending' }
}
