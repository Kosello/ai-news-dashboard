import { useMemo, useState } from 'react'

const EMPTY_FORM = { label: '', kind: 'local_ssh', host: '', user: '', model_name: '', voice: '', base_url: '', key_env: '' }

function voiceLabel(voice) {
  if (!voice) return ''
  return typeof voice === 'string' ? voice : `${voice.name || voice.id}${voice.language ? ` (${voice.language})` : ''}`
}

export function TtsSettings({ settings, saving = false, error = null, onSave, onScanTts, ttsScan }) {
  const tts = settings?.tts
  const providers = useMemo(() => tts?.providers || [], [tts?.providers])
  const primary = tts?.primary?.key || ''
  const fallbacks = useMemo(() => (tts?.fallbacks || []).map((f) => f.key), [tts?.fallbacks])
  const [selectedPrimary, setSelectedPrimary] = useState(primary)
  const [selectedFallbacks, setSelectedFallbacks] = useState(fallbacks)
  const [form, setForm] = useState({ ...EMPTY_FORM })
  const [editing, setEditing] = useState(null)
  const [scanning, setScanning] = useState(false)
  const [scanError, setScanError] = useState(null)

  const enabledProviders = useMemo(() => providers.filter((p) => p.enabled), [providers])

  const fallbackChoices = (index) => {
    const usedByOtherRows = new Set(selectedFallbacks.filter((key, rowIndex) => rowIndex !== index))
    return enabledProviders.filter((p) => p.key !== selectedPrimary && !usedByOtherRows.has(p.key))
  }

  const saveRouting = async () => {
    if (!selectedPrimary) return
    await onSave({ tts: { primary: selectedPrimary, fallbacks: selectedFallbacks } })
  }

  const addFallback = () => {
    const candidate = enabledProviders.find((p) => p.key !== selectedPrimary && !selectedFallbacks.includes(p.key))
    if (candidate) setSelectedFallbacks((current) => [...current, candidate.key])
  }

  const removeFallback = (index) => {
    setSelectedFallbacks((current) => current.filter((_, rowIndex) => rowIndex !== index))
  }

  const moveFallback = (index, direction) => {
    const target = index + direction
    if (target < 0 || target >= selectedFallbacks.length) return
    setSelectedFallbacks((current) => {
      const next = [...current]
      ;[next[index], next[target]] = [next[target], next[index]]
      return next
    })
  }

  const addProvider = async (event) => {
    event.preventDefault()
    if (!form.label.trim() || !form.model_name.trim()) return
    const result = await onSave({
      tts_provider: {
        action: 'create',
        label: form.label.trim(),
        kind: form.kind,
        host: form.host.trim(),
        user: form.user.trim(),
        model_name: form.model_name.trim(),
        voice: form.voice.trim(),
        base_url: form.base_url.trim(),
        key_env: form.key_env.trim(),
      },
    })
    if (result) setForm({ ...EMPTY_FORM })
  }

  const startEditing = (provider) => {
    setEditing({ key: provider.key, label: provider.label, kind: provider.kind, host: provider.host, user: provider.user, model_name: provider.model_name, voice: provider.voice, base_url: provider.base_url, key_env: provider.key_env })
  }

  const saveProvider = async (event) => {
    event.preventDefault()
    if (!editing?.label.trim() || !editing.model_name.trim()) return
    const result = await onSave({
      tts_provider: {
        action: 'update',
        key: editing.key,
        label: editing.label.trim(),
        kind: editing.kind,
        host: editing.host.trim(),
        user: editing.user.trim(),
        model_name: editing.model_name.trim(),
        voice: editing.voice.trim(),
        base_url: editing.base_url.trim(),
        key_env: editing.key_env.trim(),
      },
    })
    if (result) setEditing(null)
  }

  const runScan = async () => {
    setScanning(true)
    setScanError(null)
    try {
      await onScanTts()
    } catch (err) {
      setScanError(String(err?.message || err))
    } finally {
      setScanning(false)
    }
  }

  const addFromScan = async (engine) => {
    const result = await onSave({
      tts_provider: {
        action: 'create',
        label: engine.label,
        kind: engine.kind,
        host: engine.host,
        user: 'kosello',
        model_name: engine.model_name,
        voice: engine.voice,
        base_url: '',
        key_env: '',
      },
    })
    if (result) {
      // refresh scan so the newly added provider shows as already present
      await onScanTts()
    }
  }

  const scanEngines = ttsScan?.engines || []
  const scanHosts = ttsScan?.hosts || {}
  const existingKeys = new Set(providers.map((p) => p.key))

  const renderVoiceSelect = (provider, value, onChange) => {
    const voices = provider?.voices || []
    if (!voices.length) {
      return <input value={value || ''} onChange={(event) => onChange(event.target.value)} aria-label="Voice" placeholder="voice id" />
    }
    return (
      <select value={value || ''} onChange={(event) => onChange(event.target.value)} aria-label="Voice">
        {!value && <option value="" disabled>Select a voice</option>}
        {voices.map((v) => <option key={v.id} value={v.id}>{voiceLabel(v)}</option>)}
      </select>
    )
  }

  if (!tts) {
    return <section className="settings-card"><p className="muted-copy">TTS provider settings are loading.</p></section>
  }

  return (
    <section className="settings-card" aria-labelledby="tts-settings-title">
      <div className="settings-card__header">
        <div>
          <span className="eyebrow">Voice / TTS</span>
          <h2 id="tts-settings-title">Choose the voice engine</h2>
          <p>Pick which model reads your briefings, then choose a voice for it. Attach your own local SSH model or an HTTP endpoint like ElevenLabs. API keys stay on the server.</p>
        </div>
        <span className="settings-card__mark" aria-hidden="true">♪</span>
      </div>

      <div className="settings-route-grid">
        <label className="settings-field">
          <span>Primary voice</span>
          <select value={selectedPrimary} onChange={(event) => setSelectedPrimary(event.target.value)}>
            {enabledProviders.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
          </select>
          {(() => {
            const p = enabledProviders.find((item) => item.key === selectedPrimary)
            if (!p) return null
            const voices = p.voices || []
            if (!voices.length) return null
            return (
              <select value={p.voice || ''} onChange={(event) => onSave({ tts_provider: { action: 'update', key: p.key, voice: event.target.value } })} aria-label="Primary voice">
                {voices.map((v) => <option key={v.id} value={v.id}>{voiceLabel(v)}</option>)}
              </select>
            )
          })()}
          {tts.primary && <small>{tts.primary.label} · applies to future briefings</small>}
        </label>

        <div className="settings-field">
          <span>Fallback order</span>
          <div className="fallback-list">
            {selectedFallbacks.length ? selectedFallbacks.map((key, index) => (
              <div className="fallback-row" key={`${key}-${index}`}>
                <span className="fallback-row__number">{index + 1}</span>
                <select value={key} onChange={(event) => setSelectedFallbacks((current) => current.map((item, rowIndex) => rowIndex === index ? event.target.value : item))}>
                  {fallbackChoices(index).map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
                </select>
                {(() => {
                  const p = enabledProviders.find((item) => item.key === key)
                  if (!p || !(p.voices || []).length) return null
                  return (
                    <select value={p.voice || ''} onChange={(event) => onSave({ tts_provider: { action: 'update', key: p.key, voice: event.target.value } })} aria-label="Fallback voice">
                      {p.voices.map((v) => <option key={v.id} value={v.id}>{voiceLabel(v)}</option>)}
                    </select>
                  )
                })()}
                <button type="button" className="icon-action" onClick={() => moveFallback(index, -1)} disabled={index === 0} aria-label="Move fallback up">↑</button>
                <button type="button" className="icon-action" onClick={() => moveFallback(index, 1)} disabled={index === selectedFallbacks.length - 1} aria-label="Move fallback down">↓</button>
                <button type="button" className="icon-action" onClick={() => removeFallback(index)} aria-label="Remove fallback">×</button>
              </div>
            )) : <p className="muted-copy">No fallback selected. The primary voice will be the only one used.</p>}
          </div>
          <button type="button" className="text-action" onClick={addFallback} disabled={!enabledProviders.some((p) => p.key !== selectedPrimary && !selectedFallbacks.includes(p.key))}>＋ Add fallback</button>
        </div>
      </div>

      <div className="settings-card__actions">
        <button type="button" className="primary-button" onClick={saveRouting} disabled={saving || !selectedPrimary}>{saving ? 'Saving…' : 'Save voice routing'}</button>
        <span className="settings-help">Existing running jobs keep their voice snapshot.</span>
      </div>

      <div className="settings-divider" />
      <div className="settings-subheading"><div><span className="eyebrow">Voice catalog</span><h3>Available voice engines</h3></div><span className="section-count">{providers.length}</span></div>

      <div className="route-option-list">
        {providers.map((p) => editing?.key === p.key ? (
          <form className="route-option route-option--editing" key={p.key} onSubmit={saveProvider}>
            <input value={editing.label} onChange={(event) => setEditing((current) => ({ ...current, label: event.target.value }))} aria-label="Voice label" />
            <select value={editing.kind} onChange={(event) => setEditing((current) => ({ ...current, kind: event.target.value }))} aria-label="Provider kind">
              <option value="local_ssh">Local SSH model</option>
              <option value="http">HTTP endpoint (e.g. ElevenLabs)</option>
            </select>
            {editing.kind === 'local_ssh' ? (
              <>
                <input value={editing.host} onChange={(event) => setEditing((current) => ({ ...current, host: event.target.value }))} aria-label="Host" placeholder="host" />
                <input value={editing.user} onChange={(event) => setEditing((current) => ({ ...current, user: event.target.value }))} aria-label="User" placeholder="user" />
                <input value={editing.model_name} onChange={(event) => setEditing((current) => ({ ...current, model_name: event.target.value }))} aria-label="Model name" placeholder="model" />
                {renderVoiceSelect(p, editing.voice, (voice) => setEditing((current) => ({ ...current, voice })))}
              </>
            ) : (
              <>
                <input value={editing.base_url} onChange={(event) => setEditing((current) => ({ ...current, base_url: event.target.value }))} aria-label="Base URL" placeholder="https://api.elevenlabs.io/v1/text-to-speech/{voice}" />
                <input value={editing.model_name} onChange={(event) => setEditing((current) => ({ ...current, model_name: event.target.value }))} aria-label="Model name" placeholder="eleven_multilingual_v2" />
                <input value={editing.voice} onChange={(event) => setEditing((current) => ({ ...current, voice: event.target.value }))} aria-label="Voice ID" placeholder="voice id" />
                <input value={editing.key_env} onChange={(event) => setEditing((current) => ({ ...current, key_env: event.target.value }))} aria-label="API key env var" placeholder="ELEVENLABS_API_KEY" />
              </>
            )}
            <div className="route-option__actions"><button type="submit" className="primary-button" disabled={saving || !editing.label.trim() || !editing.model_name.trim()}>Save</button><button type="button" className="text-action" onClick={() => setEditing(null)}>Cancel</button></div>
          </form>
        ) : (
          <div className={`route-option ${p.enabled ? '' : 'route-option--disabled'}`} key={p.key}>
            <div className="route-option__copy"><strong>{p.label}</strong><span>{p.kind === 'http' ? 'HTTP endpoint' : 'Local SSH'} · <code>{p.model_name}</code>{p.voice ? ` · voice: ${voiceLabel(p.voice)}` : ''}{p.key_env ? ` · key: ${p.key_env}` : ''}</span></div>
            <span className="route-option__state">{p.built_in ? 'Built-in' : p.enabled ? 'Enabled' : 'Disabled'}</span>
            <div className="route-option__actions"><button type="button" className="text-action" onClick={() => startEditing(p)}>Edit</button>{!p.built_in && <button type="button" className="text-action" onClick={() => onSave({ tts_provider: { action: 'toggle', key: p.key, enabled: !p.enabled } })}>{p.enabled ? 'Disable' : 'Enable'}</button>}</div>
          </div>
        ))}
      </div>

      <div className="settings-subheading"><div><span className="eyebrow">Scan local voices</span><h3>Discover TTS engines on your machines</h3></div></div>
      <p className="muted-copy">Probe the PC and Jetson for installed TTS engines and their voices, then add them to the catalog with one click.</p>
      <div className="settings-card__actions">
        <button type="button" className="secondary-button" onClick={runScan} disabled={scanning || saving}>{scanning ? 'Scanning…' : 'Scan local voices'}</button>
      </div>
      {scanError && <div className="settings-status settings-status--error" role="alert">{scanError}</div>}
      {scanEngines.length > 0 && (
        <div className="route-option-grid">
          {scanEngines.map((engine) => {
            const already = existingKeys.has(engine.key)
            const hostReachable = scanHosts[engine.host]?.reachable
            return (
              <div className={`route-option ${already ? 'route-option--disabled' : ''}`} key={engine.key}>
                <div className="route-option__copy">
                  <strong>{engine.label}</strong>
                  <span>{engine.host} · <code>{engine.model_name}</code>{engine.voices?.length ? ` · ${engine.voices.length} voice${engine.voices.length === 1 ? '' : 's'}` : ''}</span>
                </div>
                <span className="route-option__state">{already ? 'Added' : hostReachable === false ? 'Host offline' : 'Discovered'}</span>
                <div className="route-option__actions">
                  {!already && <button type="button" className="text-action" onClick={() => addFromScan(engine)} disabled={saving}>Add</button>}
                </div>
              </div>
            )
          })}
        </div>
      )}
      {ttsScan && scanEngines.length === 0 && <p className="muted-copy">No TTS engines discovered. Check that the PC and Jetson are reachable.</p>}

      <form className="add-route-form" onSubmit={addProvider}>
        <div className="settings-subheading"><div><span className="eyebrow">Add a voice</span><h3>Attach your own model or endpoint</h3></div></div>
        <div className="add-route-form__grid">
          <label className="settings-field"><span>Display name</span><input value={form.label} onChange={(event) => setForm((current) => ({ ...current, label: event.target.value }))} placeholder="e.g. My ElevenLabs voice" /></label>
          <label className="settings-field"><span>Kind</span><select value={form.kind} onChange={(event) => setForm((current) => ({ ...current, kind: event.target.value }))}><option value="local_ssh">Local SSH model</option><option value="http">HTTP endpoint (e.g. ElevenLabs)</option></select></label>
          {form.kind === 'local_ssh' ? (
            <>
              <label className="settings-field"><span>Host</span><input value={form.host} onChange={(event) => setForm((current) => ({ ...current, host: event.target.value }))} placeholder="192.168.1.20" /></label>
              <label className="settings-field"><span>User</span><input value={form.user} onChange={(event) => setForm((current) => ({ ...current, user: event.target.value }))} placeholder="kosello" /></label>
              <label className="settings-field"><span>Model name</span><input value={form.model_name} onChange={(event) => setForm((current) => ({ ...current, model_name: event.target.value }))} placeholder="kokoro" /></label>
              <label className="settings-field"><span>Voice</span><input value={form.voice} onChange={(event) => setForm((current) => ({ ...current, voice: event.target.value }))} placeholder="af_heart" /></label>
            </>
          ) : (
            <>
              <label className="settings-field"><span>Base URL</span><input value={form.base_url} onChange={(event) => setForm((current) => ({ ...current, base_url: event.target.value }))} placeholder="https://api.elevenlabs.io/v1/text-to-speech/{voice}" /></label>
              <label className="settings-field"><span>Model name</span><input value={form.model_name} onChange={(event) => setForm((current) => ({ ...current, model_name: event.target.value }))} placeholder="eleven_multilingual_v2" /></label>
              <label className="settings-field"><span>Voice ID</span><input value={form.voice} onChange={(event) => setForm((current) => ({ ...current, voice: event.target.value }))} placeholder="voice id" /></label>
              <label className="settings-field"><span>API key env var</span><input value={form.key_env} onChange={(event) => setForm((current) => ({ ...current, key_env: event.target.value }))} placeholder="ELEVENLABS_API_KEY" /></label>
            </>
          )}
        </div>
        <button type="submit" className="secondary-button" disabled={saving || !form.label.trim() || !form.model_name.trim()}>{saving ? 'Saving…' : 'Add voice engine'}</button>
      </form>
      {error && <div className="settings-status settings-status--error" role="alert">{error}</div>}
    </section>
  )
}
