import { feedbackOptions } from '../../viewModels/story'

export function FeedbackMenu({ story, onSelect, onClose }) {
  return (
    <div className="sheet-layer" role="presentation" onClick={onClose}>
      <section className="bottom-sheet feedback-sheet" role="dialog" aria-modal="true" aria-labelledby="feedback-title" onClick={(event) => event.stopPropagation()}>
        <div className="sheet-handle" aria-hidden="true" />
        <div className="section-heading section-heading--tight"><div><span className="eyebrow">Teach the feed</span><h2 id="feedback-title">What should change?</h2></div><button className="sheet-close" type="button" onClick={onClose} aria-label="Close feedback">×</button></div>
        <p className="sheet-story-title">{story.title}</p>
        <div className="feedback-options">
          {feedbackOptions().map((option) => (
            <button key={option.key} type="button" className="feedback-option" onClick={() => onSelect(option)}>
              <span className="feedback-option__icon" aria-hidden="true">{option.icon}</span>
              <span>{option.label}</span>
              <span className="feedback-option__arrow" aria-hidden="true">→</span>
            </button>
          ))}
        </div>
      </section>
    </div>
  )
}
