const NAV_ITEMS = [
  { id: 'for-you', label: 'For You', icon: '✦' },
  { id: 'explore', label: 'Explore', icon: '⌕' },
  { id: 'briefing', label: 'Briefing', icon: '▶' },
  { id: 'library', label: 'Library', icon: '▱' },
  { id: 'you', label: 'You', icon: '◌' },
]

export function DesktopRail({ activeView, onNavigate, queueCount = 0 }) {
  return (
    <aside className="desktop-rail">
      <button className="rail-brand" type="button" onClick={() => onNavigate('for-you')}>
        <span className="brand-mark" aria-hidden="true">✦</span>
        <span>
          <strong>Signal Desk</strong>
          <small>Personal AI briefing</small>
        </span>
      </button>
      <nav className="rail-nav" aria-label="Main navigation">
        <p className="rail-label">Workspace</p>
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`rail-link ${activeView === item.id ? 'is-active' : ''}`}
            onClick={() => onNavigate(item.id)}
          >
            <span className="rail-icon" aria-hidden="true">{item.icon}</span>
            <span>{item.label}</span>
            {item.id === 'you' && queueCount > 0 && <span className="rail-count">{queueCount}</span>}
          </button>
        ))}
      </nav>
      <div className="rail-system">
        <p className="rail-label">System</p>
        <button type="button" className="rail-link rail-link--muted" onClick={() => onNavigate('system')}>
          <span className="rail-icon" aria-hidden="true">⌁</span>
          <span>Activity & review</span>
          {queueCount > 0 && <span className="rail-count">{queueCount}</span>}
        </button>
        <div className="rail-status"><span className="status-dot" /> AI curation active</div>
      </div>
    </aside>
  )
}
