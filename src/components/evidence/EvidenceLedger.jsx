import { sourceGroups } from '../../viewModels/story'

export function EvidenceLedger({ story, onClose }) {
  const groups = sourceGroups(story)
  return (
    <section className="evidence-ledger" aria-labelledby="evidence-title">
      <div className="section-heading section-heading--tight">
        <div><span className="eyebrow">Provenance</span><h2 id="evidence-title">Evidence ledger</h2></div>
        {onClose && <button className="sheet-close" type="button" onClick={onClose} aria-label="Close evidence">×</button>}
      </div>
      <p className="section-intro">Sources are grouped by how they support or qualify this story. Open the original when you need the full context.</p>
      {groups.length === 0 && <div className="empty-inline">No source details are available for this story yet.</div>}
      <div className="evidence-groups">
        {groups.map((group) => (
          <div className="evidence-group" key={group.key}>
            <div className="evidence-group__label"><span className={`evidence-marker evidence-marker--${group.key}`} />{group.label}<span>{group.items.length}</span></div>
            {group.items.map((source, index) => (
              <article className="source-row" key={`${source.name}-${index}`}>
                <div className="source-row__topline"><strong>{source.name || 'Unnamed source'}</strong><span>{source.kind || 'Source'}</span></div>
                <p>{group.key === 'primary' ? 'Direct material or original reporting.' : group.key === 'corroborating' ? 'Independent context that supports the development.' : 'Related discussion or background context.'}</p>
                {source.url && <a href={source.url} target="_blank" rel="noreferrer" className="source-link">Open original <span aria-hidden="true">↗</span></a>}
              </article>
            ))}
          </div>
        ))}
      </div>
    </section>
  )
}
