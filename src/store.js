import { create } from 'zustand'
import { briefingJobOutcome } from './viewModels/briefingJob.js'
import {
  cancelBriefingJob,
  fetchBriefingJob,
  fetchBriefingJobs,
  fetchIngestRun,
  fetchInterests,
  fetchQueue,
  fetchSettings,
  fetchStories,
  fetchStream,
  fetchVoice,
  findMore,
  generateCustomVoice,
  generateDailyVoice,
  generateStoryVoice,
  hunt,
  resolveBriefingJob,
  resumeBriefingJob,
  retryBriefingJob,
  saveSettings,
  scanTts,
  sendFeedback,
  teachInterests,
  triggerIngest,
} from './api.js'

// Poll a briefing job to completion. Returns the completed job, or throws on
// failure. Shared by generateVoice and generateCustom so the poll + outcome
// handling stays in one place.
async function awaitBriefingJob(get, job) {
  let completedJob = job
  while (briefingJobOutcome(completedJob).state === 'pending') {
    await new Promise((resolve) => setTimeout(resolve, 3000))
    completedJob = await get().refreshBriefingJob(job.id)
    if (!completedJob) throw new Error('The briefing job status could not be read.')
  }
  const outcome = briefingJobOutcome(completedJob)
  if (outcome.state === 'failed') throw new Error(outcome.message)
  return completedJob
}

