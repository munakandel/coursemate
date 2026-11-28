import { useEffect, useState } from 'react'
import { getModels, selectModel } from '../lib/api'

const SPEED = { fast: 'Fast', medium: 'Medium', slow: 'Slow', 'very slow': 'Very slow', unknown: '?' }

// Pick the local model that writes the cards. Installed models are selectable (black);
// models this machine doesn't have are shown greyed out with the command to get them.
export default function ModelPicker({ onError }) {
  const [data, setData] = useState(null)
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)

  const load = () => getModels().then(setData).catch((e) => onError?.(e.message))
  useEffect(() => { load() }, [])

  const choose = async (name) => {
    if (!name || name === data?.selected) return
    setSaving(true)
    try {
      const { selected } = await selectModel(name)
      setData((d) => ({ ...d, selected }))
    } catch (e) {
      onError?.(e.message)
    } finally {
      setSaving(false)
    }
  }

  if (!data) return null
  const installed = data.models.filter((m) => m.installed)
  const missing = data.models.filter((m) => !m.installed)

  return (
    <div className="model-picker">
      <label>
        <span>Model</span>
        <select value={data.selected} disabled={saving || !data.ollama_running}
          onChange={(e) => choose(e.target.value)} aria-label="Model that writes the flashcards">
          {!data.models.some((m) => m.name === data.selected) && <option value={data.selected}>{data.selected}</option>}
          {installed.map((m) => (
            <option key={m.name} value={m.name}>
              {m.label} · {m.tier}{m.recommended ? ' ★' : ''}
            </option>
          ))}
          {missing.length > 0 && (
            <optgroup label="Not installed on this computer">
              {missing.map((m) => (
                <option key={m.name} value={m.name} disabled>
                  {m.label} ({m.broken ? 'damaged, reinstall' : 'not installed'})
                </option>
              ))}
            </optgroup>
          )}
        </select>
      </label>
      <button className="small-btn" onClick={() => { setOpen((o) => !o); if (!open) load() }}
        aria-expanded={open}>
        Which model?
      </button>

      {open && (
        <div className="model-guide" role="dialog" aria-label="Choosing a model">
          <div className="model-guide-head">
            <strong>Choosing a model</strong>
            <button className="drive-close" onClick={() => setOpen(false)} aria-label="Close">×</button>
          </div>
          {!data.ollama_running && (
            <p className="model-warning">Ollama isn’t running, so installed models can’t be checked. Start it with <code>ollama serve</code>.</p>
          )}
          <p className="model-hint">Bigger models write better cards but are slower on a laptop without a
            graphics card. Times below are for a laptop without one. Start with the ★ model if your computer has 8 GB of RAM or more,
            otherwise use Llama 3.2 3B.</p>
          <ul>
            {data.models.map((m) => (
              <li key={m.name}
                className={`model-row ${m.installed ? 'installed' : 'missing'} ${m.name === data.selected ? 'selected' : ''}`}>
                <button disabled={!m.installed || saving} onClick={() => choose(m.name)}
                  title={m.installed ? `Use ${m.label}` : 'Not installed on this computer'}>
                  <span className="model-name">
                    {m.label}{m.recommended ? ' ★' : ''}
                    {m.name === data.selected && <em> · in use</em>}
                  </span>
                  <span className="model-meta">
                    {m.tier} · {m.time || SPEED[m.speed] || m.speed}
                    {m.ram_gb ? ` · ${m.ram_gb} GB RAM` : ''}{m.size_gb ? ` · ${m.size_gb} GB download` : ''}
                  </span>
                  <span className="model-best">{m.best_for}</span>
                  {m.broken && <span className="model-best">Listed by Ollama but its files are missing. Reinstall it:</span>}
                  {m.pull && <code className="model-pull">{m.pull}</code>}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
