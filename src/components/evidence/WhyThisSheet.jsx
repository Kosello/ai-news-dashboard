import { whyThis } from '../../viewModels/story'

export function WhyThisSheet({ story, onClose }) {
  const reasons = whyThis(story)
  return (
    <div className="sheet-layer" role="presentation" onClick={onClose}>
      <section className="bottom-sheet why-sheet" role="dialog" aria-modal="true" aria-labelledby="why-title" onClick={(event) => event.stopPropagation()}>
        <div className="sheet-handle" aria-hidden="true" />
        <div className="section-heading section-heading--tight"><div><span className="eyebrow">Ranking context</span><h2 id="why-title">Why this story?</h2></div><button className="sheet-close" type="button" onClick={onClose} aria-label="Close explanation">×</button></div>
        <p className="sheet-story-title">{story.title}</p>
        <div className="reason-list">
          {reasons.map((reason) => <div className="reason-row" key={reason}><span className="reason-check">✓</span><span>{reason}</span></div>)}
        </div>
        <p className="sheet-note">Your feedback changes future ranking. You can always adjust or undo it from You.</p>
      </section>
    </div>
  )
}