export const useStore = create((set, get) => ({
  // Data
  stories: [],
  totalStories: 0,
  loading: true,
  error: null,

  // Settings
  settings: {
    moderation_mode: 'auto',
    youtube_enabled: true,
    youtube_search_enabled: true,
    youtube_search_max_queries: 6,
    youtube_search_results_per_query: 5,
    manual_briefing_tts_host: 'pc',
  },
  settingsOpen: false,
  settingsSaving: false,
  settingsError: null,
  ttsScan: null,

  // Open story drawer
  focusedNodeId: null,
  openStory: (id) => set({ focusedNodeId: id }),
  closeStory: () => set({ focusedNodeId: null }),

  // Mindmap hover
  hoveredNodeId: null,
  setHovered: (id) => set({ hoveredNodeId: id }),

  // Search + filters
  searchQuery: '',
  searchCategory: null,
  trendFilter: null, // array of story ids, or null
  setSearchQuery: (query) => set({ searchQuery: query }),
  setSearchCategory: (category) => set({ searchCategory: category }),
  setTrendFilter: (ids) => set({ trendFilter: ids }),

  // Moderation queue (header indicator + preview panel)
  queue: null,
  queueOpen: false,
  loadQueue: async () => {
    try {
      const queue = await fetchQueue()
      set({ queue })
    } catch (error) {
      set({ queueError: String(error.message || error) })
    }
  },
  openQueue: () => set({ queueOpen: true }),
  closeQueue: () => set({ queueOpen: false }),

  // Live activity stream (brain calls + moderation decisions)
  streamOpen: false,
  streamEvents: [],
  streamPolling: false,
  openStream: () => set({ streamOpen: true }),
  closeStream: () => set({ streamOpen: false, streamEvents: [] }),
  loadStream: async (since = null) => {
    try {
      const data = await fetchStream(since, 50)
      if (since) {
        // Polling: prepend only the new events, keep the history
        const existing = get().streamEvents
        const known = new Set(existing.map((event) => event.id))
        const fresh = data.events.filter((event) => !known.has(event.id))
        set({ streamEvents: [...fresh, ...existing].slice(0, 100) })
      } else {
        set({ streamEvents: data.events })
      }
      return data
    } catch (error) {
      set({ streamError: String(error.message || error) })
      return null
    }
  },
  setStreamPolling: (polling) => set({ streamPolling: polling }),

  // Options panel
  openSettings: () => set({ settingsOpen: true }),
  closeSettings: () => set({ settingsOpen: false }),

  // View mode: 'map' (mindmap) | 'list' (feed)
  viewMode: 'list',
  setViewMode: (mode) => set({ viewMode: mode }),

  // Load stories from the brain API (paginated envelope; full list for mindmap view)
  loadStories: async () => {
    set({ loading: true, error: null })
    try {
      const state = get()
      const full = state.viewMode === 'mindmap'
      const resp = await fetchStories(full ? { full: 1 } : { limit: 150 })
      const stories = Array.isArray(resp) ? resp : (resp.items || [])
      set({
        stories,
        totalStories: Array.isArray(resp) ? stories.length : resp.total,
        loading: false,
      })
    } catch (error) {
      set({ error: String(error.message || error), loading: false })
    }
  },

  // Load settings
  loadSettings: async () => {
    try {
      const settings = await fetchSettings()
      set({ settings })
    } catch (error) {
      set({ settingsError: String(error.message || error) })
    }
  },

  // Scan local TTS engines/voices on known hosts
  scanTts: async () => {
    set({ settingsSaving: true, settingsError: null })
    try {
      const result = await scanTts()
      set({ settingsSaving: false, ttsScan: result?.scan || null })
      return result?.scan || null
    } catch (error) {
      set({ settingsError: String(error.message || error), settingsSaving: false })
      return null
    }
  },

  // Save settings (moderation mode, source toggles, blacklist)
  updateSettings: async (patch) => {
    set({ settingsSaving: true, settingsError: null })
    try {
      const settings = await saveSettings(patch)
      set({ settings, settingsSaving: false })
      return settings
    } catch (error) {
      set({ settingsError: String(error.message || error), settingsSaving: false })
      return null
    }
  },

  // Refresh: trigger ingestion and follow its durable run state
  refreshing: false,
  ingestRun: null,
  refresh: async () => {
    set({ refreshing: true, error: null })
    try {
      const started = await triggerIngest()
      set({ ingestRun: started })
      const runId = started?.run_id
      if (runId) {
        for (let attempt = 0; attempt < 90; attempt += 1) {
          const run = await fetchIngestRun(runId)
          set({ ingestRun: run })
          await get().loadQueue()
          const workPending = (Number(run.pending) || 0)
            + (Number(run.reviewing) || 0)
            + (Number(run.publishing) || 0)
          const dispatchPending = ['queued', 'sending', 'retrying'].includes(run.dispatch_status)
          if (['done', 'failed'].includes(run.status) && workPending === 0 && !dispatchPending) break
          await new Promise((resolve) => setTimeout(resolve, 2000))
        }
      } else {
        await new Promise((resolve) => setTimeout(resolve, 5000))
      }
      await Promise.all([get().loadStories(), get().loadQueue()])
    } catch (error) {
      set({ error: String(error.message || error) })
    } finally {
      set({ refreshing: false })
    }
  },

  // ── Learning: votes, interests, find-more ──────────────────────────

  interests: [],
  interestsOpen: false,
  interestsLoading: false,
  interestsError: null,
  interestsMessage: null,

  loadInterests: async () => {
    try {
      const data = await fetchInterests()
      set({ interests: data.interests, interestsError: null })
      return data.interests
    } catch (error) {
      set({ interestsError: String(error.message || error) })
      return null
    }
  },

  openInterests: async () => {
    set({ interestsOpen: true })
    await get().loadInterests()
  },
  closeInterests: () => set({ interestsOpen: false }),

  updateInterests: async (payload) => {
    set({ interestsLoading: true, interestsError: null, interestsMessage: null })
    try {
      const data = await teachInterests(payload)
      set({
        interests: data.interests,
        interestsLoading: false,
        interestsMessage: data.added?.length
          ? `Learned: ${data.added.join(', ')}`
          : (data.removed?.length ? `Removed: ${data.removed.join(', ')}` : 'Nothing new learned'),
      })
      return data
    } catch (error) {
      set({ interestsError: String(error.message || error), interestsLoading: false })
      return null
    }
  },

  // Vote on a story: 1 like, -1 dislike, 0 remove. Optimistic — the feed
  // re-sorts immediately, then the server confirms the real signal.
  vote: async (id, value) => {
    const stories = get().stories
    const story = stories.find((s) => s.id === id)
    if (!story) return

    const optimistic = stories.map((s) => {
      if (s.id !== id) return s
      const fitInterest = s.fit?.interest ?? 1
      const voteFactor = value === 1 ? 1.5 : value === -1 ? 0.5 : 1
      return {
        ...s,
        feedback: value,
        fit: { interest: fitInterest, vote: value },
        signal: Math.max(1, Math.round(s.signal * voteFactor)),
      }
    })
    // Re-sort by the (approximately) updated signal
    set({ stories: [...optimistic].sort((a, b) => b.signal - a.signal) })

    try {
      const data = await sendFeedback(id, value)
      set({
        stories: get().stories.map((s) => (s.id === id ? { ...s, feedback: data.value, signal: data.signal } : s)),
      })
      await get().loadInterests()
    } catch (error) {
      set({ error: String(error.message || error) })
      await get().loadStories()
    }
  },

  // Active search: find similar stories for a liked post
  findMore: async (id) => {
    const story = get().stories.find((s) => s.id === id)
    if (!story) return null
    try {
      return await findMore(id)
    } catch (error) {
      set({ error: String(error.message || error) })
      return null
    }
  },

  // Go hunting: search the web for interesting new AI things
  hunting: false,
  hunt: async (query = '') => {
    set({ hunting: true, error: null })
    try {
      const result = await hunt(query)
      await Promise.all([get().loadStories(), get().loadQueue()])
      return result
    } catch (error) {
      set({ error: String(error.message || error) })
      return null
    } finally {
      set({ hunting: false })
    }
  },

  // ── Custom briefing basket ─────────────────────────────

  basket: [], // ordered story ids selected for a custom briefing

  toggleBasket: (id) => set((state) => {
    const has = state.basket.includes(id)
    return { basket: has ? state.basket.filter((item) => item !== id) : [...state.basket, id] }
  }),

  clearBasket: () => set({ basket: [] }),

  // ── Voice summaries ─────────────────────────────────────────

  voice: null, // completed playable audio only
  voiceLoading: false,
  voiceError: null,
  voiceGenerating: false,
  briefingJobs: [],
  activeBriefingJob: null,

  loadBriefingJobs: async () => {
    try {
      const data = await fetchBriefingJobs()
      const jobs = Array.isArray(data) ? data : (data?.jobs || data?.results || [])
      const active = jobs.find((job) => ['queued', 'running', 'retrying'].includes(job.status)) || null
      set({ briefingJobs: jobs, activeBriefingJob: active, voiceError: null })
      return jobs
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  refreshBriefingJob: async (id) => {
    try {
      const job = await fetchBriefingJob(id)
      set((state) => ({
        activeBriefingJob: ['queued', 'running', 'retrying', 'failed'].includes(job.status) ? job : null,
        briefingJobs: [job, ...state.briefingJobs.filter((item) => String(item.id) !== String(job.id))],
        voiceError: job.status === 'failed' ? (job.error_message || 'Briefing generation failed.') : null,
      }))
      if (job.status === 'completed') await get().loadVoice()
      return job
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  retryBriefing: async (id) => {
    try {
      const job = await retryBriefingJob(id)
      set({ activeBriefingJob: job, voiceGenerating: true, voiceError: null })
      await get().loadBriefingJobs()
      return job
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  resumeGeneration: async (id) => {
    try {
      const job = await resumeBriefingJob(id)
      set({ voiceError: null })
      await get().loadBriefingJobs()
      return job
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  cancelBriefing: async (id) => {
    try {
      const job = await cancelBriefingJob(id)
      set({ activeBriefingJob: null, voiceGenerating: false })
      await get().loadBriefingJobs()
      return job
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  resolveBriefing: async (id, action = 'self_heal') => {
    try {
      const job = await resolveBriefingJob(id, action)
      set({ activeBriefingJob: job, voiceGenerating: true, voiceError: null })
      return job
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  loadVoice: async () => {
    try {
      const voice = await fetchVoice()
      set({ voice, voiceError: null })
      return voice
    } catch (error) {
      set({ voiceError: String(error.message || error) })
      return null
    }
  },

  generateVoice: async (kind, id = null, options = {}) => {
    set({ voiceGenerating: true, voiceError: null })
    try {
      let generated
      if (kind === 'daily') {
        generated = await generateDailyVoice(options.minutes || 15, options.refresh !== false)
        set((state) => ({
          activeBriefingJob: generated,
          briefingJobs: [generated, ...state.briefingJobs.filter((job) => String(job.id) !== String(generated.id))],
          voiceGenerating: ['queued', 'running', 'retrying'].includes(generated.status),
        }))
        await awaitBriefingJob(get, generated)
        const latestVoice = get().voice || await get().loadVoice()
        generated = latestVoice?.daily || null
        if (!generated?.audio_url) throw new Error('The completed briefing did not include audio.')
        set({ voiceGenerating: false })
      } else {
        generated = await generateStoryVoice(id)
        set((state) => ({
          voice: {
            ...(state.voice || { daily: null }),
            stories: { ...(state.voice?.stories || {}), [id]: generated },
          },
        }))
      }
      if (kind !== 'daily') set({ voiceGenerating: false })
      return generated
    } catch (error) {
      set({ voiceError: String(error.message || error), voiceGenerating: false })
      return null
    }
  },

  generateCustom: async (deep = false) => {
    if (get().voiceGenerating) return null
    const basket = get().basket
    if (!basket.length) return null
    set({ voiceGenerating: true, voiceError: null })
    try {
      const generated = await generateCustomVoice(basket, deep)
      set((state) => ({
        activeBriefingJob: generated,
        briefingJobs: [generated, ...state.briefingJobs.filter((job) => String(job.id) !== String(generated.id))],
        voiceGenerating: ['queued', 'running', 'retrying'].includes(generated.status),
      }))
      await awaitBriefingJob(get, generated)
      const latestVoice = get().voice || await get().loadVoice()
      const custom = latestVoice?.custom || null
      if (!custom?.audio_url) throw new Error('The completed briefing did not include audio.')
      set({ voiceGenerating: false })
      return custom
    } catch (error) {
      set({ voiceError: String(error.message || error), voiceGenerating: false })
      return null
    }
  },
}))
