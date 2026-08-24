import { useState } from 'react'
import { useStore } from '../store'

/**
 * The learned interest profile. Paste anything (an article, notes, a URL)
 * and the brain extracts topic keywords that tune the feed. Each keyword
 * shows its weight: >1 means you like this topic (boosts matching stories),
 * <1 means you've disliked it (matching stories sink).
 */
export function InterestsPanel() {
  const {
    interestsOpen, closeInterests, interests, updateInterests,
    interestsLoading, interestsError, interestsMessage,
  } = useStore()
  const [text, setText] = useState('')
  const [url, setUrl] = useState('')

  if (!interestsOpen) return null

  const sorted = [...interests].sort((a, b) => b.weight - a.weight)
  const boosted = sorted.filter((i) => i.weight > 1)
  const dampened = sorted.filter((i) => i.weight < 1)
  const neutral = sorted.filter((i) => i.weight === 1)

  async function handleTeach(event) {
    event.preventDefault()
    if (!text.trim() && !url.trim()) return
    await updateInterests({ text: text.trim() || undefined, url: url.trim() || undefined })
    if (!interestsError) {
      setText('')
      setUrl('')
    }
  }

  async function handleRemove(keyword) {
    await updateInterests({ delete: [keyword] })
  }

  function weightLabel(weight) {
    if (weight > 1) return `${weight.toFixed(2)}× boost`
    if (weight < 1) return `${weight.toFixed(2)}× dampen`
    return 'neutral'
  }

  function KeywordList({ items, tone }) {
    if (items.length === 0) return <p className="interests-empty">Nothing here yet.</p>
    return (
      <ul className="interest-list">
        {items.map((item) => (
          <li key={item.keyword} className={`interest-row ${tone}`}>
            <span className="interest-kw">{item.keyword}</span>
            <span className="interest-weight">{weightLabel(item.weight)}</span>
            <button
              type="button"
              className="interest-remove"
              onClick={() => handleRemove(item.keyword)}
              title={`Forget ${item.keyword}`}
              aria-label={`Remove ${item.keyword}`}
            >
              ×
            </button>
          </li>
        ))}
      </ul>
    )
  }

  return (
    <div className="drawer-overlay" onClick={closeInterests}>
      <aside className="story-drawer interests-drawer" onClick={(event) => event.stopPropagation()}>
        <header className="drawer-header">
          <button type="button" className="drawer-back" onClick={closeInterests}>← Back to field</button>
          <span className="drawer-badge">LEARNING PROFILE</span>
        </header>

        <div className="interests-intro">
          <h1>What you care about</h1>
          <p>
            Paste anything you're interested in — an article, a blog post, a link, your own notes.
            The brain extracts the topics and the feed starts favoring stories about them.
            👍 on a story boosts its topics here; 👎 dampens them.
          </p>
        </div>

        <form className="interests-form" onSubmit={handleTeach}>
          <textarea
            placeholder="Paste text or notes here…"
            value={text}
            onChange={(event) => setText(event.target.value)}
            rows={4}
          />
          <div className="interests-form-row">
            <input
              type="url"
              placeholder="…or a link (optional)"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
            />
            <button type="submit" className="interests-learn-btn" disabled={interestsLoading || (!text.trim() && !url.trim())}>
              {interestsLoading ? 'LEARNING…' : 'LEARN'}
            </button>
          </div>
        </form>

        {interestsError && <div className="interests-error">{interestsError}</div>}
        {interestsMessage && <div className="interests-message">{interestsMessage}</div>}

        <section className="drawer-section">
          <div className="drawer-section-head">
            <span>LIKED TOPICS</span>
            <small>Boost matching stories</small>
          </div>
          <KeywordList items={boosted} tone="boosted" />
        </section>

        <section className="drawer-section">
          <div className="drawer-section-head">
            <span>DISLIKED TOPICS</span>
            <small>Dampen matching stories</small>
          </div>
          <KeywordList items={dampened} tone="dampened" />
        </section>

        {neutral.length > 0 && (
          <section className="drawer-section">
            <div className="drawer-section-head">
              <span>NEUTRAL</span>
              <small>From your pastes</small>
            </div>
            <KeywordList items={neutral} tone="neutral" />
          </section>
        )}
      </aside>
    </div>
  )
}
