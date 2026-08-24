import { useMemo, useState } from 'react'
import { CATEGORIES } from '../data/nodes'
import { useStore } from '../store'
import { VoteButtons } from './VoteButtons'

// Category colors — the frontend's single source of truth for theming.
export const CATEGORY_COLORS = CATEGORIES

function TrendCard({ trend }) {
  const setTrendFilter = useStore((state) => state.setTrendFilter)
  const trendFilter = useStore((state) => state.trendFilter)
  const active = trendFilter === trend.ids
  const values = trend.spark
  const points = values.map((value, index) => {
    const x = (index / (values.length - 1)) * 100
    const y = 26 - value * 22
    return `${x},${y}`
  }).join(' ')

  return (
    <button
      type="button"
      className={`trend-card ${active ? 'active' : ''}`}
      onClick={() => setTrendFilter(active ? null : trend.ids)}
    >
      <span className="trend-rank">▲</span>
      <span className="trend-copy">
        <strong>{trend.label}</strong>
        <small>{trend.ids.length} signals</small>
      </span>
      <svg className="trend-spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true">
        <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </button>
  )
}

export function TrendingPanel() {
  const stories = useStore((state) => state.stories)

  const trends = useMemo(() => {
    // Group stories by category, pick the top-importance story per category
    // as the "trending topic" — a simple, deterministic derivation.
    const byCategory = {}
    for (const story of stories) {
      if (!byCategory[story.category]) byCategory[story.category] = []
      byCategory[story.category].push(story)
    }
    return Object.entries(byCategory)
      .map(([category, items]) => {
        const top = [...items].sort((a, b) => b.importance - a.importance)[0]
        return {
          label: CATEGORIES[category]?.label || category,
          ids: items.slice(0, 5).map((s) => s.id),
          spark: [0.3, 0.5, 0.4, 0.7, 0.6, 0.8, 0.75, 0.9].map((v, i) => v + (top.importance - 0.5) * 0.1 * (i / 8)),
        }
      })
      .sort((a, b) => b.ids.length - a.ids.length)
      .slice(0, 5)
  }, [stories])

  if (trends.length === 0) return null

  return (
    <section className="panel trending-panel">
      <header className="panel-header">
        <span className="panel-title">TRENDING</span>
        <small>Momentum in the field</small>
      </header>
      <div className="trend-list">
        {trends.map((trend) => <TrendCard key={trend.label} trend={trend} />)}
      </div>
    </section>
  )
}

