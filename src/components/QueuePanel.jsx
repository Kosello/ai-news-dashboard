import { useEffect, useState } from 'react'
import { useStore } from '../store'

const STAGE_LABELS = {
  classify: 'Classify',
  summarize: 'Summarize',
  research: 'Deep research',
}

function timeAgo(iso) {
  if (!iso) return 'never'
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000))
  if (seconds < 60) return 'just now'
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.floor(hours / 24)}d ago`
}

const STATE_LABELS = {
  none: 'Idle',
  waiting: 'Waiting for model review',
  blocked: 'Blocked — needs operator',
  failed: 'Failed',
  moderated: 'Moderated',
}

const LENGTH_NAMES = { 2: 'Short', 5: 'Medium', 15: 'Long', 30: 'Very long' }

const GEN_STAGE_LABELS = {
  queued: 'Waiting in queue',
  refreshing: 'Refreshing news feeds',
  waiting_for_moderation: 'Waiting for model review',
  waiting_for_publication: 'Publishing approved stories',
  selecting: 'Selecting stories',
  composing: 'Writing briefing script',
  tts_planning: 'Planning audio route',
  tts_generating: 'Generating audio',
  validating: 'Validating audio',
  publishing: 'Publishing briefing',
}

const GEN_STAGE_ORDER = [
  'refreshing', 'waiting_for_moderation', 'waiting_for_publication',
  'selecting', 'composing', 'tts_planning', 'tts_generating', 'validating', 'publishing',
]

function genStageLabel(job) {
  if (job.stage === 'tts_generating' && job.progress_total > 0) {
    return `Generating audio · chunk ${job.progress_current || 0} of ${job.progress_total}`
  }
  return GEN_STAGE_LABELS[job.stage] || job.stage || 'Preparing'
}

function heartbeatIsStale(job) {
  if (!job.heartbeat_at) return true
  const ageMs = Date.now() - new Date(job.heartbeat_at).getTime()
  return Number.isFinite(ageMs) && ageMs > 12 * 60 * 1000
}

function genWaitingOn(job) {
  const content = job.content
  if (!content) return null
  if (content.pending > 0 || content.reviewing > 0) {
    const bits = []
    if (content.pending) bits.push(`${content.pending} awaiting review`)
    if (content.reviewing) bits.push(`${content.reviewing} reviewing`)
    return `Model review · ${bits.join(' · ')}`
  }
  if (content.publication_pending > 0) {
    return `Story publication · ${content.publication_pending} publishing`
  }
  return null
}

function genElapsedLabel(requestedAt) {
  if (!requestedAt) return null
  return timeAgo(requestedAt)
}

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      className="queue-copy-btn"
      onClick={async () => {
        try { await navigator.clipboard.writeText(text) } catch { /* clipboard unavailable */ }
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      }}
      aria-label="Copy error"
    >{copied ? 'copied' : 'copy'}</button>
  )
}

export function QueuePanel() {
  const { queue, queueOpen, closeQueue, loadQueue } = useStore()

  useEffect(() => {
    if (queueOpen) loadQueue()
  }, [queueOpen, loadQueue])

  if (!queueOpen) return null

  const pending = queue?.pending_count ?? 0
  const livePending = queue?.pending_live_count ?? null
  const backlogPending = queue?.pending_backlog_count ?? null
  const reviewing = queue?.reviewing_count ?? 0
  const publishing = (queue?.publication_queued_count ?? 0) + (queue?.publication_running_count ?? 0)
  const preview = queue?.preview ?? []
  const lastStage = queue?.last_activity_stage ? STAGE_LABELS[queue.last_activity_stage] : null
  const activeWork = pending + reviewing + publishing
  const generationJobs = queue?.generation?.jobs ?? []
  const resumeGeneration = useStore((s) => s.resumeGeneration)
  const generationActive = generationJobs.length > 0

  return (
    <div className="queue-overlay" onClick={closeQueue}>
      <aside className="queue-panel" onClick={(event) => event.stopPropagation()}>
        <header className="queue-header">
          <h2>MODERATION QUEUE</h2>
          <button type="button" className="queue-close" onClick={closeQueue} aria-label="Close queue">×</button>
        </header>

        <div className="queue-summary">
          <div className="queue-summary-count">
            <b>{pending}</b>
            <small>awaiting review</small>
            {livePending !== null && backlogPending !== null && backlogPending > 0 && (
              <small className="queue-backlog-note">{livePending} live · {backlogPending} frozen backlog</small>
            )}
            {(reviewing > 0 || publishing > 0) && <small>{reviewing} reviewing · {publishing} publishing</small>}
          </div>
          <div className="queue-summary-meta">
            <span className="queue-live-dot" />
            <div>
              <strong>MODEL MODERATION ACTIVE</strong>
              <small>
                {lastStage
                  ? `Last brain activity: ${lastStage} · ${timeAgo(queue?.last_activity_at)}`
                  : 'No brain activity yet'}
              </small>
            </div>
          </div>
        </div>

        {generationActive && (
          <div className="queue-generation">
            <div className="queue-generation-head">
              <span className="eyebrow">AUDIO GENERATION</span>
              <small>{generationJobs.length} job{generationJobs.length === 1 ? '' : 's'} in pipeline</small>
            </div>
            {generationJobs.map((job) => {
              const onJobResume = () => resumeGeneration(job.id)
              const waitingOn = genWaitingOn(job)
              const stepIndex = GEN_STAGE_ORDER.indexOf(job.stage)
              return (
                <div key={job.id} className={`queue-gen-job queue-gen-job--${job.status}`}>
                  <div className="queue-gen-job__top">
                    <strong>{job.length_label || LENGTH_NAMES[job.requested_minutes] || 'Briefing'}</strong>
                    <small>{genStageLabel(job)}</small>
                  </div>
                  {(job.status === 'running' && heartbeatIsStale(job)) && (
                    <button
                      type="button"
                      className="queue-gen-job__resume"
                      onClick={() => onJobResume()}
                    >
                      Resume stalled job
                    </button>
                  )}
                  {job.progress_total > 0 && (
                    <div className="queue-gen-job__progress" role="progressbar"
                      aria-valuemin="0" aria-valuemax={job.progress_total} aria-valuenow={job.progress_current || 0}>
                  <span style={{ width: `${Math.min(100, Math.round(((job.progress_current || 0) / job.progress_total) * 100))}%` }} />
                </div>
                  )}
                  {waitingOn && (
                    <small className="queue-gen-job__waiting">waiting on: {waitingOn}</small>
                  )}
                  <div className="queue-gen-job__meta">
                    {job.ingest_run_id && <small>news run #{job.ingest_run_id}</small>}
                    <small>queued {timeAgo(job.requested_at)}</small>
                    {job.retry_count > 0 && <small>retry #{job.retry_count}</small>}
                    {job.route && <small>route: {job.route}</small>}
                    {job.next_attempt_at && <small>next attempt {timeAgo(job.next_attempt_at)}</small>}
                  </div>
                  {stepIndex >= 0 && (
                    <ol className="queue-gen-job__steps">
                      {GEN_STAGE_ORDER.map((stage, i) => (
                        <li key={stage} aria-current={stage === job.stage ? 'step' : undefined}
                          className={i < stepIndex ? 'done' : i === stepIndex ? 'now' : ''}>
                          {GEN_STAGE_LABELS[stage]}
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )
            })}
            <div className="queue-note">
              A 15–30 min briefing first refreshes news, waits for model review of that run's signals, publishes the approved stories, then writes the script and generates audio chunk by chunk.
            </div>
          </div>
        )}

        {queue?.moderation && (
          <div className="queue-moderation">
            <div className="queue-moderation-row">
              <span className={`queue-state queue-state--${queue.moderation.state}`}>
                {STATE_LABELS[queue.moderation.state] || queue.moderation.state}
              </span>
              {queue.moderation.batch_status && <small>batch: {queue.moderation.batch_status}{queue.moderation.batch_error_code ? ` (${queue.moderation.batch_error_code})` : ''}</small>}
              <small>attempts: {queue.moderation.attempts}</small>
              {queue.moderation.retry_at && <small>retry {timeAgo(queue.moderation.retry_at) === 'just now' ? 'soon' : timeAgo(queue.moderation.retry_at)}</small>}
            </div>
            {queue.briefing_waiting_on && (
              <small className="queue-waiting">briefing waiting on: {queue.briefing_waiting_on}</small>
            )}
            {queue.moderation.error && (
              <div className="queue-note queue-note--error" role="alert">
                <code className="queue-error-text">{queue.moderation.error}</code>
                <CopyButton text={queue.moderation.error} />
              </div>
            )}
          </div>
        )}

        {activeWork === 0 ? (
          <div className="queue-empty">
            <span>✓</span>
            <p>Queue is clear — every signal has been reviewed.</p>
          </div>
        ) : (
          <>
            <div className="queue-note">
              The moderation worker reviews bounded batches. Approval queues Story publication; deep research runs afterward and does not block the briefing.
            </div>
            {queue?.last_dispatch_error && <div className="queue-note queue-note--error" role="alert">{queue.last_dispatch_error}</div>}
            <ul className="queue-list">
              {preview.map((signal) => (
                <li key={signal.id} className="queue-item">
                  <span className="queue-item-source">{signal.source}</span>
                  <div className="queue-item-copy">
                    <strong>{signal.title}</strong>
                    {signal.author && <small>{signal.author}</small>}
                  </div>
                  <span className="queue-item-time">{timeAgo(signal.published_at)}</span>
                </li>
              ))}
            </ul>
            {pending > preview.length && (
              <div className="queue-more">+ {pending - preview.length} more waiting…</div>
            )}
          </>
        )}
      </aside>
    </div>
  )
}
