import { useEffect } from 'react'
import { Header } from './components/Header'
import { FeedPanel, MustKnowPanel, TrendingPanel } from './components/Panels'
import { Mindmap } from './components/Mindmap'
import { StoryDrawer } from './components/StoryDrawer'
import { OptionsPanel } from './components/OptionsPanel'
import { QueuePanel } from './components/QueuePanel'
import { StreamPanel } from './components/StreamPanel'
import { InterestsPanel } from './components/InterestsPanel'
import { VoiceBriefing } from './components/VoiceBriefing'
import { useStore } from './store'
import './App.css'

export default function App() {
  const loadStories = useStore((state) => state.loadStories)
  const loadSettings = useStore((state) => state.loadSettings)
  const loadQueue = useStore((state) => state.loadQueue)
  const loading = useStore((state) => state.loading)
  const error = useStore((state) => state.error)
  const viewMode = useStore((state) => state.viewMode)

  useEffect(() => {
    loadStories()
    loadSettings()
    loadQueue()
    const interval = setInterval(loadQueue, 60000)
    return () => clearInterval(interval)
  }, [loadStories, loadSettings, loadQueue])

  return (
    <div className="app">
      <Header />
      <main className="layout">
        {loading && <div className="loading-state">Synapsing with the brain…</div>}
        {error && (
          <div className="error-state">
            <strong>Brain offline</strong>
            <span>{error}</span>
            <button type="button" onClick={loadStories}>Retry</button>
          </div>
        )}
        {!loading && !error && viewMode === 'map' && (
          <>
            <div className="layout-left">
              <VoiceBriefing />
              <MustKnowPanel />
              <TrendingPanel />
            </div>
            <Mindmap />
          </>
        )}
        {!loading && !error && viewMode === 'list' && (
          <>
            <div className="layout-left">
              <VoiceBriefing />
              <MustKnowPanel />
              <TrendingPanel />
            </div>
            <FeedPanel />
          </>
        )}
      </main>
      <StoryDrawer />
      <OptionsPanel />
      <QueuePanel />
      <StreamPanel />
      <InterestsPanel />
    </div>
  )
}
