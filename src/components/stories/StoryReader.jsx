import { useEffect, useState } from 'react'
import { categoryLabel, readingTime, signalLabel } from '../../viewModels/story'
import { storyAudioState } from '../../viewModels/audio'
import { EvidenceLedger } from '../evidence/EvidenceLedger'

function researchPoints(research) {
  if (!research || typeof research !== 'object') return []
  const values = research.key_facts || research.keyFacts || research.points || []
  return Array.isArray(values) ? values.filter(Boolean).slice(0, 4) : []
}

const ORIGIN_LABELS = {
  'for-you': 'For You',
  explore: 'Explore',
  briefing: 'Briefing',
  library: 'Library',
  you: 'You',
}

export function StoryReader({
  story,
  originView = 'for-you',
  isSaved,
  onClose,
  onSave,
  onWhyThis,
  onFeedback,
  onOpenStory,
  voice,
  voiceGenerating,
  onPlayAudio,
  onRegenerateAudio,
  audioTrackId,
  audioPlaying,
  inBasket = false,
  onToggleBasket,
}) {
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const signal = signalLabel(story)
  const facts = researchPoints(story.research)
  const storyVoice = voice?.stories?.[String(story.id)] || voice?.stories?.[story.id]
  const storyTrackId = storyVoice ? `story-${story.id}-${storyVoice.id}` : null
  const isCurrentAudio = audioTrackId === storyTrackId
  const audioState = storyAudioState(storyVoice)
  const inBasketValue = typeof inBasket === 'function' ? inBasket(story) : inBasket

  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  return (
    <div className="reader-layer">
      <article className="story-reader" aria-labelledby="reader-title">
        <header className="reader-header">
          <button type="button" className="back-button" onClick={onClose}><span aria-hidden="true">←</span> {ORIGIN_LABELS[originView] || ORIGIN_LABELS['for-you']}</button>
          <div className="reader-header__actions">
            {onToggleBasket && <button type="button" className={`basket-toggle ${inBasketValue ? 'is-active' : ''}`} onClick={() => onToggleBasket(story.id)} aria-pressed={inBasketValue}>{inBasketValue ? '✓ Basketed' : '＋ Basket'}</button>}
            <button type="button" className={`icon-button ${isSaved ? 'is-active' : ''}`} onClick={() => onSave(story)} aria-label={isSaved ? 'Remove from library' : 'Save story'}>{isSaved ? '★' : '☆'}</button>
            <button type="button" className="icon-button" onClick={() => onFeedback(story)} aria-label="Give feedback">•••</button>
          </div>
        </header>
        <div className="reader-grid">
          <div className="reader-main">
            <div className="reader-meta"><span>{categoryLabel(story.category)}</span><span>·</span><span>{story.timeAgo || 'recently'}</span><span>·</span><span>{readingTime(story.summary)}</span></div>
            <h2 id="reader-title" className="reader-title">{story.title}</h2>
            <div className="reader-labels"><span className={`signal-pill signal-pill--${signal.tone}`}><span className="signal-pill__dot" />{signal.label}</span><span>{story.sources?.length || 0} sources</span>{story.matched?.length > 0 && <span>Matches your interests</span>}</div>
            <div className="reader-actions">
              {audioState.ready ? (
                <>
                  <button type="button" className="primary-button" onClick={() => onPlayAudio(story)} disabled={voiceGenerating}>{voiceGenerating ? 'Preparing audio…' : isCurrentAudio && audioPlaying ? 'Pause summary' : audioState.primaryLabel}</button>
                  <button type="button" className="secondary-button" onClick={() => onRegenerateAudio(story)} disabled={voiceGenerating}>{voiceGenerating ? 'Regenerating…' : audioState.secondaryLabel}</button>
                </>
              ) : (
                <button type="button" className="primary-button" onClick={() => onPlayAudio(story)} disabled={voiceGenerating}>{voiceGenerating ? 'Preparing audio…' : audioState.primaryLabel}</button>
              )}
              <button type="button" className="secondary-button" onClick={() => onSave(story)}>{isSaved ? 'Saved' : 'Save for later'}</button>
            </div>
            {storyVoice?.audio_url && <div className="audio-card"><div><span className="eyebrow">Persistent audio</span><strong>{isCurrentAudio && audioPlaying ? 'Playing above the navigation' : 'Ready to play from any page'}</strong></div></div>}

            <section className="reader-section reader-section--brief">
              <div className="reader-section__label"><span className="section-number">01</span><span>AI brief</span><span className="generated-tag">Generated synthesis</span></div>
              <p className="reader-lede">{story.summary || 'A concise summary is not available yet. Open the original source for the latest detail.'}</p>
            </section>
            <section className="reader-section">
              <div className="reader-section__label"><span className="section-number">02</span><span>Why it matters</span></div>
              <p>{story.research?.implications || 'This development is part of the changing AI landscape. Read the sources below for the details that shape its importance.'}</p>
            </section>
            <section className="reader-section">
              <div className="reader-section__label"><span className="section-number">03</span><span>Key points</span><span className="source-tag">Source-aware</span></div>
              {facts.length > 0 ? <ul className="key-points">{facts.map((fact) => <li key={fact}>{fact}</li>)}</ul> : <p className="muted-copy">The detailed research notes are still being prepared. The summary and source trail are available now.</p>}
            </section>

            {story.is_video && story.video_id && <details className="media-disclosure"><summary>Watch the original video</summary><div className="video-frame"><iframe title={`Video for ${story.title}`} src={`https://www.youtube.com/embed/${story.video_id}`} loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowFullScreen /></div></details>}

            <section className="reader-section reader-section--evidence">
              <button type="button" className="disclosure-button" onClick={() => setEvidenceOpen((open) => !open)}><span><span className="section-number">04</span>Evidence <small>{story.sources?.length || 0} sources</small></span><span aria-hidden="true">{evidenceOpen ? '↑' : '↓'}</span></button>
              {evidenceOpen && <EvidenceLedger story={story} onClose={() => setEvidenceOpen(false)} />}
            </section>

            {story.related?.length > 0 && <section className="reader-section"><div className="reader-section__label"><span className="section-number">05</span><span>Related developments</span></div><div className="related-list">{story.related.map((related) => <button type="button" key={related.id} onClick={() => onOpenStory(related.id)}><span>{related.title}</span><span aria-hidden="true">↗</span></button>)}</div></section>}
            <div className="reader-feedback"><button type="button" className="secondary-button" onClick={() => onWhyThis(story)}>Why am I seeing this?</button><button type="button" className="secondary-button" onClick={() => onFeedback(story)}>Teach the feed</button></div>
          </div>
          <aside className="reader-context"><div className="context-card"><span className="eyebrow">At a glance</span><strong>{signal.detail}</strong><span>{story.source || 'Multiple sources'}</span><span>{story.timeAgo || 'Recently updated'}</span><button type="button" onClick={() => onWhyThis(story)}>Why this story?</button></div><div className="context-card context-card--quiet"><span className="eyebrow">Reading mode</span><p>AI sections are labeled. Source material stays one tap away.</p></div></aside>
        </div>
      </article>
    </div>
  )
}
