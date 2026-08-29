import { useEffect, useMemo, useState } from 'react'

const EMPTY_FORM = { label: '', provider: '', model: '' }

function routeKeys(routes = []) {
  return routes.map((route) => route.key)
}

export function CurationSettings({ settings, saving = false, error = null, onSave }) {
  const curation = settings?.curation
  const options = useMemo(() => curation?.options || [], [curation?.options])
  const providers = useMemo(() => curation?.available_providers || [], [curation?.available_providers])
  const savedPrimary = curation?.primary?.key || ''
  const savedFallbacks = useMemo(() => routeKeys(curation?.fallbacks), [curation?.fallbacks])
  const [primary, setPrimary] = useState(savedPrimary)
  const [fallbacks, setFallbacks] = useState(savedFallbacks)
  const [form, setForm] = useState({
    ...EMPTY_FORM,
    provider: providers[0]?.value || '',
  })
  const [editing, setEditing] = useState(null)

  useEffect(() => {
    if (!curation) return
    setPrimary(savedPrimary)
    setFallbacks(savedFallbacks)
  }, [curation, savedFallbacks, savedPrimary])

  useEffect(() => {
    if (!form.provider && providers[0]?.value) {
      setForm((current) => ({ ...current, provider: providers[0].value }))
    }
  }, [form.provider, providers])

  const enabledOptions = useMemo(() => options.filter((option) => option.enabled), [options])
  const primaryOption = options.find((option) => option.key === primary)

  const fallbackChoices = (index) => {
    const usedByOtherRows = new Set(fallbacks.filter((key, rowIndex) => rowIndex !== index))
    return enabledOptions.filter((option) => option.key !== primary && !usedByOtherRows.has(option.key))
  }

  const saveRouting = async () => {
    if (!primary) return
    await onSave({ curation: { primary, fallbacks } })
  }

  const addFallback = () => {
    const candidate = enabledOptions.find((option) => option.key !== primary && !fallbacks.includes(option.key))
    if (candidate) setFallbacks((current) => [...current, candidate.key])
  }

  const removeFallback = (index) => {
    setFallbacks((current) => current.filter((_, rowIndex) => rowIndex !== index))
  }

  const moveFallback = (index, direction) => {
    const target = index + direction
    if (target < 0 || target >= fallbacks.length) return
    setFallbacks((current) => {
      const next = [...current]
      ;[next[index], next[target]] = [next[target], next[index]]
      return next
    })
  }

  const addOption = async (event) => {
    event.preventDefault()
    if (!form.label.trim() || !form.model.trim() || !form.provider) return
    const result = await onSave({
      curation_option: {
        action: 'create',
        label: form.label.trim(),
        provider: form.provider,
        model: form.model.trim(),
      },
    })
    if (result) setForm({ ...EMPTY_FORM, provider: providers[0]?.value || '' })
  }

  const startEditing = (option) => {
    setEditing({ key: option.key, label: option.label, provider: option.provider, model: option.model })
  }

  const saveOption = async (event) => {
    event.preventDefault()
    if (!editing?.label.trim() || !editing.model.trim()) return
    const result = await onSave({
      curation_option: {
        action: 'update',
        key: editing.key,
        label: editing.label.trim(),
        provider: editing.provider,
        model: editing.model.trim(),
      },
    })
    if (result) setEditing(null)
  }

  if (!curation) {
    return <section className="settings-card"><p className="muted-copy">Curation route settings are loading.</p></section>
  }

  return (
    <section className="settings-card" aria-labelledby="curation-settings-title">
      <div className="settings-card__header">
        <div>
          <span className="eyebrow">Curation brain</span>
          <h2 id="curation-settings-title">Choose the feed model</h2>
          <p>These routes classify, summarize, and rank new signals. Provider credentials stay outside the dashboard.</p>
        </div>
        <span className="settings-card__mark" aria-hidden="true">⌁</span>
      </div>

      <div className="settings-route-grid">
        <label className="settings-field">
          <span>Primary model</span>
          <select value={primary} onChange={(event) => setPrimary(event.target.value)}>
            {enabledOptions.map((option) => <option key={option.key} value={option.key}>{option.label} · {option.model}</option>)}
          </select>
          {primaryOption && <small>{primaryOption.provider_label} · applies to future curation runs</small>}
        </label>

        <div className="settings-field">
          <span>Fallback order</span>
          <div className="fallback-list">
            {fallbacks.length ? fallbacks.map((key, index) => (
              <div className="fallback-row" key={`${key}-${index}`}>
                <span className="fallback-row__number">{index + 1}</span>
                <select value={key} onChange={(event) => setFallbacks((current) => current.map((item, rowIndex) => rowIndex === index ? event.target.value : item))}>
                  {fallbackChoices(index).map((option) => <option key={option.key} value={option.key}>{option.label} · {option.model}</option>)}
                </select>
                <button type="button" className="icon-action" onClick={() => moveFallback(index, -1)} disabled={index === 0} aria-label="Move fallback up">↑</button>
                <button type="button" className="icon-action" onClick={() => moveFallback(index, 1)} disabled={index === fallbacks.length - 1} aria-label="Move fallback down">↓</button>
                <button type="button" className="icon-action" onClick={() => removeFallback(index)} aria-label="Remove fallback">×</button>
              </div>
            )) : <p className="muted-copy">No fallback selected. The primary route will be the only route used.</p>}
          </div>
          <button type="button" className="text-action" onClick={addFallback} disabled={!enabledOptions.some((option) => option.key !== primary && !fallbacks.includes(option.key))}>＋ Add fallback</button>
        </div>
      </div>

      <div className="settings-card__actions">
        <button type="button" className="primary-button" onClick={saveRouting} disabled={saving || !primary}>{saving ? 'Saving…' : 'Save curation routing'}</button>
        <span className="settings-help">Existing running jobs keep their route snapshot.</span>
      </div>

      <div className="settings-divider" />
      <div className="settings-subheading"><div><span className="eyebrow">Route catalog</span><h3>Model and fallback options</h3></div><span className="section-count">{options.length}</span></div>
      <p className="settings-help">Add model IDs for providers already configured on the Pi. No API keys or arbitrary endpoints are accepted here.</p>

      <div className="route-option-list">
        {options.map((option) => editing?.key === option.key ? (
          <form className="route-option route-option--editing" key={option.key} onSubmit={saveOption}>
            <input value={editing.label} onChange={(event) => setEditing((current) => ({ ...current, label: event.target.value }))} aria-label="Route label" />
            <select value={editing.provider} onChange={(event) => setEditing((current) => ({ ...current, provider: event.target.value }))} aria-label="Route provider">
              {providers.map((provider) => <option key={provider.value} value={provider.value}>{provider.label}</option>)}
            </select>
            <input value={editing.model} onChange={(event) => setEditing((current) => ({ ...current, model: event.target.value }))} aria-label="Model ID" />
            <div className="route-option__actions"><button type="submit" className="primary-button" disabled={saving}>Save</button><button type="button" className="text-action" onClick={() => setEditing(null)}>Cancel</button></div>
          </form>
        ) : (
          <div className={`route-option ${option.enabled ? '' : 'route-option--disabled'}`} key={option.key}>
            <div className="route-option__copy"><strong>{option.label}</strong><span>{option.provider_label} · <code>{option.model}</code></span></div>
            <span className="route-option__state">{option.enabled ? 'Enabled' : 'Disabled'}</span>
            <div className="route-option__actions"><button type="button" className="text-action" onClick={() => startEditing(option)}>Edit</button><button type="button" className="text-action" onClick={() => onSave({ curation_option: { action: 'toggle', key: option.key, enabled: !option.enabled } })}>{option.enabled ? 'Disable' : 'Enable'}</button></div>
          </div>
        ))}
      </div>

      <form className="add-route-form" onSubmit={addOption}>
        <div className="settings-subheading"><div><span className="eyebrow">Add an option</span><h3>Register another model</h3></div></div>
        <div className="add-route-form__grid">
          <label className="settings-field"><span>Display name</span><input value={form.label} onChange={(event) => setForm((current) => ({ ...current, label: event.target.value }))} placeholder="e.g. Qwen curator" /></label>
          <label className="settings-field"><span>Provider</span><select value={form.provider} onChange={(event) => setForm((current) => ({ ...current, provider: event.target.value }))}>{providers.map((provider) => <option key={provider.value} value={provider.value}>{provider.label}</option>)}</select></label>
          <label className="settings-field"><span>Exact model ID</span><input value={form.model} onChange={(event) => setForm((current) => ({ ...current, model: event.target.value }))} placeholder="provider model identifier" /></label>
        </div>
        <button type="submit" className="secondary-button" disabled={saving || !form.label.trim() || !form.model.trim() || !form.provider}>{saving ? 'Saving…' : 'Add model option'}</button>
      </form>
      {error && <div className="settings-status settings-status--error" role="alert">{error}</div>}
    </section>
  )
}
