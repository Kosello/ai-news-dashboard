import { useEffect, useMemo, useState } from 'react'
import { useAudioPlayer } from './components/audio/useAudioPlayer.js'
import { AppShell } from './components/shell/AppShell'
import { WhyThisSheet } from './components/evidence/WhyThisSheet'
import { FeedbackMenu } from './components/feedback/FeedbackMenu'
import { StoryReader } from './components/stories/StoryReader'
import { CustomBriefingBar } from './components/audio/CustomBriefingBar'
import { dailyAudioTrack, storyAudioTrack } from './viewModels/audio'
import {
  BriefingView,
  ExploreView,
  ForYouView,
  LibraryView,
  SystemView,
  YouView,
} from './components/views/Views'
import { useStore } from './store'
import './design/tokens.css'
import './App.css'

function readSavedIds() {
  try {
    const saved = JSON.parse(window.localStorage.getItem('signal-desk.saved') || '[]')
    return new Set(Array.isArray(saved) ? saved.map(String) : [])
  } catch {
    return new Set()
  }
}

const FEEDBACK_VALUES = {
  more: 1,
  less: -1,
  irrelevant: -1,
  speculative: -1,
  source: -1,
  important: 1,
}

export default function App() {
  const stories = useStore((state) => state.stories)
  const loading = useStore((state) => state.loading)
  const error = useStore((state) => state.error)
  const queue = useStore((state) => state.queue)
  const settings = useStore((state) => state.settings)
  const settingsSaving = useStore((state) => state.settingsSaving)
  const settingsError = useStore((state) => state.settingsError)
  const interests = useStore((state) => state.interests)
  const voice = useStore((state) => state.voice)
  const voiceGenerating = useStore((state) => state.voiceGenerating)
  const voiceError = useStore((state) => state.voiceError)
  const activeBriefingJob = useStore((state) => state.activeBriefingJob)
  const briefingJobs = useStore((state) => state.briefingJobs)
  const loadStories = useStore((state) => state.loadStories)
  const loadSettings = useStore((state) => state.loadSettings)
  const updateSettings = useStore((state) => state.updateSettings)
  const scanTts = useStore((state) => state.scanTts)
  const ttsScan = useStore((state) => state.ttsScan)
  const loadQueue = useStore((state) => state.loadQueue)
  const loadInterests = useStore((state) => state.loadInterests)
  const loadVoice = useStore((state) => state.loadVoice)
  const loadBriefingJobs = useStore((state) => state.loadBriefingJobs)
  const refreshBriefingJob = useStore((state) => state.refreshBriefingJob)
  const retryBriefing = useStore((state) => state.retryBriefing)
  const cancelBriefing = useStore((state) => state.cancelBriefing)
  const resolveBriefing = useStore((state) => state.resolveBriefing)
  const vote = useStore((state) => state.vote)
  const updateInterests = useStore((state) => state.updateInterests)
  const generateVoice = useStore((state) => state.generateVoice)
  const basket = useStore((state) => state.basket)
  const toggleBasket = useStore((state) => state.toggleBasket)
  const clearBasket = useStore((state) => state.clearBasket)
  const generateCustom = useStore((state) => state.generateCustom)
  const {
    currentTrack,
    isPlaying: audioPlaying,
    playTrack,
    togglePlay: toggleAudio,
    setArchiveItems,
    registerGenerationHandler,
  } = useAudioPlayer()

  const [activeView, setActiveView] = useState('for-you')
  const [feedMode, setFeedMode] = useState('for-you')
  const [timeBudget, setTimeBudget] = useState('15')
  const [selectedStoryId, setSelectedStoryId] = useState(null)
  const [readerOrigin, setReaderOrigin] = useState('for-you')
  const [whyStory, setWhyStory] = useState(null)
  const [feedbackStory, setFeedbackStory] = useState(null)
  const [savedIds, setSavedIds] = useState(readSavedIds)
  const [feedbackNotice, setFeedbackNotice] = useState('')
  const [interestMessage, setInterestMessage] = useState('')

  useEffect(() => {
    loadStories()
    loadSettings()
    loadQueue()
    loadInterests()
    loadVoice()
    loadBriefingJobs()
    const interval = window.setInterval(loadQueue, 60000)
    return () => window.clearInterval(interval)
  }, [loadBriefingJobs, loadInterests, loadQueue, loadSettings, loadStories, loadVoice])

  useEffect(() => {
    const id = activeBriefingJob?.id
    if (!id || !['queued', 'running', 'retrying'].includes(activeBriefingJob.status)) return undefined
    const poll = window.setInterval(() => refreshBriefingJob(id), 3000)
    return () => window.clearInterval(poll)
  }, [activeBriefingJob?.id, activeBriefingJob?.status, refreshBriefingJob])

  useEffect(() => {
    setArchiveItems(voice?.archive || [])
  }, [setArchiveItems, voice?.archive])

  useEffect(() => registerGenerationHandler(async ({ kind, storyId }) => {
    const generated = await generateVoice(kind, storyId)
    if (!generated) {
      throw new Error(useStore.getState().voiceError || 'Audio generation failed.')
    }
    await loadVoice()
    return generated
  }), [generateVoice, loadVoice, registerGenerationHandler])

  const rankedStories = useMemo(() => {
    if (feedMode !== 'frontier') return stories
    return [...stories].sort((left, right) => (right.importance || 0) - (left.importance || 0))
  }, [feedMode, stories])

  const activeStory = stories.find((story) => String(story.id) === String(selectedStoryId)) || null
  const queueCount = queue?.pending_count || 0

  const navigate = (view) => {
    setActiveView(view)
    if (view !== 'system') setFeedbackNotice('')
  }

  const openStory = (storyOrId) => {
    const id = typeof storyOrId === 'object' ? storyOrId.id : storyOrId
    if (selectedStoryId === null) setReaderOrigin(activeView)
    setSelectedStoryId(id)
  }

  const closeStory = () => {
    setSelectedStoryId(null)
    setActiveView(readerOrigin)
  }

  const toggleSaved = (story) => {
    const id = String(story.id)
    setSavedIds((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      window.localStorage.setItem('signal-desk.saved', JSON.stringify([...next]))
      return next
    })
  }

  const selectFeedback = (option) => {
    if (!feedbackStory) return
    const story = feedbackStory
    const value = FEEDBACK_VALUES[option.key] || 0
    setFeedbackStory(null)
    setFeedbackNotice(`${option.label}. Your feed will adjust from here. Undo is available from You.`)
    window.setTimeout(() => setFeedbackNotice(''), 5000)
    void vote(story.id, value)
  }

  const handleTeach = async (payload) => {
    const result = await updateInterests(payload)
    if (result) {
      setInterestMessage(result.added?.length ? `Added: ${result.added.join(', ')}` : 'The feed is listening.')
      window.setTimeout(() => setInterestMessage(''), 5000)
    }
  }

  const playOrToggle = (track) => {
    if (!track) return
    if (currentTrack?.id === track.id) {
      toggleAudio()
      return
    }
    playTrack(track)
  }

  const playBriefing = async () => {
    navigate('briefing')
    const existingTrack = dailyAudioTrack(voice?.daily)
    if (existingTrack) {
      playOrToggle(existingTrack)
      return
    }
    if (voiceGenerating) return
    const generated = await generateVoice('daily', null, { minutes: Number(timeBudget) || 15, refresh: true })
    const daily = generated || useStore.getState().voice?.daily
    playOrToggle(dailyAudioTrack(daily))
  }

  const generateCustomBriefing = async () => {
    if (voiceGenerating) return
    await generateVoice('daily', null, { minutes: Number(timeBudget) || 15, refresh: true })
  }

  const playStoryAudio = async (story) => {
    const existingBrief = voice?.stories?.[String(story.id)] || voice?.stories?.[story.id]
    const existingTrack = storyAudioTrack(story, existingBrief)
    if (existingTrack) {
      playOrToggle(existingTrack)
      return
    }
    if (voiceGenerating) return
    const generated = await generateVoice('story', story.id)
    const latestBrief = generated || useStore.getState().voice?.stories?.[String(story.id)]
    playOrToggle(storyAudioTrack(story, latestBrief))
  }

  const regenerateStoryAudio = async (story) => {
    if (voiceGenerating) return
    await generateVoice('story', story.id)
  }

  const renderView = () => {
    const basketProps = {
      onToggleBasket: toggleBasket,
      inBasket: (story) => basket.includes(story.id),
    }
    if (activeView === 'explore') {
      return <ExploreView stories={stories} onOpenStory={openStory} onWhyThis={setWhyStory} onFeedback={setFeedbackStory} onSave={toggleSaved} savedIds={savedIds} {...basketProps} />
    }
    if (activeView === 'briefing') {
      return <BriefingView stories={stories} voice={voice} voiceGenerating={voiceGenerating} onPlayAudio={playBriefing} onOpenStory={openStory} audioTrackId={currentTrack?.id} audioPlaying={audioPlaying} />
    }
    if (activeView === 'library') {
      return <LibraryView stories={stories} savedIds={savedIds} onOpenStory={openStory} onWhyThis={setWhyStory} onFeedback={setFeedbackStory} onSave={toggleSaved} {...basketProps} />
    }
    if (activeView === 'you') {
      return <YouView interests={interests} interestMessage={interestMessage} onTeach={handleTeach} onOpenSettings={() => navigate('system')} />
    }
    if (activeView === 'system') return <SystemView queueCount={queueCount} settings={settings} settingsSaving={settingsSaving} settingsError={settingsError} onSaveSettings={updateSettings} onScanTts={scanTts} ttsScan={ttsScan} />
    return (
      <>
        {error && <div className="global-error" role="alert"><div><strong>We couldn’t load the latest feed.</strong><span>{error}</span></div><button type="button" className="secondary-button" onClick={loadStories}>Retry</button></div>}
        <ForYouView
          stories={rankedStories}
          loading={loading}
          timeBudget={timeBudget}
          onTimeBudgetChange={setTimeBudget}
          onPlayBriefing={playBriefing}
          onGenerateBriefing={generateCustomBriefing}
          briefingOptions={voice?.briefing_options}
          voiceError={voiceError}
          briefingJob={activeBriefingJob || briefingJobs.find((job) => job.status === 'failed') || null}
          onRetryBriefing={retryBriefing}
          onCancelBriefing={cancelBriefing}
          onResolveBriefing={resolveBriefing}
          feedMode={feedMode}
          onFeedModeChange={setFeedMode}
          onOpen={openStory}
          onWhyThis={setWhyStory}
          onFeedback={setFeedbackStory}
          onSave={toggleSaved}
          onRetry={loadStories}
          savedIds={savedIds}
          isSaved={(story) => savedIds.has(String(story.id))}
          {...basketProps}
        />
      </>
    )
  }

  return (
    <AppShell activeView={activeView} onNavigate={navigate} queueCount={queueCount}>
      {renderView()}
      {feedbackNotice && <div className="feedback-notice" role="status"><span>✓</span>{feedbackNotice}<button type="button" onClick={() => setFeedbackNotice('')}>Dismiss</button></div>}
      {activeStory && <StoryReader story={activeStory} originView={readerOrigin} isSaved={savedIds.has(String(activeStory.id))} onClose={closeStory} onSave={toggleSaved} onWhyThis={setWhyStory} onFeedback={setFeedbackStory} onOpenStory={openStory} voice={voice} voiceGenerating={voiceGenerating} onPlayAudio={playStoryAudio} onRegenerateAudio={regenerateStoryAudio} audioTrackId={currentTrack?.id} audioPlaying={audioPlaying} inBasket={() => basket.includes(activeStory.id)} onToggleBasket={toggleBasket} />}
      {whyStory && <WhyThisSheet story={whyStory} onClose={() => setWhyStory(null)} />}
      {feedbackStory && <FeedbackMenu story={feedbackStory} onSelect={selectFeedback} onClose={() => setFeedbackStory(null)} />}
      <CustomBriefingBar
        basket={basket}
        stories={stories}
        voiceGenerating={voiceGenerating}
        onRemove={toggleBasket}
        onClear={clearBasket}
        onGenerate={() => generateCustom(false)}
        onGenerateDeep={() => generateCustom(true)}
      />
    </AppShell>
  )
}
