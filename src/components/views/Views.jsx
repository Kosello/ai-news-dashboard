import { useMemo, useState } from 'react'
import { CATEGORIES } from '../../data/nodes'
import { todayLabel } from '../../viewModels/story'
import { BriefingCard } from '../stories/BriefingCard'
import { StoryCard, StorySkeleton } from '../stories/StoryCard'
import { CurationSettings } from '../system/CurationSettings'

function StorySection({ title, eyebrow, stories, savedIds, ...props }) {
  if (!stories.length) return null
  return <section className="feed-section"><div className="section-heading"><div><span className="eyebrow">{eyebrow}</span><h2>{title}</h2></div><span className="section-count">{stories.length}</span></div><div className="story-list">{stories.map((story) => <StoryCard key={story.id} story={story} {...props} isSaved={savedIds.has(String(story.id))} />)}</div></section>
}

export function ForYouView({
  stories,
  loading,
  timeBudget,
  onTimeBudgetChange,
  onPlayBriefing,
  onGenerateBriefing,
  briefingOptions,
  voiceError,
  briefingJob,
  onRetryBriefing,
  onCancelBriefing,
  onResolveBriefing,
  feedMode,
  onFeedModeChange,
  savedIds,
  ...storyProps
}) {
  const featured = stories[0]
  const used = new Set(featured ? [featured.id] : [])
  const pick = (predicate, limit) => stories.filter((story) => !used.has(story.id) && predicate(story)).slice(0, limit).map((story) => { used.add(story.id); return story })
  const mustKnow = pick((story) => story.signal >= 80 || story.importance >= 0.88, 3)
  const worthKnowing = pick((story) => story.signal >= 55, 5)
  const watch = pick((story) => story.decay === 'very_fast' || story.signal < 55, 4)

  if (loading) return <div className="loading-content"><div className="loading-heading"><span className="skeleton-line skeleton-line--wide" /><span className="skeleton-line" /></div><StorySkeleton /><StorySkeleton /><StorySkeleton /></div>

  if (!stories.length) return <div className="empty-state"><span className="empty-state__icon">✦</span><h2>No stories yet</h2><p>The briefing is waiting for the next signal. Try again when the feed is available.</p><button type="button" className="primary-button" onClick={storyProps.onRetry}>Retry feed</button></div>

  return (
    <div className="view-stack">
      <section className="welcome-row"><div><span className="eyebrow">{todayLabel()}</span><h2>Your signal, with less noise.</h2><p>Start with what changed. Go deeper only when it earns your attention.</p></div><div className="mode-switch" role="group" aria-label="Feed mode"><button type="button" className={feedMode === 'for-you' ? 'is-active' : ''} onClick={() => onFeedModeChange('for-you')}>For You</button><button type="button" className={feedMode === 'frontier' ? 'is-active' : ''} onClick={() => onFeedModeChange('frontier')}>Frontier</button></div></section>
      <BriefingCard stories={stories} timeBudget={timeBudget} onTimeBudgetChange={onTimeBudgetChange} onPlay={onPlayBriefing} onGenerate={onGenerateBriefing} briefingOptions={briefingOptions} voiceError={voiceError} job={briefingJob} onRetryJob={onRetryBriefing} onCancelJob={onCancelBriefing} onResolveJob={onResolveBriefing} />
      {featured && <section className="feed-section feed-section--featured"><div className="section-heading"><div><span className="eyebrow">Start here</span><h2>Must know</h2></div><span className="section-count">{mustKnow.length + 1}</span></div><StoryCard story={featured} featured {...storyProps} isSaved={savedIds.has(String(featured.id))} /><div className="story-list story-list--after-feature">{mustKnow.map((story) => <StoryCard key={story.id} story={story} {...storyProps} isSaved={savedIds.has(String(story.id))} />)}</div></section>}
      <StorySection title="Worth knowing" eyebrow="The useful middle" stories={worthKnowing} savedIds={savedIds} {...storyProps} />
      <StorySection title="Watch" eyebrow="Early or changing" stories={watch} savedIds={savedIds} {...storyProps} />
      <section className="quiet-callout"><span className="quiet-callout__icon">◌</span><div><strong>Want a wider view?</strong><p>Switch to Frontier to see important stories outside your usual interests.</p></div><button type="button" onClick={() => onFeedModeChange('frontier')}>Explore frontier <span aria-hidden="true">→</span></button></section>
    </div>
  )
}

