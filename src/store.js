import { create } from 'zustand'
import {
  fetchInterests,
  fetchQueue,
  fetchSettings,
  fetchStories,
  fetchStream,
  fetchVoice,
  findMore,
  generateDailyVoice,
  generateStoryVoice,
  saveSettings,
  sendFeedback,
  teachInterests,
  triggerIngest,
} from './api'

export const useStore = create((set, get) => ({
  // Data
  stories: [],
  loading: true,
  error: null,

  // Settings
  settings: {
    moderation_mode: 'auto',
    youtube_enabled: true,
    youtube_search_enabled: true,
    youtube_search_max_queries: 6,
    youtube_search_results_per_query: 5,
  },
  settingsOpen: false,
  settingsSaving: false,
  settingsError: null,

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

  // Load stories from the brain API
  loadStories: async () => {
    set({ loading: true, error: null })
    try {
      const stories = await fetchStories()
      set({ stories, loading: false })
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

  // Save settings (moderation mode, source toggles, blacklist)
  updateSettings: async (patch) => {
    set({ settingsSaving: true, settingsError: null })
    try {
      const settings = await saveSettings(patch)
      set({ settings, settingsSaving: false })
    } catch (error) {
      set({ settingsError: String(error.message || error), settingsSaving: false })
    }
  },

  // Refresh: trigger ingestion, wait, reload stories
  refreshing: false,
  refresh: async () => {
    set({ refreshing: true })
    try {
      await triggerIngest()
      // Poll for fresh data after a short delay
      setTimeout(async () => {
        await get().loadStories()
        set({ refreshing: false })
      }, 5000)
    } catch (error) {
      set({ refreshing: false, error: String(error.message || error) })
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

  // ── Voice summaries ─────────────────────────────────────────

  voice: null, // { daily, stories: {id: brief} }
  voiceLoading: false,
  voiceError: null,
  voiceGenerating: false,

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

  generateVoice: async (kind, id = null) => {
    set({ voiceGenerating: true, voiceError: null })
    try {
      if (kind === 'daily') {
        const daily = await generateDailyVoice()
        set((state) => ({
          voice: { ...(state.voice || { stories: {} }), daily },
        }))
      } else {
        const brief = await generateStoryVoice(id)
        set((state) => ({
          voice: {
            ...(state.voice || { daily: null }),
            stories: { ...(state.voice?.stories || {}), [id]: brief },
          },
        }))
      }
      set({ voiceGenerating: false })
      return true
    } catch (error) {
      set({ voiceError: String(error.message || error), voiceGenerating: false })
      return false
    }
  },
}))
