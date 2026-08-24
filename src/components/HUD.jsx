import { useEffect, useMemo } from 'react'
import { CATEGORIES, NODES } from '../data/nodes'
import { useStore } from '../store'

export function HUD() {
  const {
    openSearch,
    toggleMinimap,
    toggleEdges,
    toggleMuted,
    requestHome,
    muted,
    showMinimap,
    showEdges,
    setSearchCategory,
    searchCategory,
    searchQuery,
    cameraPosition,
  } = useStore()

  const categoryCounts = useMemo(() => Object.keys(CATEGORIES).reduce((counts, key) => {
    counts[key] = NODES.filter((node) => node.category === key).length
    return counts
  }, {}), [])

  useEffect(() => {
    const onKey = (event) => {
      const tag = event.target?.tagName?.toLowerCase()
      if (tag === 'input' || tag === 'textarea') return
      if (event.key === '/' || event.code === 'KeyF') {
        event.preventDefault()
        openSearch()
      }
      if (event.code === 'KeyM') toggleMinimap()
      if (event.code === 'KeyX') toggleEdges()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [openSearch, toggleEdges, toggleMinimap])

  const filteredCount = NODES.filter((node) => {
    const categoryMatch = !searchCategory || node.category === searchCategory
    const query = searchQuery.trim().toLowerCase()
    const queryMatch = !query || `${node.title} ${node.summary} ${node.source}`.toLowerCase().includes(query)
    return categoryMatch && queryMatch
  }).length

  return (
    <div className="hud">
      <div className="hud-top">
        <div className="hud-brand">
          <div className="hud-logo-wrap"><span className="hud-logo">◉</span><i /></div>
          <div>
            <span className="hud-eyebrow">SYNAPSE / PROTOTYPE</span>
            <span className="hud-title">AI KNOWLEDGE SPACE</span>
          </div>
        </div>

        <div className="scan-status">
          <span className="scan-status-dot" />
          <div><strong>DEMO FIELD ACTIVE</strong><small>{NODES.length} signals · {filteredCount} visible</small></div>
        </div>

        <div className="brain-status">
          <span>BRAIN TARGET</span>
          <strong>DEEPSEEK V4 FLASH</strong>
          <small>0731 · API wiring pending</small>
        </div>
      </div>

      <div className="hud-side">
        <span className="hud-side-label">NAVIGATION</span>
        <div><kbd>WASD</kbd><span>move</span></div>
        <div><kbd>drag</kbd><span>orient</span></div>
        <div><kbd>scroll</kbd><span>thrust</span></div>
        <div><kbd>Q / E</kbd><span>descend / rise</span></div>
        <div><kbd>H</kbd><span>return home</span></div>
      </div>

      <div className="coordinate-readout">
        <span>POSITION</span>
        <strong>{cameraPosition.map((value) => value.toFixed(1)).join(' / ')}</strong>
      </div>

      <div className="center-reticle"><i /><i /><span /></div>

      <div className="hud-bottom">
        <div className="hud-cats">
          <button type="button" className={`cat-chip ${!searchCategory ? 'active' : ''}`} onClick={() => setSearchCategory(null)}>
            <span className="cat-chip-label">All</span><small>{NODES.length}</small>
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
              <span className="cat-chip-label">{category.label}</span>
              <small>{categoryCounts[key]}</small>
            </button>
          ))}
        </div>
        <div className="hud-tools">
          <button type="button" className="hud-btn" onClick={requestHome} title="Return home (H)"><span>⌂</span><small>HOME</small></button>
          <button type="button" className={`hud-btn ${showMinimap ? 'on' : ''}`} onClick={toggleMinimap} title="Minimap (M)"><span>⌖</span><small>MAP</small></button>
          <button type="button" className={`hud-btn ${showEdges ? 'on' : ''}`} onClick={toggleEdges} title="Connections (X)"><span>⧉</span><small>LINKS</small></button>
          <button type="button" className={`hud-btn ${muted ? '' : 'on'}`} onClick={toggleMuted} title="Sound"><span>{muted ? '◌' : '◉'}</span><small>AUDIO</small></button>
          <button type="button" className="hud-btn hud-btn--search" onClick={() => openSearch()} title="Search (/)"><span>⌕</span><small>SEARCH</small></button>
        </div>
      </div>
    </div>
  )
}
