import { briefingJobView } from '../../viewModels/briefingJob'

export function BriefingJobPanel({ job, onRetry, onCancel, onResolve }) {
  const view = briefingJobView(job)
  if (!view) return null

  return (
    <section className={`briefing-job briefing-job--${job.status}`} aria-live="polite">
      <div className="briefing-job__heading">
        <div><span className="eyebrow">Generation job</span><strong>{view.title}</strong></div>
        <span className="briefing-job__route">{view.routeLabel}</span>
      </div>
      <div className="briefing-job__status"><span>{view.statusLabel}</span><span>{view.progressPercent}%</span></div>
      <div className="briefing-job__progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={view.progressPercent}><span style={{ width: `${view.progressPercent}%` }} /></div>
      {job.ingest_run_id && ['waiting_for_moderation', 'waiting_for_publication'].includes(job.stage) && (
        <p className="briefing-job__waiting">Run #{job.ingest_run_id} is still being processed. The existing briefing remains available.</p>
      )}

      {view.error && <div className="briefing-job__error" role="alert">
        <span className="eyebrow">System facts</span>
        <strong>{view.error.code}</strong>
        <p>{view.error.message}</p>
        {view.error.stage && <small>Failed during: {view.error.stage}</small>}
      </div>}

      {view.diagnosis && <div className="briefing-job__diagnosis">
        <span className="eyebrow">AI diagnosis</span>
        {view.diagnosis.explanation && <p>{view.diagnosis.explanation}</p>}
        {view.diagnosis.likelyCause && <p><strong>Likely cause:</strong> {view.diagnosis.likelyCause}</p>}
        {view.diagnosis.steps.length > 0 && <ol>{view.diagnosis.steps.map((step) => <li key={step}>{step}</li>)}</ol>}
        {view.diagnosis.question && <strong className="briefing-job__question">{view.diagnosis.question}</strong>}
      </div>}

      <div className="briefing-job__actions">
        {view.canResolve && <button type="button" className="primary-button" onClick={() => onResolve(job.id, 'self_heal')}>Let Hermes fix it</button>}
        {view.canRetry && <button type="button" className="secondary-button" onClick={() => onRetry(job.id)}>Retry</button>}
        {view.canCancel && <button type="button" className="text-action" onClick={() => onCancel(job.id)}>Cancel</button>}
      </div>
    </section>
  )
}