export function MustKnowPanel() {
  const stories = useStore((state) => state.stories)
  const openStory = useStore((state) => state.openStory)
  const top = [...stories].sort((a, b) => b.signal - a.signal).slice(0, 5)

  if (top.length === 0) return null

  return (
    <section className="panel mustknow-panel">
      <header className="panel-header">
        <span className="panel-title">MUST KNOW</span>
        <small>Highest signal right now</small>
      </header>
      <ol className="mustknow-list">
        {top.map((node, index) => {
          const category = CATEGORIES[node.category] || { color: '#7c8cff', label: node.category }
          return (
            <li key={node.id}>
              <button type="button" className="mustknow-row" onClick={() => openStory(node.id)}>
                <span className="mustknow-rank" style={{ color: category.color }}>{index + 1}</span>
                <span className="mustknow-copy">
                  <strong>{node.title}</strong>
                  <small>{node.summary}</small>
                </span>
                <span className="mustknow-meta">
                  <span className="signal-pill" style={{ '--cat-color': category.color }}>{node.signal}</span>
                  <span className="mustknow-time">{node.timeAgo}</span>
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

export function FeedPanel() {
  const { stories, searchQuery, searchCategory, trendFilter, openStory } = useStore()
  const [sortMode, setSortMode] = useState('signal')
  const [showFormula, setShowFormula] = useState(false)
  const settings = useStore((state) => state.settings)

  const nodes = useMemo(() => {
    let filtered = [...stories]
    if (trendFilter) filtered = filtered.filter((s) => trendFilter.includes(s.id))
    if (searchCategory) filtered = filtered.filter((s) => s.category === searchCategory)
    if (searchQuery) {
      const query = searchQuery.toLowerCase()
      filtered = filtered.filter((s) =>
        `${s.title} ${s.summary} ${s.source} ${s.sources?.map((x) => x.name).join(' ')}`.toLowerCase().includes(query),
      )
    }
    // Sort: signal (default), importance, date
    if (sortMode === 'importance') {
      filtered.sort((a, b) => b.importance - a.importance)
    } else if (sortMode === 'date') {
      filtered.sort((a, b) => new Date(b.published_at || 0) - new Date(a.published_at || 0))
    } else {
      filtered.sort((a, b) => b.signal - a.signal)
    }
    return filtered
  }, [stories, searchQuery, searchCategory, trendFilter, sortMode])

  return (
    <section className="panel feed-panel">
      <header className="panel-header">
        <span className="panel-title">SIGNAL FEED</span>
        <small>{nodes.length} of {stories.length} stories</small>
        <div className="feed-sort">
          <button
            type="button"
            className={`sort-btn ${sortMode === 'signal' ? 'active' : ''}`}
            onClick={() => setSortMode('signal')}
          >
            SIGNAL
          </button>
          <button
            type="button"
            className={`sort-btn ${sortMode === 'importance' ? 'active' : ''}`}
            onClick={() => setSortMode('importance')}
          >
            IMPORTANCE
          </button>
          <button
            type="button"
            className={`sort-btn ${sortMode === 'date' ? 'active' : ''}`}
            onClick={() => setSortMode('date')}
          >
            DATE
          </button>
          <button
            type="button"
            className="formula-btn"
            onClick={() => setShowFormula(!showFormula)}
            title="How is importance calculated?"
          >
            ?
          </button>
        </div>
      </header>
      {showFormula && settings?.signal_formula && (
        <div className="formula-popover">
          <strong>{settings.signal_formula.formula}</strong>
          <p>{settings.signal_formula.explanation}</p>
          <div className="formula-half-lives">
            {Object.entries(settings.signal_formula.half_lives).map(([key, value]) => (
              <span key={key}><b>{key}</b> {value}</span>
            ))}
          </div>
        </div>
      )}
      <div className="feed-list">
        {nodes.map((node) => {
          const category = CATEGORIES[node.category] || { color: '#7c8cff', label: node.category }
          const sourceCount = node.sources?.length || 0
          const matchKeywords = (node.matched || []).slice(0, 3)
          return (
            <div key={node.id} className={`feed-row-wrap ${node.feedback === 1 ? 'liked' : ''} ${node.feedback === -1 ? 'disliked' : ''}`}>
              <button type="button" className="feed-row" onClick={() => openStory(node.id)}>
                {node.thumbnail ? (
                  <span className="feed-thumb" style={{ backgroundImage: `url(${node.thumbnail})` }} />
                ) : (
                  <span
                    className="feed-thumb feed-thumb--placeholder"
                    style={{ '--cat-color': category.color }}
                    aria-hidden="true"
                  >
                    {node.title[0]}
                  </span>
                )}
                <span className="feed-body">
                  <span className="feed-kicker">
                    <span className="cat-dot" style={{ background: category.color }} />
                    <span style={{ color: category.color }}>{category.label}</span>
                    <span className="feed-source">{node.source}</span>
                    <span className="feed-time">{node.timeAgo}</span>
                  </span>
                  <strong className="feed-title">
                    {node.is_video && <span className="video-badge" title="YouTube video">▶</span>}
                    {node.research && <span className="research-badge" title="Deep research available">◈</span>}
                    {node.title}
                  </strong>
                  <span className="feed-summary">{node.summary}</span>
                  <span className="feed-meta">
                    <span className="signal-pill" style={{ '--cat-color': category.color }}>{node.signal}</span>
                    <span>{sourceCount} {sourceCount === 1 ? 'source' : 'sources'}</span>
                    {node.related?.length > 0 && <span>{node.related.length} related</span>}
                    {matchKeywords.length > 0 && (
                      <span className="match-badge" title="Why this ranks where it does">
                        matches: {matchKeywords.map((m) => m.keyword).join(', ')}
                      </span>
                    )}
                  </span>
                </span>
              </button>
              <VoteButtons story={node} compact />
            </div>
          )
        })}
        {nodes.length === 0 && (
          <div className="feed-empty">No signals match. Clear the filters to see the field.</div>
        )}
      </div>
    </section>
  )
}
