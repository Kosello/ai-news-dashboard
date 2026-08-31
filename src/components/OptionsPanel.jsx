import { useState } from 'react'
import { useStore } from '../store'

export function OptionsPanel() {
  const { settings, settingsOpen, settingsSaving, settingsError, closeSettings, updateSettings } = useStore()
  const [blacklistInput, setBlacklistInput] = useState('')

  if (!settingsOpen) return null

  const toggleYoutube = () => updateSettings({ youtube_enabled: !settings.youtube_enabled })
  const toggleYoutubeSearch = () => updateSettings({ youtube_search_enabled: !settings.youtube_search_enabled })
  const saveBlacklist = () => updateSettings({ source_blacklist: blacklistInput })

  const manualHost = (settings.manual_briefing_tts_host || 'pc').toLowerCase()
  const setManualHost = (host) => updateSettings({ manual_briefing_tts_host: host })
  const hostOptions = [
    { value: 'pc', label: 'PC', hint: 'RTX 3090 (Ella 1.7B) — fastest' },
    { value: 'jetson', label: 'Jetson', hint: 'Quiet 3–6am window' },
    { value: 'auto', label: 'Auto', hint: 'Let the pipeline decide' },
  ]

  return (
    <div className="options-overlay" onClick={closeSettings}>
      <aside className="options-panel" onClick={(event) => event.stopPropagation()}>
        <header className="options-header">
          <h2>OPTIONS</h2>
          <button type="button" className="options-close" onClick={closeSettings} aria-label="Close options">×</button>
        </header>

        <section className="options-section">
          <div className="options-section-head">
            <span>MODERATION</span>
            <small>Who decides what reaches the feed</small>
          </div>

          <div className="option-row">
            <div className="option-copy">
              <strong>Model worker — always moderates</strong>
              <small>Every new signal is held in a queue. The model worker reviews it, approves or rejects, and only approved signals reach the feed. The brain never auto-publishes.</small>
            </div>
            <span className="option-badge">ON</span>
          </div>
        </section>

        <section className="options-section">
          <div className="options-section-head">
            <span>BRIEFING AUDIO</span>
            <small>Where manual briefings are generated</small>
          </div>

          <div className="option-row">
            <div className="option-copy">
              <strong>Manual briefing voice host</strong>
              <small>Manual briefings use this host. Nightly 3am briefings always use the Jetson window.</small>
            </div>
            <div className="host-options">
              {hostOptions.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  title={opt.hint}
                  className={`host-option ${manualHost === opt.value ? 'on' : ''}`}
                  onClick={() => setManualHost(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
        </section>

        <section className="options-section">
          <div className="options-section-head">
            <span>SOURCES</span>
            <small>Which feeds the brain ingests</small>
          </div>

          <div className="option-row">
            <div className="option-copy">
              <strong>YouTube videos</strong>
              <small>Curated channels plus discovery search. Videos get real thumbnails and inline embeds.</small>
            </div>
            <button
              type="button"
              className={`option-toggle ${settings.youtube_enabled ? 'on' : ''}`}
              onClick={toggleYoutube}
              aria-pressed={settings.youtube_enabled}
            >
              <i />
            </button>
          </div>

          <div className="option-row">
            <div className="option-copy">
              <strong>YouTube discovery</strong>
              <small>
                Searches beyond tracked channels using your learned topics — up to {settings.youtube_search_max_queries ?? 6} queries × {settings.youtube_search_results_per_query ?? 5} results per cycle.
              </small>
            </div>
            <button
              type="button"
              className={`option-toggle ${settings.youtube_search_enabled ? 'on' : ''}`}
              onClick={toggleYoutubeSearch}
              aria-pressed={settings.youtube_search_enabled}
            >
              <i />
            </button>
          </div>
        </section>

        <section className="options-section">
          <div className="options-section-head">
            <span>BLACKLIST</span>
            <small>Hide sources you don't want</small>
          </div>

          <div className="blacklist-row">
            <input
              type="text"
              className="blacklist-input"
              placeholder={settings.source_blacklist || 'e.g. The Decoder, Ars Technica'}
              value={blacklistInput}
              onChange={(e) => setBlacklistInput(e.target.value)}
            />
            <button type="button" className="blacklist-save" onClick={saveBlacklist}>
              Save
            </button>
          </div>
          {settings.source_blacklist && (
            <div className="blacklist-current">
              <small>Current: {settings.source_blacklist}</small>
            </div>
          )}
        </section>

        {settingsSaving && <div className="options-status">Saving…</div>}
        {settingsError && <div className="options-status options-status--error">{settingsError}</div>}
      </aside>
    </div>
  )
}