const SOURCE_GROUPS = [
  { key: 'primary', label: 'Primary', kinds: ['official', 'company', 'press release', 'government', 'filing'] },
  { key: 'corroborating', label: 'Corroborating', kinds: ['analysis', 'research', 'academic', 'news', 'journalism', 'benchmark'] },
  { key: 'context', label: 'Context', kinds: ['reddit', 'social', 'x / twitter', 'youtube', 'discussion', 'community'] },
]

export function todayLabel(date = new Date()) {
  const value = date instanceof Date ? date : new Date(date)
  const weekday = new Intl.DateTimeFormat('en-US', { weekday: 'long' }).format(value)
  const day = new Intl.DateTimeFormat('en-US', { day: 'numeric' }).format(value)
  const month = new Intl.DateTimeFormat('en-US', { month: 'long' }).format(value)
  return `${weekday} · ${day} ${month}`
}

export function signalLabel(story = {}) {
  const signal = Number(story.signal || 0)
  const importance = Number(story.importance || 0)
  const decay = story.decay || ''

  if (signal >= 80 || importance >= 0.9) {
    return { label: 'High signal', tone: 'strong', detail: 'Worth your attention now' }
  }
  if (decay === 'very_fast' || decay === 'fast') {
    return { label: 'Aging', tone: 'muted', detail: 'Freshness is fading' }
  }
  if (signal >= 65 || importance >= 0.78) {
    return { label: 'Rising', tone: 'rising', detail: 'Gaining attention' }
  }
  return { label: 'Worth knowing', tone: 'neutral', detail: 'Relevant context' }
}

export function readingTime(text = '') {
  const words = String(text).trim().split(/\s+/).filter(Boolean).length
  if (!words) return '2 min read'
  return `${Math.max(1, Math.ceil(words / 180))} min read`
}

function normalizeKind(kind = '') {
  return String(kind).trim().toLowerCase()
}

export function sourceGroups(story = {}) {
  const sources = Array.isArray(story.sources) ? story.sources : []
  const groups = SOURCE_GROUPS.map((group) => ({ ...group, items: [] }))

  sources.forEach((source) => {
    const kind = normalizeKind(source.kind)
    const target = groups.find((group) => group.kinds.some((knownKind) => kind.includes(knownKind)))
      || groups[1]
    target.items.push(source)
  })

  return groups.filter((group) => group.items.length > 0)
}

export function whyThis(story = {}) {
  const reasons = []
  const importance = Number(story.importance || 0)
  const signal = Number(story.signal || 0)
  const matched = Array.isArray(story.matched) ? story.matched : []
  const sources = Array.isArray(story.sources) ? story.sources : []

  if (importance >= 0.85 || signal >= 80) reasons.push('High importance this morning')
  else if (signal >= 60) reasons.push('Rising in today’s signal feed')

  if (matched.length > 0) {
    reasons.push(`Matches your interest in ${matched[0].keyword}`)
  }

  if (sources.length >= 2) reasons.push(`Covered by ${sources.length} sources`)
  if (story.timeAgo && /^(\d+m|\d+h) ago$/.test(story.timeAgo)) reasons.push('Fresh in the last day')
  if (reasons.length === 0) reasons.push('Relevant to the current AI landscape')

  return reasons.slice(0, 4)
}

export function feedbackOptions() {
  return [
    { key: 'more', label: 'More like this', icon: '+' },
    { key: 'less', label: 'Less like this', icon: '−' },
    { key: 'irrelevant', label: 'Not relevant to me', icon: '×' },
    { key: 'speculative', label: 'Too speculative', icon: '!' },
    { key: 'source', label: 'Poor source', icon: '◇' },
    { key: 'important', label: 'Important but under-ranked', icon: '↑' },
  ]
}

export function categoryLabel(category = '') {
  return String(category || 'signal').replace(/_/g, ' ')
}
