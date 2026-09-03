import { createPortal } from 'react-dom'

export function CustomBriefingBar({ basket, stories, voiceGenerating, onRemove, onClear, onGenerate, onGenerateDeep }) {
  if (typeof document === 'undefined') return null
  if (!basket.length) return null

  const titles = new Map(stories.map((story) => [String(story.id), story.title]))

  return createPortal(
    <div className="custom-briefing-bar" role="region" aria-label="Custom briefing basket">
      <div className="custom-briefing-bar__inner">
        <div className="custom-briefing-bar__copy">
          <span className="eyebrow">Custom briefing</span>
          <strong>{basket.length} {basket.length === 1 ? 'story' : 'stories'} selected</strong>
        </div>
        <div className="custom-briefing-bar__chips">
          {basket.map((id) => (
            <span key={id} className="custom-briefing-bar__chip" title={titles.get(String(id)) || ''}>
              <span className="custom-briefing-bar__chip-label">{titles.get(String(id)) || `Story ${id}`}</span>
              <button type="button" className="custom-briefing-bar__chip-remove" onClick={() => onRemove(id)} aria-label={`Remove story ${id} from basket`}>✕</button>
            </span>
          ))}
        </div>
        <div className="custom-briefing-bar__actions">
          <button type="button" className="custom-briefing-bar__clear" onClick={onClear}>Clear</button>
          <button type="button" className="custom-briefing-bar__generate" onClick={onGenerate} disabled={voiceGenerating}>
            {voiceGenerating ? 'Generating…' : 'Generate briefing'}
          </button>
          <button type="button" className="custom-briefing-bar__generate" onClick={onGenerateDeep} disabled={voiceGenerating}>
            {voiceGenerating ? 'Generating…' : 'Generate deep dive'}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
