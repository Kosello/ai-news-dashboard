import { useEffect } from 'react'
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
