import { CATEGORIES, EDGES, nodeById } from '../data/nodes'
import { useStore } from '../store'

function sourceKind(name) {
  const value = name.toLowerCase()
  if (value.includes('youtube') || value.includes('papers')) return 'VIDEO'
  if (value.includes('arxiv')) return 'PAPER'
  if (value.includes('reddit') || value.includes('localllama')) return 'SOCIAL'
  return 'ARTICLE'
}

export function ReadingPanel() {
  const focusedNodeId = useStore((state) => state.focusedNodeId)
  const clearFocus = useStore((state) => state.clearFocus)
  const focusNode = useStore((state) => state.focusNode)
  const node = nodeById(focusedNodeId)
  if (!node) return null

  const category = CATEGORIES[node.category]
  const relatedIds = EDGES
    .filter(([fromId, toId]) => fromId === node.id || toId === node.id)
    .map(([fromId, toId]) => (fromId === node.id ? toId : fromId))
    .slice(0, 4)
  const related = relatedIds.map(nodeById).filter(Boolean)

  return (
    <div className="panel-overlay" onClick={clearFocus}>
      <article className="reading-panel" onClick={(event) => event.stopPropagation()} style={{ '--cat-color': category.color }}>
        <div className="panel-accent" />
        <header className="panel-header">
          <button type="button" className="panel-back" onClick={clearFocus}>← Return to field</button>
          <div className="panel-header-meta">
            <span className="panel-ai-badge">AI SYNTHESIS · DEMO</span>
            <span className="panel-cat" style={{ color: category.color }}>● {category.label}</span>
          </div>
        </header>

        <div className="panel-layout">
          <div className="panel-visual-column">
            <div className="panel-thumb" style={{ backgroundImage: `url(${node.thumbnail})` }}>
              <div className="panel-thumb-overlay" />
              <div className="panel-visual-stamp">
                <span>SIGNAL</span>
                <strong>{Math.round(node.importance * 100)}</strong>
              </div>
            </div>

            <div className="signal-meter-block">
              <div><span>Curated importance</span><strong>{Math.round(node.importance * 100)}%</strong></div>
              <div className="signal-meter"><i style={{ width: `${node.importance * 100}%` }} /></div>
            </div>

            <div className="panel-stat-grid">
              <div><span>Coverage</span><strong>{node.sources.length}</strong><small>sources</small></div>
              <div><span>Persistence</span><strong>{node.decay}</strong><small>decay profile</small></div>
            </div>
          </div>

          <div className="panel-content-column">
            <div className="panel-title-block">
              <div className="panel-kicker"><span>{node.source}</span><i />{node.timeAgo}</div>
              <h1 className="panel-title">{node.title}</h1>
            </div>

            <section className="synthesis-block">
              <span className="section-label">CURATED BRIEF</span>
              <p className="panel-summary">{node.summary}</p>
            </section>

            <section className="panel-sources">
              <div className="section-heading">
                <span className="section-label">SOURCE CONSTELLATION</span>
                <small>Original links · no walled garden</small>
              </div>
              <div className="source-list">
                {node.sources.map((source, index) => (
                  <a key={`${source.name}-${index}`} className="source-row" href={source.url} target="_blank" rel="noreferrer">
                    <span className="source-favicon">{source.name[0]}</span>
                    <span className="source-copy"><strong>{source.name}</strong><small>{sourceKind(source.name)}</small></span>
                    <span className="source-open">OPEN ↗</span>
                  </a>
                ))}
              </div>
            </section>
          </div>
        </div>

        {related.length > 0 && (
          <footer className="related-signals">
            <div className="section-heading">
              <span className="section-label">RELATED SIGNALS</span>
              <small>Follow a synapse</small>
            </div>
            <div className="related-list">
              {related.map((relatedNode) => (
                <button
                  type="button"
                  key={relatedNode.id}
                  style={{ '--related-color': CATEGORIES[relatedNode.category].color }}
                  onClick={() => focusNode(relatedNode.id)}
                >
                  <i />
                  <span>{relatedNode.title}</span>
                  <small>{CATEGORIES[relatedNode.category].label}</small>
                  <b>→</b>
                </button>
              ))}
            </div>
          </footer>
        )}
      </article>
    </div>
  )
}
