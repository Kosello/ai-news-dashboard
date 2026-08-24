import { useEffect, useRef, useState } from 'react'
import { useStore } from '../store'

function formatDuration(seconds) {
  if (!seconds) return '—'
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds % 60)
  return m > 0 ? `${m}:${String(s).padStart(2, '0')}` : `${s}s`
}

export function VoiceBriefing() {
  const { voice, loadVoice, generateVoice, voiceGenerating, voiceError } = useStore()
  const [playing, setPlaying] = useState(false)
  const audioRef = useRef(null)

  useEffect(() => {
    loadVoice()
  }, [loadVoice])

  const daily = voice?.daily

  const togglePlay = () => {
    if (!daily?.audio_url) return
    const audio = audioRef.current
    if (!audio) return
    if (playing) {
      audio.pause()
      setPlaying(false)
    } else {
      audio.play()
      setPlaying(true)
    }
  }

  const handleGenerate = async () => {
    const ok = await generateVoice('daily')
    if (ok && audioRef.current) {
      // New audio — reset the player state
      setPlaying(false)
    }
  }

  return (
    <section className="panel voice-panel">
      <header className="panel-header">
        <span className="panel-title">VOICE BRIEFING</span>
        <small>Spoken digest · local TTS</small>
      </header>

      {daily ? (
        <div className="voice-card">
          <button
            type="button"
            className={`voice-play ${playing ? 'playing' : ''}`}
            onClick={togglePlay}
            aria-label={playing ? 'Pause briefing' : 'Play briefing'}
          >
            {playing ? '❚❚' : '▶'}
          </button>
          <div className="voice-copy">
            <strong>{daily.title}</strong>
            <small>
              {formatDuration(daily.duration_seconds)} · {daily.model}
            </small>
          </div>
          <audio
            ref={audioRef}
            src={daily.audio_url}
            onEnded={() => setPlaying(false)}
            onPause={() => setPlaying(false)}
            onPlay={() => setPlaying(true)}
            preload="none"
          />
        </div>
      ) : (
        <div className="voice-empty">
          <span>No briefing yet — generate today's spoken digest.</span>
        </div>
      )}

      <button
        type="button"
        className="voice-generate"
        onClick={handleGenerate}
        disabled={voiceGenerating}
      >
        {voiceGenerating ? '◌ GENERATING…' : '↻ GENERATE'}
      </button>
      {voiceError && <div className="voice-error">{voiceError}</div>}
    </section>
  )
}
