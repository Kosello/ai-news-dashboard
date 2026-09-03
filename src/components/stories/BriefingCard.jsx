import { todayLabel } from '../../viewModels/story'
import { isActiveBriefingJob } from '../../viewModels/briefingJob'
import { BriefingJobPanel } from '../audio/BriefingJobPanel'

export function BriefingCard({ stories = [], timeBudget, onTimeBudgetChange, onPlay, onGenerate, briefingOptions, voiceError, job, onRetryJob, onCancelJob, onResolveJob }) {
  const selectedMinutes = Number(timeBudget) || 15
  const profile = briefingOptions?.options?.find((item) => item.minutes === selectedMinutes)
  const minutes = selectedMinutes
  const count = selectedMinutes === 2 ? Math.min(3, stories.length) : selectedMinutes === 5 ? Math.min(6, stories.length) : selectedMinutes === 30 ? Math.min(16, stories.length) : Math.min(10, stories.length)

  return (
    <section className="briefing-card" aria-labelledby="briefing-title">
      <div className="briefing-card__glow" aria-hidden="true" />
      <div className="briefing-card__topline"><span className="eyebrow">Daily briefing</span><span className="briefing-card__date">{todayLabel()}</span></div>
      <div className="briefing-card__content">
        <div>
          <h2 id="briefing-title">Know what changed.</h2>
          <p>{count} stories selected for a {minutes}-minute scan, with the important context kept close.</p>
        </div>
        <button type="button" className="play-button" onClick={onPlay}>
          <span className="play-button__icon" aria-hidden="true">▶</span>
          <span>Play briefing</span>
        </button>
      </div>
      <div className="briefing-card__footer">
        <div className="time-picker" role="group" aria-label="Briefing length">
          {[2, 5, 15, 30].map((value) => {
            const option = briefingOptions?.options?.find((item) => item.minutes === value)
            return <button key={value} type="button" className={`${Number(timeBudget) === value ? 'is-active ' : ''}${option?.highlighted ? 'is-highlighted' : ''}`} onClick={() => onTimeBudgetChange(String(value))}>{option?.label || `Around ${value} min`}{option?.highlighted ? ' · plenty new' : ''}</button>
          })}
        </div>
        <button type="button" className="secondary-button briefing-card__custom-button" onClick={onGenerate} disabled={isActiveBriefingJob(job)}>{isActiveBriefingJob(job) ? 'Briefing generation in progress' : `Generate around ${minutes} min briefing`}</button>
        <span className="briefing-card__hint">Fresh news first · audio when ready{profile?.highlighted ? ' · recommended today' : ''}</span>
      </div>
      {voiceError && !job && <div className="global-error" role="alert"><div><strong>Custom briefing request failed.</strong><span>{voiceError}</span></div><button type="button" className="secondary-button" onClick={onGenerate}>Try again</button></div>}
      {job && <BriefingJobPanel job={job} onRetry={onRetryJob} onCancel={onCancelJob} onResolve={onResolveJob} />}
    </section>
  )
}
