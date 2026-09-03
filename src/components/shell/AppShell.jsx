import { BottomNav } from './BottomNav'
import { DesktopRail } from './DesktopRail'

const TITLES = {
  'for-you': 'For You',
  explore: 'Explore',
  briefing: 'Briefing',
  library: 'Library',
  you: 'You',
  system: 'Activity & review',
}
export function AppShell({ activeView, onNavigate, queueCount = 0, children }) {
  return (
    <div className="app-shell">
      <DesktopRail activeView={activeView} onNavigate={onNavigate} queueCount={queueCount} />
      <div className="app-content">
        <header className="topbar">
          <button className="mobile-brand" type="button" onClick={() => onNavigate('for-you')} aria-label="Go to For You">
            <span className="brand-mark" aria-hidden="true">✦</span>
            <span>Signal Desk</span>
          </button>
          <div className="topbar-title">
            <span className="topbar-kicker">AI intelligence, made readable</span>
            <h1>{TITLES[activeView] || 'Signal Desk'}</h1>
          </div>
          <div className="topbar-actions">
            <button className="icon-button" type="button" onClick={() => onNavigate('explore')} aria-label="Search and explore">
              <span aria-hidden="true">⌕</span>
            </button>
            <button className="icon-button" type="button" onClick={() => onNavigate('system')} aria-label="Open AI settings">
              <span aria-hidden="true">⚙</span>
            </button>
            <button className="profile-button" type="button" onClick={() => onNavigate('you')} aria-label="Open your profile">
              PK
            </button>
          </div>
        </header>
        <main className="page-main">{children}</main>
      </div>
      <BottomNav activeView={activeView} onNavigate={onNavigate} queueCount={queueCount} />
    </div>
  )
}
