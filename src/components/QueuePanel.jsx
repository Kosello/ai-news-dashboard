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
  const reviewing = queue?.reviewing_count ?? 0
  const publishing = (queue?.publication_queued_count ?? 0) + (queue?.publication_running_count ?? 0)
  const preview = queue?.preview ?? []
  const lastStage = queue?.last_activity_stage ? STAGE_LABELS[queue.last_activity_stage] : null
  const activeWork = pending + reviewing + publishing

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
