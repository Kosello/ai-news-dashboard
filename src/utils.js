import { EDGES, NODES } from './data/nodes'

// ── Freshness & signal ranking ─────────────────────────────
// Parse "2h ago" / "1d ago" / "1w ago" into hours.
export function parseAge(timeAgo) {
  const match = timeAgo.match(/(\d+)([hdw])/)
  if (!match) return 24
  const value = Number(match[1])
  const unit = match[2]
  return unit === 'h' ? value : unit === 'd' ? value * 24 : value * 168
}

// Half-life in hours per decay profile: how fast a story loses relevance.
const DECAY_HALF_LIFE = { slow: 96, medium: 48, fast: 24, very_fast: 12 }

// Blend of curated importance and freshness. 1.0 = fresh & critical, 0 = stale.
export function signalScore(node) {
  const age = parseAge(node.timeAgo)
  const halfLife = DECAY_HALF_LIFE[node.decay] ?? 72
  return node.importance * Math.exp(-age / halfLife)
}

export function sortedBySignal() {
  return [...NODES].sort((a, b) => signalScore(b) - signalScore(a))
}

// ── Related stories via the edge list ──────────────────────
export function relatedNodes(node) {
  const ids = EDGES
    .filter(([fromId, toId]) => fromId === node.id || toId === node.id)
    .map(([fromId, toId]) => (fromId === node.id ? toId : fromId))
  return ids.map((id) => NODES.find((n) => n.id === id)).filter(Boolean)
}

// ── Deterministic sparkline (no Math.random at render) ──────
export function sparkline(seed, points = 12) {
  let hash = 0
  for (const ch of seed) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  const values = []
  let value = 0.35
  for (let i = 0; i < points; i += 1) {
    hash = (hash * 1103515245 + 12345) >>> 0
    const drift = ((hash % 100) / 100) - 0.5
    value = Math.max(0.12, Math.min(1, value + drift * 0.4))
    values.push(value)
  }
  return values
}