export function ExploreView({ stories, onOpenStory, onWhyThis, onFeedback, onSave, savedIds, onToggleBasket, inBasket }) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('all')
  const filtered = useMemo(() => stories.filter((story) => {
    const haystack = `${story.title} ${story.summary} ${story.source} ${(story.keywords || []).join(' ')}`.toLowerCase()
    return (!query.trim() || haystack.includes(query.trim().toLowerCase())) && (category === 'all' || story.category === category)
  }).slice(0, 18), [category, query, stories])

  return <div className="view-stack"><section className="explore-hero"><span className="eyebrow">Find the thread</span><h2>Explore the frontier.</h2><p>Search stories, topics, and sources. Start with a question, not a map.</p><label className="search-field"><span aria-hidden="true">⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search stories, topics, sources" aria-label="Search stories, topics, sources" /><kbd>⌘ K</kbd></label></section><div className="topic-row" aria-label="Browse categories"><button type="button" className={category === 'all' ? 'is-active' : ''} onClick={() => setCategory('all')}>All</button>{Object.entries(CATEGORIES).map(([key, value]) => <button type="button" key={key} className={category === key ? 'is-active' : ''} onClick={() => setCategory(key)}><span className="topic-dot" style={{ background: value.color }} />{value.label}</button>)}</div><section className="feed-section"><div className="section-heading"><div><span className="eyebrow">{query || category !== 'all' ? 'Search results' : 'Recently connected'}</span><h2>{filtered.length} stories</h2></div></div>{filtered.length ? <div className="story-list">{filtered.map((story) => <StoryCard key={story.id} story={story} onOpen={onOpenStory} onWhyThis={onWhyThis} onFeedback={onFeedback} onSave={onSave} isSaved={savedIds.has(String(story.id))} onToggleBasket={onToggleBasket} inBasket={inBasket} />)}</div> : <div className="empty-inline">No stories match these filters. Try a wider search or clear the category.</div>}</section><section className="atlas-teaser"><div><span className="eyebrow">Coming next</span><h3>Atlas view</h3><p>Topic relationships will become a bounded, list-first exploration mode—not the default home screen.</p></div><span className="atlas-teaser__mark">⌘</span></section></div>
}

export function BriefingView({ stories, voice, voiceGenerating, onPlayAudio, onOpenStory, audioTrackId, audioPlaying }) {
  const daily = voice?.daily
  const chapters = (daily?.story_ids || []).map((id) => stories.find((story) => String(story.id) === String(id))).filter(Boolean)
  const dailyTrackId = `daily-${daily?.id || 'latest'}`
  const isCurrentAudio = audioTrackId === dailyTrackId
  return <div className="view-stack"><section className="page-hero page-hero--purple"><span className="eyebrow">Listen, don’t scroll</span><h2>Briefing</h2><p>A chaptered audio version of your signal feed, with a transcript and the source trail kept attached.</p><button type="button" className="play-button" onClick={onPlayAudio}>{voiceGenerating ? 'Preparing briefing…' : isCurrentAudio && audioPlaying ? 'Pause briefing' : daily?.audio_url ? 'Play briefing' : 'Generate today’s briefing'}</button></section>{daily && <section className="briefing-details"><div className="section-heading"><div><span className="eyebrow">Ready to listen</span><h2>{daily.title || 'Today’s briefing'}</h2></div><span>{daily.duration_seconds ? `${Math.round(daily.duration_seconds / 60)} min` : 'Written first'}</span></div>{daily.script && <details className="transcript-disclosure"><summary>Show transcript</summary><p>{daily.script}</p></details>}{chapters.length > 0 && <div className="chapter-list">{chapters.map((story, index) => <button type="button" key={story.id} onClick={() => onOpenStory(story.id)}><span className="chapter-number">{String(index + 1).padStart(2, '0')}</span><span>{story.title}</span><span aria-hidden="true">↗</span></button>)}</div>}</section>}<section className="empty-inline">The written For You feed is always available while audio is being prepared. The player stays available when you move to another page.</section></div>
}

