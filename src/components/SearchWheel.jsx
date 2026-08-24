import { useEffect, useMemo, useRef } from 'react'
import { CATEGORIES, NODES } from '../data/nodes'
import { useStore } from '../store'

export function SearchWheel() {
  const {
    searchOpen,
    closeSearch,
    clearFilters,
    setSearchQuery,
    setSearchCategory,
    searchQuery,
    searchCategory,
    searchAnchor,
  } = useStore()
  const inputRef = useRef(null)

  useEffect(() => {
    if (!searchOpen) return undefined
    const focusTimer = window.setTimeout(() => inputRef.current?.focus(), 70)
    const onKey = (event) => {
      if (event.key === 'Escape') closeSearch()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.clearTimeout(focusTimer)
      window.removeEventListener('keydown', onKey)
    }
  }, [closeSearch, searchOpen])

  const resultCount = useMemo(() => {
    const query = searchQuery.trim().toLowerCase()
    return NODES.filter((node) => {
      const queryMatch = !query || `${node.title} ${node.summary} ${node.source}`.toLowerCase().includes(query)
      const categoryMatch = !searchCategory || node.category === searchCategory
      return queryMatch && categoryMatch
    }).length
  }, [searchCategory, searchQuery])

  if (!searchOpen) return null

  const categories = Object.entries(CATEGORIES)
  const radius = Math.min(210, window.innerWidth * 0.32, window.innerHeight * 0.32)
  const x = Math.max(radius + 18, Math.min(window.innerWidth - radius - 18, searchAnchor.x || window.innerWidth / 2))
  const y = Math.max(radius + 18, Math.min(window.innerHeight - radius - 18, searchAnchor.y || window.innerHeight / 2))

  return (
    <div className="search-overlay" onClick={closeSearch}>
      <section className="search-wheel" style={{ left: x, top: y, '--wheel-size': `${radius * 2}px` }} onClick={(event) => event.stopPropagation()}>
        <div className="search-orbit search-orbit--outer" />
        <div className="search-orbit search-orbit--inner" />
        <div className="search-radar" />

        <div className="search-categories">
          {categories.map(([key, category], index) => {
            const angle = (index / categories.length) * Math.PI * 2 - Math.PI / 2
            const orbitRadius = radius * 0.62
            const translateX = Math.cos(angle) * orbitRadius
            const translateY = Math.sin(angle) * orbitRadius
            const active = searchCategory === key
            return (
              <button
                type="button"
                key={key}
                className={`search-cat ${active ? 'active' : ''}`}
                style={{
                  transform: `translate(calc(-50% + ${translateX}px), calc(-50% + ${translateY}px))`,
                  '--cat-color': category.color,
                }}
                onClick={() => setSearchCategory(active ? null : key)}
              >
                <span className="cat-dot" style={{ background: category.color }} />
                {category.label}
              </button>
            )
          })}
        </div>

        <div className="search-center">
          <div className="search-eyebrow">SPATIAL COMMAND</div>
          <div className="search-input-wrap">
            <span>⌕</span>
            <input
              ref={inputRef}
              className="search-input"
              aria-label="Search the knowledge space"
              placeholder="Find a signal…"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
            />
            {(searchQuery || searchCategory) && <button type="button" className="search-clear" onClick={clearFilters}>×</button>}
          </div>
          <div className="search-results"><strong>{resultCount}</strong> matching signals</div>
        </div>

        <div className="search-hint">ESC close · category isolates cluster · right-click toggles</div>
      </section>
    </div>
  )
}
