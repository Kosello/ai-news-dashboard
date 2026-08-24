// API client for the Django brain backend.
// Vite dev proxy forwards /api → http://127.0.0.1:8000 (see vite.config.js).

const API_BASE = '/api'

async function request(path, options) {
  const response = await fetch(`${API_BASE}${path}`, options)
  if (!response.ok) throw new Error(`API ${response.status}: ${path}`)
  return response.json()
}

export function fetchStories(params = {}) {
  const query = new URLSearchParams()
  if (params.category) query.set('category', params.category)
  if (params.q) query.set('q', params.q)
  if (params.trend?.length) query.set('trend', params.trend.join(','))
  const suffix = query.toString() ? `?${query}` : ''
  return request(`/stories/${suffix}`)
}

export function fetchStory(id) {
  return request(`/stories/${id}/`)
}

export function sendFeedback(id, value) {
  return request(`/stories/${id}/feedback/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ value }),
  })
}

export function findMore(id) {
  return request(`/stories/${id}/find_more/`, { method: 'POST' })
}

export function fetchInterests() {
  return request('/interests/')
}

export function teachInterests(payload) {
  return request('/interests/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function fetchStoryLogs(id) {
  return request(`/stories/${id}/logs/`)
}

export function fetchSettings() {
  return request('/settings/')
}

export function fetchQueue() {
  return request('/queue/')
}

export function fetchStream(since = null, limit = 50) {
  const query = new URLSearchParams()
  if (since) query.set('since', since)
  query.set('limit', limit)
  return request(`/stream/?${query}`)
}

export function saveSettings(patch) {
  return request('/settings/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
}

export function triggerIngest() {
  return request('/ingest/run/', { method: 'POST' })
}

export function fetchVoice() {
  return request('/voice/')
}

export function generateDailyVoice() {
  return request('/voice/', { method: 'POST' })
}

export function generateStoryVoice(id) {
  return request(`/voice/story/${id}/`, { method: 'POST' })
}
