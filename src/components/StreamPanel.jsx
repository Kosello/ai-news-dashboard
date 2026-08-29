import { useEffect, useRef, useState } from 'react'
import { useStore } from '../store'

const STAGE_META = {
  moderate: { label: 'MODERATION', icon: '⚖', color: '#fbbf24' },
  classify: { label: 'CLASSIFY', icon: '⌗', color: '#7c8cff' },
  summarize: { label: 'SUMMARIZE', icon: '✎', color: '#34d399' },
  research: { label: 'DEEP RESEARCH', icon: '◉', color: '#c084fc' },
}

function timeAgo(iso) {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000))
  if (seconds < 5) return 'now'
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function formatDuration(ms) {
  if (!ms) return ''
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

export function StreamPanel() {
  const { streamOpen, streamEvents, closeStream, loadStream } = useStore()
  const [error, setError] = useState(null)
  const listRef = useRef(null)
  const newestRef = useRef(null)

  // Initial load + polling while open
  useEffect(() => {
    if (!streamOpen) return undefined
    let cancelled = false
    let timer = null

    const poll = async () => {
      try {
        const since = newestRef.current
        const data = await loadStream(since)
        if (cancelled) return
        if (data?.events?.length) {
          newestRef.current = data.events[0].created_at
        }
        setError(null)
      } catch (err) {
        if (!cancelled) setError(String(err.message || err))
      }
    }

    poll()
    timer = setInterval(poll, 3000)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [streamOpen, loadStream])

  // Keep the newest event pinned at the top
  useEffect(() => {
    if (streamOpen && listRef.current) listRef.current.scrollTop = 0
  }, [streamEvents, streamOpen])

  if (!streamOpen) return null

  return (
    <div className="stream-overlay" onClick={closeStream}>
      <aside className="stream-panel" onClick={(event) => event.stopPropagation()}>
        <header className="stream-header">
          <div className="stream-title">
            <span className="stream-live-dot" />
            <h2>LIVE ACTIVITY</h2>
          </div>
          <button type="button" className="stream-close" onClick={closeStream} aria-label="Close stream">×</button>
        </header>

        <div className="stream-sub">
          <span className="stream-sub-dot" />
          <small>Model moderation + brain pipeline — live</small>
        </div>

        {error && <div className="stream-error">Stream error: {error}</div>}

        <div className="stream-list" ref={listRef}>
          {streamEvents.length === 0 && !error && (
            <div className="stream-empty">
              <span>◌</span>
              <p>No activity yet — the stream updates as the model moderates and the brain works.</p>
            </div>
          )}
          {streamEvents.map((event) => {
            const meta = STAGE_META[event.stage] || { label: event.stage.toUpperCase(), icon: '•', color: '#8b93ad' }
            const title = event.story?.title || event.signal?.title || '(no title)'
            const source = event.signal?.source
            const decision = event.decision
            return (
              <div key={event.id} className="stream-item">
                <span className="stream-item-icon" style={{ color: meta.color, borderColor: `${meta.color}55` }}>
                  {meta.icon}
                </span>
                <div className="stream-item-body">
                  <div className="stream-item-top">
                    <span className="stream-item-stage" style={{ color: meta.color }}>{meta.label}</span>
                    {decision && (
                      <span className={`stream-decision ${decision}`}>
                        {decision === 'approve' ? '✓ APPROVED' : '✕ REJECTED'}
                      </span>
                    )}
                    {!decision && !event.ok && <span className="stream-decision reject">✕ FAILED</span>}
                    <span className="stream-item-time">{timeAgo(event.created_at)}</span>
                  </div>
                  <strong className="stream-item-title">{title}</strong>
                  <div className="stream-item-meta">
                    {source && <span className="stream-item-source">{source}</span>}
                    {formatDuration(event.duration_ms) && (
                      <span className="stream-item-duration">{formatDuration(event.duration_ms)}</span>
                    )}
                    {event.error && <span className="stream-item-error">{event.error}</span>}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      </aside>
    </div>
  )
}
