import { useEffect, useMemo, useRef, useState } from 'react'
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from 'd3-force'
import { CATEGORIES } from '../data/nodes'
import { useStore } from '../store'

// Category anchors — where each cluster drifts toward (abstract "regions").
const ANCHORS = {
  models: { x: 500, y: 450 },
  tools: { x: 1800, y: 420 },
  research: { x: 1150, y: 250 },
  news: { x: 1650, y: 1200 },
  social: { x: 550, y: 1200 },
}

const W = 2400
const H = 1500

// Importance → radius: 0.0→20px, 1.0→220px (11x spread — the most important
// stories dominate the map, the least important are pebbles)
function nodeRadius(story) {
  const imp = Math.max(0, Math.min(1, story.importance ?? 0.5))
  return 20 + Math.pow(imp, 1.5) * 200
}

// Clip path id for circular thumbnails
function clipId(storyId) {
  return `clip-${storyId}`
}

export function Mindmap() {
  const stories = useStore((state) => state.stories)
  const { searchQuery, searchCategory, trendFilter, openStory, setHovered, hoveredNodeId } = useStore()
  const svgRef = useRef(null)
  const settled = useRef(false)
  const [sim, setSim] = useState(null)

  // One-time force layout, then freeze — zero idle CPU.
  useEffect(() => {
    if (settled.current || stories.length === 0) return
    settled.current = true

    // Show ALL stories — the size spread (10x+) is the point: important
    // stories dominate, low-importance ones are pebbles.
    const top = [...stories]

    const nodes = top.map((s) => ({
      id: s.id,
      story: s,
      x: ANCHORS[s.category]?.x ?? 560 + (Math.random() - 0.5) * 300,
      y: ANCHORS[s.category]?.y ?? 350 + (Math.random() - 0.5) * 200,
    }))
    const links = []
    const seen = new Set()
    const nodeIds = new Set(nodes.map((n) => n.id))
    for (const node of nodes) {
      for (const rel of node.story.related || []) {
        // Only link to nodes that are in the top 40
        if (!nodeIds.has(rel.id)) continue
        const key = [node.id, rel.id].sort().join('|')
        if (seen.has(key)) continue
        seen.add(key)
        links.push({ source: node.id, target: rel.id })
      }
    }

    const simulation = forceSimulation(nodes)
      .force('x', forceX((d) => ANCHORS[d.story.category]?.x ?? 700).strength(0.1))
      .force('y', forceY((d) => ANCHORS[d.story.category]?.y ?? 450).strength(0.1))
      .force('charge', forceManyBody().strength(-900))
      .force('collide', forceCollide((d) => nodeRadius(d.story) + 50))
      .force('link', forceLink(links).id((d) => d.id).distance(280).strength(0.15))
      .force('center', forceCenter(W / 2, H / 2).strength(0.04))
      .stop()

    // Run until it settles, then freeze.
    for (let i = 0; i < 500 && simulation.alpha() > 0.003; i += 1) simulation.tick()
    // d3-force may resolve string ids to node objects in place (or not,
    // depending on initialization) — the render handles both shapes.
    setSim({ nodes, links })
  }, [stories])

  // Pan + zoom (wheel / drag background).
  useEffect(() => {
    const svg = svgRef.current
    if (!svg || !sim) return undefined
    let view = { x: 0, y: 0, k: 1 }
    let dragging = false
    let lastX = 0
    let lastY = 0
    const g = svg.querySelector('.map-world')

    const apply = () => {
      g.setAttribute('transform', `translate(${view.x},${view.y}) scale(${view.k})`)
    }
    const onWheel = (event) => {
      event.preventDefault()
      const rect = svg.getBoundingClientRect()
      const mx = event.clientX - rect.left
      const my = event.clientY - rect.top
      const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12
      const k = Math.max(0.35, Math.min(2.5, view.k * factor))
      view.x = mx - ((mx - view.x) * k) / view.k
      view.y = my - ((my - view.y) * k) / view.k
      view.k = k
      apply()
    }
    const onDown = (event) => {
      if (event.target !== svg && !event.target.classList.contains('map-bg')) return
      dragging = true
      lastX = event.clientX
      lastY = event.clientY
      svg.style.cursor = 'grabbing'
    }
    const onMove = (event) => {
      if (!dragging) return
      view.x += event.clientX - lastX
      view.y += event.clientY - lastY
      lastX = event.clientX
      lastY = event.clientY
      apply()
    }
    const onUp = () => {
      dragging = false
      svg.style.cursor = ''
    }
    svg.addEventListener('wheel', onWheel, { passive: false })
    svg.addEventListener('mousedown', onDown)
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => {
      svg.removeEventListener('wheel', onWheel)
      svg.removeEventListener('mousedown', onDown)
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
  }, [sim])

  // Filtering — dim non-matches, never remove (keeps the map stable).
  const match = useMemo(() => {
    const query = searchQuery.trim().toLowerCase()
    return (story) => {
      if (trendFilter && !trendFilter.includes(story.id)) return false
      if (searchCategory && story.category !== searchCategory) return false
      if (query && !`${story.title} ${story.summary} ${story.source}`.toLowerCase().includes(query)) return false
      return true
    }
  }, [searchQuery, searchCategory, trendFilter])

  const hoveredId = hoveredNodeId
  const hoveredStory = hoveredId ? stories.find((s) => s.id === hoveredId) : null
  const hoveredPos = hoveredId && sim ? sim.nodes.find((n) => n.id === hoveredId) : null

  if (!sim) {
    return <div className="map-loading">Laying out the field…</div>
  }

  return (
    <section className="map-panel">
      <svg ref={svgRef} className="mindmap" width={W} height={H}>
        <rect className="map-bg" width={W} height={H} rx={14} />
        {/* Category region labels */}
        {Object.entries(ANCHORS).map(([key, anchor]) => (
          <text key={key} className="map-region" x={anchor.x} y={anchor.y - 90} textAnchor="middle">
            {CATEGORIES[key]?.label.toUpperCase()}
          </text>
        ))}
        <g className="map-world">
          {/* Edges */}
          {sim.links.map((link) => {
            // d3-force may leave ids as strings or resolve them to node
            // objects — handle both.
            const sourceId = typeof link.source === 'object' ? link.source.id : link.source
            const targetId = typeof link.target === 'object' ? link.target.id : link.target
            const a = sim.nodes.find((n) => n.id === sourceId)
            const b = sim.nodes.find((n) => n.id === targetId)
            if (!a || !b) return null
            const dim = searchActive(searchQuery, searchCategory, trendFilter) && !(match(a.story) && match(b.story))
            const lit = hoveredId && (a.id === hoveredId || b.id === hoveredId)
            return (
              <line
                key={`${a.id}-${b.id}`}
                className={`map-edge ${dim ? 'dimmed' : ''} ${lit ? 'lit' : ''}`}
                x1={a.x} y1={a.y} x2={b.x} y2={b.y}
              />
            )
          })}
          {/* Nodes */}
          {sim.nodes.map((node, idx) => {
            const story = node.story
            const category = CATEGORIES[story.category] || { color: '#7c8cff', label: story.category }
            const matches = match(story)
            const isHovered = hoveredId === story.id
            const isDimmed = !matches
            const isNeighbor = hoveredId
              ? (story.related || []).some((r) => r.id === hoveredId)
              : false
            const radius = nodeRadius(story)
            const hasThumb = Boolean(story.thumbnail)
            const breathPhase = (idx % 7) * 0.9 // staggered breathing phases
            return (
              <g
                key={story.id}
                className={`map-node ${isDimmed ? 'dimmed' : ''} ${isHovered ? 'hovered' : ''} ${isNeighbor ? 'neighbor' : ''} breathing`}
                style={{ '--breath-delay': `${breathPhase}s` }}
                transform={`translate(${node.x},${node.y})`}
                onClick={() => openStory(story.id)}
                onMouseEnter={() => setHovered(story.id)}
                onMouseLeave={() => setHovered(null)}
              >
                {/* Hover halo */}
                {isHovered && <circle className="map-node-halo" r={radius + 12} />}
                {/* Glow ring (importance-based) */}
                <circle className="map-node-ring" r={radius + 5} style={{ stroke: category.color }} />
                {/* Body: thumbnail or color fill */}
                {hasThumb ? (
                  <>
                    <defs>
                      <clipPath id={clipId(story.id)}>
                        <circle r={radius} />
                      </clipPath>
                    </defs>
                    <image
                      href={story.thumbnail}
                      x={-radius}
                      y={-radius}
                      width={radius * 2}
                      height={radius * 2}
                      clipPath={`url(#${clipId(story.id)})`}
                      preserveAspectRatio="xMidYMid slice"
                      style={{ pointerEvents: 'none' }}
                    />
                    <circle r={radius} fill="none" stroke={category.color} strokeWidth={2.5} />
                  </>
                ) : (
                  <circle
                    className="map-node-core"
                    r={radius}
                    style={{ fill: `${category.color}22`, stroke: category.color }}
                  />
                )}
                {/* Video badge */}
                {story.is_video && (
                  <g transform={`translate(${radius * 0.6},${-radius * 0.6})`}>
                    <circle r={Math.max(9, radius * 0.1)} className="map-video-dot" />
                    <text y={Math.max(3, radius * 0.04)} textAnchor="middle" className="map-video-icon">▶</text>
                  </g>
                )}
                {/* Signal score badge (top-right) */}
                {story.signal > 60 && (
                  <g transform={`translate(${radius * 0.75},${-radius * 0.75})`}>
                    <circle r={Math.max(9, radius * 0.1)} className="map-signal-dot" style={{ fill: category.color }} />
                    <text y={Math.max(3, radius * 0.04)} textAnchor="middle" className="map-signal-num">{story.signal}</text>
                  </g>
                )}
                {/* Label: inside bubble for thumbs, below for empty nodes */}
                {hasThumb ? (
                  <>
                    <circle r={radius * 0.72} fill="rgba(0,0,0,0.55)" style={{ pointerEvents: 'none' }} />
                    <text y={-2} textAnchor="middle" className="map-label-inside">
                      {story.title.length > 18 ? `${story.title.slice(0, 17)}…` : story.title}
                    </text>
                    <text y={12} textAnchor="middle" className="map-meta-inside">
                      {story.signal} · {story.timeAgo}
                    </text>
                  </>
                ) : (
                  <>
                    <text y={radius + 17} textAnchor="middle" className="map-label">
                      {story.title.length > 22 ? `${story.title.slice(0, 21)}…` : story.title}
                    </text>
                    <text y={radius + 31} textAnchor="middle" className="map-signal" style={{ fill: category.color }}>
                      {story.signal} · {story.timeAgo}
                    </text>
                  </>
                )}
              </g>
            )
          })}
        </g>
      </svg>

      {/* Hover popover */}
      {hoveredStory && hoveredPos && (
        <div
          className="map-popover"
          style={{
            left: (hoveredPos.x / W) * 100 + '%',
            top: (hoveredPos.y / H) * 100 + '%',
          }}
        >
          {hoveredStory.thumbnail && (
            <div className="map-popover-thumb" style={{ backgroundImage: `url(${hoveredStory.thumbnail})` }} />
          )}
          <strong>{hoveredStory.title}</strong>
          <small>{hoveredStory.summary}</small>
        </div>
      )}
    </section>
  )
}

function searchActive(query, category, trend) {
  return Boolean(query.trim() || category || trend)
}
