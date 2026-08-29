const NAV_ITEMS = [
  { id: 'for-you', label: 'For You', icon: '✦' },
  { id: 'explore', label: 'Explore', icon: '⌕' },
  { id: 'briefing', label: 'Briefing', icon: '▶' },
  { id: 'library', label: 'Library', icon: '▱' },
  { id: 'you', label: 'You', icon: '◌' },
]

export function BottomNav({ activeView, onNavigate, queueCount = 0 }) {
  return (
    <nav className="bottom-nav" aria-label="Main navigation">
      {NAV_ITEMS.map((item) => (
        <button
          key={item.id}
          type="button"
          className={`bottom-nav__item ${activeView === item.id ? 'is-active' : ''}`}
          onClick={() => onNavigate(item.id)}
        >
          <span className="bottom-nav__icon" aria-hidden="true">{item.icon}</span>
          <span>{item.label}</span>
          {item.id === 'you' && queueCount > 0 && <span className="bottom-nav__badge">{queueCount}</span>}
        </button>
      ))}
    </nav>
  )
}