export function LibraryView({ stories, savedIds, onOpenStory, onWhyThis, onFeedback, onSave, onToggleBasket, inBasket }) {
  const saved = stories.filter((story) => savedIds.has(String(story.id)))
  return <div className="view-stack"><section className="page-hero"><span className="eyebrow">Keep your place</span><h2>Library</h2><p>Stories you saved for later, plus the threads you want to return to.</p></section><section className="feed-section"><div className="section-heading"><div><span className="eyebrow">Read later</span><h2>{saved.length} saved stories</h2></div></div>{saved.length ? <div className="story-list">{saved.map((story) => <StoryCard key={story.id} story={story} onOpen={onOpenStory} onWhyThis={onWhyThis} onFeedback={onFeedback} onSave={onSave} isSaved onToggleBasket={onToggleBasket} inBasket={inBasket} />)}</div> : <div className="empty-state empty-state--compact"><span className="empty-state__icon">☆</span><h3>Your library is empty</h3><p>Save a story when it deserves more time than you have right now.</p></div>}</section></div>
}

export function YouView({ interests, interestMessage, onTeach, onOpenSettings }) {
  const [input, setInput] = useState('')
  const submit = async (event) => {
    event.preventDefault()
    const value = input.trim()
    if (!value) return
    await onTeach(value.startsWith('http') ? { url: value } : { text: value })
    setInput('')
  }
  return <div className="view-stack"><section className="page-hero"><span className="eyebrow">Make the feed yours</span><h2>Your signal profile.</h2><p>Tell the system what deserves more attention. Every change is visible and reversible.</p></section><section className="profile-card"><div className="section-heading section-heading--tight"><div><span className="eyebrow">Interests</span><h2>What you follow</h2></div><span className="section-count">{interests.length}</span></div><div className="interest-cloud">{interests.length ? interests.slice(0, 24).map((interest) => <span key={interest.keyword} className="interest-chip">{interest.keyword}<small>{interest.weight > 1 ? 'More' : interest.weight < 1 ? 'Less' : 'Neutral'}</small></span>) : <span className="muted-copy">Your profile will become clearer as you teach the feed.</span>}</div><form className="teach-form" onSubmit={submit}><label htmlFor="teach-input">Add a topic, story, or source</label><div><input id="teach-input" value={input} onChange={(event) => setInput(event.target.value)} placeholder="e.g. local inference or paste a URL" /><button type="submit" className="primary-button">Teach feed</button></div></form>{interestMessage && <p className="success-copy">{interestMessage}</p>}</section><section className="settings-preview"><div><span className="eyebrow">Controls</span><h3>Personalization and curation stay in your hands.</h3><p>Choose which model curates the feed and which routes are used if it is unavailable.</p></div><button type="button" className="secondary-button" onClick={onOpenSettings}>Open AI settings <span aria-hidden="true">→</span></button></section></div>
}

export function SystemView({ queueCount, settings, settingsSaving, settingsError, onSaveSettings, onScanTts, ttsScan }) {
  return <div className="view-stack"><section className="page-hero page-hero--system"><span className="eyebrow">Advanced workspace</span><h2>Activity & review</h2><p>Moderation, ingestion, source health, and brain diagnostics belong here—not beside the reader.</p></section><section className="system-grid"><div className="system-card"><span className="eyebrow">Review queue</span><strong>{queueCount} pending</strong><p>Review candidates before they enter the briefing.</p></div><div className="system-card"><span className="eyebrow">AI route</span><strong>{settings?.curation?.primary?.label || 'Loading'}</strong><p>{settings?.curation?.fallbacks?.length || 0} fallback route{settings?.curation?.fallbacks?.length === 1 ? '' : 's'} configured.</p></div></section><CurationSettings settings={settings} saving={settingsSaving} error={settingsError} onSave={onSaveSettings} onScanTts={onScanTts} ttsScan={ttsScan} /></div>
}
