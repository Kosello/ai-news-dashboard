import { categoryLabel, readingTime, signalLabel } from '../../viewModels/story'

function StoryImage({ story, className = '' }) {
  const image = story.hero_thumbnail || story.thumbnail
  if (!image) return <div className={`story-image story-image--empty ${className}`} aria-hidden="true"><span>✦</span></div>
  return (
    <img
      className={`story-image ${className}`}
      src={image}
      alt=""
      loading="lazy"
      onError={(event) => { event.currentTarget.style.display = 'none' }}
    />
  )
}

export function StoryCard({ story, onOpen, onWhyThis, onFeedback, onSave, isSaved = false, featured = false, inBasket = false, onToggleBasket }) {
  const signal = signalLabel(story)
  const matched = story.matched?.slice(0, 2) || []
  const inBasketValue = typeof inBasket === 'function' ? inBasket(story) : inBasket

  return (
    <article className={`story-card ${featured ? 'story-card--featured' : ''}`}>
      {featured && <StoryImage story={story} className="story-card__hero-image" />}
      <div className="story-card__body">
        <div className="story-card__meta">
          <span className={`signal-pill signal-pill--${signal.tone}`}><span className="signal-pill__dot" />{signal.label}</span>
          <span className="story-card__category">{categoryLabel(story.category)}</span>
          <span className="story-card__age">{story.timeAgo || 'recently'}</span>
        </div>
        <button type="button" className="story-card__main" onClick={() => onOpen(story)}>
          <h3>{story.title}</h3>
          <p>{story.summary || 'A new development in the AI landscape.'}</p>
        </button>
        <div className="story-card__context">
          {matched.length > 0 && <span className="match-chip">Matches: {matched.map((item) => item.keyword).join(', ')}</span>}
          <span>{story.sources?.length || 0} sources</span>
          <span>{readingTime(story.summary)}</span>
        </div>
        <div className="story-card__actions">
          <button type="button" className="text-action text-action--primary" onClick={() => onOpen(story)}>Read <span aria-hidden="true">↗</span></button>
          <button type="button" className="text-action" onClick={() => onWhyThis(story)}>Why this?</button>
          {onToggleBasket && <button type="button" className={`basket-toggle ${inBasketValue ? 'is-active' : ''}`} onClick={() => onToggleBasket(story.id)} aria-pressed={inBasketValue}>{inBasketValue ? '✓ Basketed' : '＋ Basket'}</button>}
          <button type="button" className={`icon-action ${isSaved ? 'is-active' : ''}`} onClick={() => onSave(story)} aria-label={isSaved ? 'Remove from library' : 'Save story'}>{isSaved ? '★' : '☆'}</button>
          <button type="button" className="icon-action" onClick={() => onFeedback(story)} aria-label="Give feedback">•••</button>
        </div>
      </div>
    </article>
  )
}

export function StorySkeleton() {
  return <div className="story-skeleton" aria-hidden="true"><div /><div /><div /><div /></div>
}
