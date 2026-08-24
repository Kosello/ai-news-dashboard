import { useEffect, useState } from 'react'

const BOOT_STEPS = [
  'Initializing spatial index',
  'Mapping semantic clusters',
  'Opening curation core',
]

export function BootSequence() {
  const [visible, setVisible] = useState(() => sessionStorage.getItem('aks-boot-seen') !== '1')
  const [step, setStep] = useState(0)
  const [leaving, setLeaving] = useState(false)

  useEffect(() => {
    if (!visible) return undefined
    const steps = [
      window.setTimeout(() => setStep(1), 420),
      window.setTimeout(() => setStep(2), 900),
      window.setTimeout(() => setLeaving(true), 1450),
      window.setTimeout(() => {
        sessionStorage.setItem('aks-boot-seen', '1')
        setVisible(false)
      }, 1900),
    ]
    return () => steps.forEach(window.clearTimeout)
  }, [visible])

  if (!visible) return null

  const skip = () => {
    sessionStorage.setItem('aks-boot-seen', '1')
    setLeaving(true)
    window.setTimeout(() => setVisible(false), 280)
  }

  return (
    <button type="button" className={`boot-sequence ${leaving ? 'is-leaving' : ''}`} onClick={skip} aria-label="Skip intro">
      <div className="boot-orbit boot-orbit--one" />
      <div className="boot-orbit boot-orbit--two" />
      <div className="boot-core">◉</div>
      <div className="boot-copy">
        <span>SYNAPSE / PROTOTYPE</span>
        <strong>{BOOT_STEPS[step]}</strong>
        <small>DEMO FEED · DEEPSEEK V4 FLASH BRAIN TARGET</small>
      </div>
      <div className="boot-progress"><i style={{ width: `${34 + step * 33}%` }} /></div>
    </button>
  )
}
