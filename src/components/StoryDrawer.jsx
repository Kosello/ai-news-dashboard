import { useEffect, useRef, useState } from 'react'
import { CATEGORIES } from '../data/nodes'
import { fetchStoryLogs } from '../api'
import { useStore } from '../store'
import { VoteButtons } from './VoteButtons'

function sourceKind(name) {
  const value = name.toLowerCase()
  if (value.includes('youtube') || value.includes('papers')) return 'VIDEO'
  if (value.includes('arxiv')) return 'PAPER'
  if (value.includes('reddit') || value.includes('localllama')) return 'SOCIAL'
  return 'ARTICLE'
}

export function StoryDrawer() {
  const focusedNodeId = useStore((state) => state.focusedNodeId)
  const closeStory = useStore((state) => state.closeStory)
  const openStory = useStore((state) => state.openStory)
  const stories = useStore((state) => state.stories)
  const voice = useStore((state) => state.voice)
  const generateVoice = useStore((state) => state.generateVoice)
  const voiceGenerating = useStore((state) => state.voiceGenerating)
  const node = stories.find((story) => story.id === focusedNodeId)
  const [logs, setLogs] = useState(null)
  const [logsOpen, setLogsOpen] = useState(false)
  const [storyPlaying, setStoryPlaying] = useState(false)
  const storyAudioRef = useRef(null)

  const storyBrief = node ? voice?.stories?.[node.id] : null

  // Load the brain's chat log when the drawer opens
  useEffect(() => {
    setLogs(null)
    setLogsOpen(false)
    setStoryPlaying(false)
    if (!focusedNodeId) return
    let cancelled = false
    fetchStoryLogs(focusedNodeId)
      .then((data) => {
        if (!cancelled) setLogs(data)
      })
      .catch(() => {
        if (!cancelled) setLogs([])
      })
    return () => { cancelled = true }
  }, [focusedNodeId])

  if (!node) return null

  const category = CATEGORIES[node.category] || { color: '#7c8cff', label: node.category }
  const related = (node.related || []).slice(0, 4)

  const toggleStoryPlay = () => {
    if (!storyBrief?.audio_url) return
    const audio = storyAudioRef.current
    if (!audio) return
    if (storyPlaying) {
      audio.pause()
      setStoryPlaying(false)
    } else {
      audio.play()
      setStoryPlaying(true)
    }
  }

  const handleStoryVoice = async () => {
    const ok = await generateVoice('story', node.id)
    if (ok) setStoryPlaying(false)
  }

  return (
    <div className="drawer-overlay" onClick={closeStory}>
      <aside className="story-drawer" onClick={(event) => event.stopPropagation()} style={{ '--cat-color': category.color }}>
        <header className="drawer-header">
          <button type="button" className="drawer-back" onClick={closeStory}>← Back to field</button>
          <span className="drawer-badge">AI SYNTHESIS · LIVE</span>
        </header>

        <div className="drawer-hero">
          {node.hero_thumbnail || node.thumbnail ? (
            <div
              className="drawer-thumb"
              style={{ backgroundImage: `url(${node.hero_thumbnail || node.thumbnail})` }}
            />
          ) : (
            <div
              className="drawer-thumb drawer-thumb--placeholder"
              style={{ '--cat-color': category.color }}
              aria-hidden="true"
            >
              {node.title[0]}
            </div>
          )}
          <div className="drawer-hero-copy">
            <div className="drawer-kicker">
              <span style={{ color: category.color }}>● {category.label}</span>
              <span>{node.source}</span>
              <span>{node.timeAgo}</span>
              {node.is_video && <span className="video-badge">▶ VIDEO</span>}
            </div>
            <h1>{node.title}</h1>
            <p>{node.summary}</p>
          </div>
        </div>

        {node.is_video && node.video_id && (
          <div className="video-embed">
            <iframe
              src={`https://www.youtube-nocookie.com/embed/${node.video_id}`}
              title={node.title}
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
              allowFullScreen
              loading="lazy"
            />
          </div>
        )}

        <div className="drawer-voice">
          {storyBrief?.audio_url ? (
            <>
              <button
                type="button"
                className={`drawer-voice-play ${storyPlaying ? 'playing' : ''}`}
                onClick={toggleStoryPlay}
                aria-label={storyPlaying ? 'Pause summary' : 'Play summary'}
              >
                {storyPlaying ? '❚❚' : '▶'}
              </button>
              <div className="drawer-voice-copy">
                <strong>VOICE SUMMARY</strong>
                <small>
                  {Math.round(storyBrief.duration_seconds)}s · {storyBrief.model}
                </small>
              </div>
              <audio
                ref={storyAudioRef}
                src={storyBrief.audio_url}
                onEnded={() => setStoryPlaying(false)}
                onPause={() => setStoryPlaying(false)}
                onPlay={() => setStoryPlaying(true)}
                preload="none"
              />
            </>
          ) : (
            <button
              type="button"
              className="drawer-voice-generate"
              onClick={handleStoryVoice}
              disabled={voiceGenerating}
            >
              {voiceGenerating ? '◌ GENERATING VOICE SUMMARY…' : '▶ GENERATE VOICE SUMMARY'}
            </button>
          )}
        </div>

        {node.research && (
          <div className="research-section">
            <div className="research-head">
              <span className="research-icon">◈</span>
              <strong>DEEP RESEARCH</strong>
              <small>{node.research.content_type === 'transcript' ? 'TRANSCRIPT ANALYZED' : 'FULL TEXT ANALYZED'}</small>
            </div>
            <p className="research-analysis">{node.research.analysis}</p>
            {node.research.key_facts?.length > 0 && (
              <ul className="research-facts">
                {node.research.key_facts.map((fact, index) => (
                  <li key={index}>{fact}</li>
                ))}
              </ul>
            )}
            {node.research.implications && (
              <p className="research-implications">
                <strong>Watch for:</strong> {node.research.implications}
              </p>
            )}
          </div>
        )}

        <div className="drawer-stats">
          <div><span>Signal</span><strong>{node.signal}</strong></div>
          <div><span>Coverage</span><strong>{node.sources?.length || 0}</strong><small>sources</small></div>
          <div><span>Persistence</span><strong>{node.decay}</strong><small>decay profile</small></div>
        </div>

        <div className="drawer-learn">
          <div className="drawer-learn-head">
            <span>TEACH THE BRAIN</span>
            <small>Your votes tune the feed</small>
          </div>
          {(node.keywords || []).length > 0 && (
            <div className="drawer-keywords">
              {node.keywords.slice(0, 6).map((keyword) => (
                <span key={keyword} className="keyword-chip">{keyword}</span>
              ))}
            </div>
          )}
          <VoteButtons story={node} />
        </div>

        <section className="drawer-section">
          <div className="drawer-section-head">
            <span>SOURCE CONSTELLATION</span>
            <small>Original links · no walled garden</small>
          </div>
          <div className="source-list">
            {(node.sources || []).map((source, index) => (
              <a key={`${source.name}-${index}`} className="source-row" href={source.url} target="_blank" rel="noreferrer">
                <span className="source-favicon">{source.name[0]}</span>
                <span className="source-copy"><strong>{source.name}</strong><small>{sourceKind(source.name)}</small></span>
                <span className="source-open">OPEN ↗</span>
              </a>
            ))}
          </div>
        </section>

        {related.length > 0 && (
          <section className="drawer-section">
            <div className="drawer-section-head">
              <span>RELATED SIGNALS</span>
              <small>Follow a synapse</small>
            </div>
            <div className="related-list">
              {related.map((relatedNode) => (
                <button
                  type="button"
                  key={relatedNode.id}
                  style={{ '--related-color': CATEGORIES[relatedNode.category]?.color || '#7c8cff' }}
                  onClick={() => openStory(relatedNode.id)}
                >
                  <i />
                  <span>{relatedNode.title}</span>
                  <small>{CATEGORIES[relatedNode.category]?.label || relatedNode.category}</small>
                  <b>→</b>
                </button>
              ))}
            </div>
          </section>
        )}

        <section className="drawer-section">
          <div className="drawer-section-head">
            <span>RESEARCH LOG</span>
            <small>The brain's raw chat output</small>
            <button
              type="button"
              className="log-toggle"
              onClick={() => setLogsOpen(!logsOpen)}
              disabled={!logs || logs.length === 0}
            >
              {logsOpen ? 'HIDE' : 'SHOW'}
            </button>
          </div>
          {logsOpen && logs && logs.length > 0 && (
            <div className="log-window">
              {logs.map((log, index) => (
                <div key={index} className={`log-entry ${log.ok ? '' : 'log-entry--error'}`}>
                  <div className="log-entry-head">
                    <span className={`log-stage log-stage--${log.stage}`}>{log.stage.toUpperCase()}</span>
                    <span className="log-duration">{log.duration_ms}ms</span>
                    {!log.ok && <span className="log-error">FAILED</span>}
                  </div>
                  <details>
                    <summary>System prompt</summary>
                    <pre>{log.system_prompt}</pre>
                  </details>
                  <details>
                    <summary>User prompt</summary>
                    <pre>{log.user_prompt}</pre>
                  </details>
                  <details open>
                    <summary>Response</summary>
                    <pre>{log.response || log.error}</pre>
                  </details>
                </div>
              ))}
            </div>
          )}
          {logsOpen && (!logs || logs.length === 0) && (
            <div className="log-empty">No brain calls recorded for this story yet.</div>
          )}
        </section>
      </aside>
    </div>
  )
}
