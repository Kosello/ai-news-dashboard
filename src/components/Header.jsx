import { CATEGORIES } from '../data/nodes'
import { useStore } from '../store'

export function Header() {
  const {
    searchQuery, setSearchQuery, searchCategory, setSearchCategory, setTrendFilter,
    stories, openSettings, viewMode, setViewMode, refresh, refreshing,
    queue, openQueue, openStream, openInterests,
    generateVoice, voiceGenerating, voice,
    hunt, hunting,
  } = useStore()

  const categoryCounts = Object.keys(CATEGORIES).reduce((counts, key) => {
    counts[key] = stories.filter((story) => story.category === key).length
    return counts
  }, {})

  const pending = queue?.pending_count ?? 0

  return (
    <header className="app-header">
      <div className="brand">
        <span className="brand-mark">◉</span>
        <div>
          <span className="brand-eyebrow">SYNAPSE / COMMAND CENTER</span>
          <span className="brand-title">AI KNOWLEDGE SPACE</span>
        </div>
      </div>

      <div className="search-bar">
        <span className="search-icon">⌕</span>
        <input
          type="search"
          aria-label="Search the knowledge space"
          placeholder="Search signals…"
          value={searchQuery}
          onChange={(event) => setSearchQuery(event.target.value)}
        />
        {searchQuery && (
          <button type="button" className="search-clear" onClick={() => setSearchQuery('')} aria-label="Clear search">×</button>
        )}
      </div>

      <div className="header-status">
        <span className="status-dot" />
        <div>
          <strong>FIELD ACTIVE</strong>
          <small>{stories.length} signals · curated by DeepSeek V4 Flash</small>
        </div>
      </div>

      <button
        type="button"
        className="stream-btn"
        onClick={openStream}
        title="Live stream — watch the model moderate and the brain work"
      >
        <span className="stream-btn-dot" />
        <small>LIVE</small>
      </button>

      <button
        type="button"
        className={`queue-btn ${pending > 0 ? 'has-pending' : ''}`}
        onClick={openQueue}
        title="Moderation queue — signals awaiting model review"
      >
        <span className="queue-dot" />
        <small>QUEUE</small>
        <b className="queue-count">{pending > 0 ? pending : '0'}</b>
      </button>

      <button
        type="button"
        className={`hunt-btn ${hunting ? 'hunting' : ''}`}
        onClick={() => hunt()}
        disabled={hunting}
        title="Go hunting — search the web for interesting new AI things"
      >
        <span>{hunting ? '◌' : '⌖'}</span>
        <small>{hunting ? 'HUNTING' : 'GO HUNTING'}</small>
      </button>

      <button
        type="button"
        className={`refresh-btn ${refreshing ? 'refreshing' : ''}`}
        onClick={refresh}
        disabled={refreshing}
        title="Fetch latest signals now"
      >
        <span>{refreshing ? '◌' : '↻'}</span>
        <small>{refreshing ? 'SYNCING' : 'REFRESH'}</small>
      </button>

      <button
        type="button"
        className={`voice-btn ${voice?.daily ? 'has-voice' : ''}`}
        onClick={() => generateVoice('daily')}
        disabled={voiceGenerating}
        title="Generate today's spoken briefing"
      >
        <span>{voiceGenerating ? '◌' : '♪'}</span>
        <small>{voiceGenerating ? 'VOICING' : 'VOICE'}</small>
      </button>

      <button type="button" className="options-btn" onClick={openSettings} title="Options">
        <span>⚙</span>
        <small>OPTIONS</small>
      </button>

      <button type="button" className="learn-btn" onClick={openInterests} title="Your interest profile — teach the feed what you care about">
        <span>◉</span>
        <small>LEARN</small>
      </button>

      <div className="view-switch" role="tablist" aria-label="View mode">
        <button
          type="button"
          className={`view-btn ${viewMode === 'map' ? 'active' : ''}`}
          onClick={() => setViewMode('map')}
          title="Mindmap"
        >
          <span>⌗</span>
          <small>MAP</small>
        </button>
        <button
          type="button"
          className={`view-btn ${viewMode === 'list' ? 'active' : ''}`}
          onClick={() => setViewMode('list')}
          title="Feed list"
        >
          <span>☰</span>
          <small>LIST</small>
        </button>
      </div>

      <div className="cat-filters">
        <button
          type="button"
          className={`cat-chip ${!searchCategory ? 'active' : ''}`}
          onClick={() => { setSearchCategory(null); setTrendFilter(null) }}
        >
          All <small>{stories.length}</small>
        </button>
        {Object.entries(CATEGORIES).map(([key, category]) => (
          <button
            type="button"
            key={key}
            className={`cat-chip ${searchCategory === key ? 'active' : ''}`}
            style={{ '--cat-color': category.color }}
            onClick={() => setSearchCategory(searchCategory === key ? null : key)}
          >
            <span className="cat-dot" style={{ background: category.color }} />
            {category.label} <small>{categoryCounts[key] || 0}</small>
          </button>
        ))}
      </div>
    </header>
  )
}
