// API client for the Django brain backend.
// Vite dev proxy forwards /api → http://127.0.0.1:8000 (see vite.config.js).

const API_BASE = '/api'

async function request(path, options) {
  const response = await fetch(`${API_BASE}${path}`, options)
  let data = null
  try {
    data = await response.json()
  } catch {
    data = null
  }
  if (!response.ok) {
    const error = new Error(data?.detail || `API ${response.status}: ${path}`)
    error.status = response.status
    error.data = data
    throw error
  }
  return data
}

export function fetchStories(params = {}) {
  const query = new URLSearchParams()
  if (params.category) query.set('category', params.category)
  if (params.q) query.set('q', params.q)
  if (params.trend?.length) query.set('trend', params.trend.join(','))
  if (params.limit) query.set('limit', String(params.limit))
  if (params.offset) query.set('offset', String(params.offset))
  if (params.full) query.set('full', '1')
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

export function hunt(query = '') {
  return request('/hunt/', { method: 'POST', body: JSON.stringify({ query }) })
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

export function fetchProviderModels() {
  return request('/providers/models/')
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

export function scanTts() {
  return request('/settings/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scan_tts: true }),
  })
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

export function fetchIngestRun(id) {
  return request(`/ingest-runs/${id}/`)
}

export function fetchVoice() {
  return request('/voice/')
}

export function generateDailyVoice(minutes = 15, refresh = true) {
  return createBriefingJob(minutes, refresh)
}

export function fetchBriefingJobs() {
  return request('/briefing-jobs/')
}

export function fetchBriefingJob(id) {
  return request(`/briefing-jobs/${id}/`)
}

export function createBriefingJob(minutes = 15, refresh = true) {
  return request('/briefing-jobs/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ requested_minutes: minutes, minutes, refresh }),
  })
}

export function retryBriefingJob(id) {
  return request(`/briefing-jobs/${id}/retry/`, { method: 'POST' })
}

export function resumeBriefingJob(id) {
  return request(`/briefing-jobs/${id}/resume/`, { method: 'POST' })
}

export function cancelBriefingJob(id) {
  return request(`/briefing-jobs/${id}/cancel/`, { method: 'POST' })
}

export function resolveBriefingJob(id, action = 'self_heal') {
  return request(`/briefing-jobs/${id}/resolve/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  })
}

export function generateStoryVoice(id) {
  return request(`/voice/story/${id}/`, { method: 'POST' })
}

export function generateCustomVoice(storyIds, deep = false) {
  return request('/briefing-jobs/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind: 'custom', story_ids: storyIds.map(String), refresh: false, deep_dive: deep }),
  })
}
