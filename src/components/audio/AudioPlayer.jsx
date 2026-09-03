import { useCallback, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AudioPlayerContext } from './AudioPlayerContext.js'
import {
  archiveAudioTracks,
  archiveHasStoryAudio,
  audioSummaryTrack,
  formatAudioDate,
  formatAudioTime,
} from '../../viewModels/audio'

function absoluteUrl(url) {
  try {
    return new URL(url, window.location.href).href
  } catch {
    return url
  }
}

function normalizeArchive(items = []) {
  const seen = new Set()
  return items.filter((item) => {
    if (!item?.id || !item.audio_url || seen.has(item.id)) return false
    seen.add(item.id)
    return true
  })
}

export function AudioPlayerProvider({ children }) {
  const audioRef = useRef(null)
  const trackRef = useRef(null)
  const generationHandlerRef = useRef(null)
  const [track, setTrack] = useState(null)
  const [archive, setArchive] = useState([])
  const [archiveOpen, setArchiveOpen] = useState(false)
  const [isPlaying, setIsPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [autoplayBlocked, setAutoplayBlocked] = useState(false)
  const [error, setError] = useState('')
  const [generatingKey, setGeneratingKey] = useState('')
  const [generationError, setGenerationError] = useState('')

  const playTrack = useCallback((nextTrack) => {
    if (!nextTrack?.url) return false
    const audio = audioRef.current
    const previousTrack = trackRef.current
    const sourceMatches = audio && (audio.currentSrc || audio.src) === absoluteUrl(nextTrack.url)
    const sameTrack = previousTrack?.id === nextTrack.id && sourceMatches

    trackRef.current = nextTrack
    setTrack(nextTrack)
    setError('')
    setAutoplayBlocked(false)

    if (!audio) return true

    if (!sameTrack) {
      audio.pause()
      audio.src = nextTrack.url
      audio.load()
      setCurrentTime(0)
      setDuration(nextTrack.durationSeconds || 0)
    }

    const playback = audio.play()
    if (playback?.catch) {
      playback.catch(() => {
        setIsPlaying(false)
        setAutoplayBlocked(true)
      })
    }
    return true
  }, [])

  const togglePlay = useCallback(() => {
    const audio = audioRef.current
    if (!audio || !trackRef.current) return false
    setAutoplayBlocked(false)
    if (audio.paused) {
      const playback = audio.play()
      if (playback?.catch) {
        playback.catch(() => {
          setIsPlaying(false)
          setAutoplayBlocked(true)
        })
      }
    } else {
      audio.pause()
    }
    return true
  }, [])

  const setArchiveItems = useCallback((items) => {
    setArchive(normalizeArchive(items))
  }, [])

  const registerGenerationHandler = useCallback((handler) => {
    generationHandlerRef.current = handler
    return () => {
      if (generationHandlerRef.current === handler) generationHandlerRef.current = null
    }
  }, [])

  const selectArchive = useCallback((summary) => {
    const nextTrack = audioSummaryTrack(summary)
    if (!nextTrack) return false
    setArchiveOpen(false)
    return playTrack(nextTrack)
  }, [playTrack])

  const requestGenerate = useCallback(async (kind = 'daily', storyId = null) => {
    if (generatingKey) return null
    const handler = generationHandlerRef.current
    if (!handler) {
      setGenerationError('Audio generation is not available.')
      return null
    }

    const key = storyId == null ? kind : `story-${storyId}`
    setGeneratingKey(key)
    setGenerationError('')
    try {
      const summary = await handler({ kind, storyId })
      if (!summary?.audio_url) throw new Error('The new audio was not returned.')
      setArchive((current) => normalizeArchive([summary, ...current]))
      const nextTrack = audioSummaryTrack(summary)
      if (nextTrack) playTrack(nextTrack)
      return summary
    } catch (generationFailure) {
      setGenerationError(String(generationFailure?.message || generationFailure))
      return null
    } finally {
      setGeneratingKey('')
    }
  }, [generatingKey, playTrack])

  const seek = useCallback((value) => {
    const audio = audioRef.current
    if (!audio) return
    const nextTime = Math.max(0, Math.min(Number(value) || 0, audio.duration || duration || 0))
    audio.currentTime = nextTime
    setCurrentTime(nextTime)
  }, [duration])

  const close = useCallback(() => {
    const audio = audioRef.current
    audio?.pause()
    if (audio) {
      audio.removeAttribute('src')
      audio.load()
    }
    trackRef.current = null
    setTrack(null)
    setArchiveOpen(false)
    setIsPlaying(false)
    setCurrentTime(0)
    setDuration(0)
    setAutoplayBlocked(false)
    setError('')
  }, [])

  const value = {
    currentTrack: track,
    isPlaying,
    currentTime,
    duration,
    autoplayBlocked,
    error,
    archive,
    archiveOpen,
    generatingKey,
    generationError,
    playTrack,
    togglePlay,
    seek,
    close,
    setArchiveItems,
    registerGenerationHandler,
    selectArchive,
    setArchiveOpen,
    requestGenerate,
  }

  return (
    <AudioPlayerContext.Provider value={value}>
      {children}
      {typeof document === 'undefined' ? null : createPortal(
        <PersistentAudioPlayer
          audioRef={audioRef}
          track={track}
          archive={archive}
          archiveOpen={archiveOpen}
          isPlaying={isPlaying}
          currentTime={currentTime}
          duration={duration}
          autoplayBlocked={autoplayBlocked}
          error={error}
          generatingKey={generatingKey}
          generationError={generationError}
          onToggle={togglePlay}
          onSeek={seek}
          onClose={close}
          onToggleArchive={() => setArchiveOpen((open) => !open)}
          onSelectArchive={selectArchive}
          onGenerate={requestGenerate}
          onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime || 0)}
          onLoadedMetadata={(event) => setDuration(event.currentTarget.duration || track?.durationSeconds || 0)}
          onDurationChange={(event) => setDuration(event.currentTarget.duration || track?.durationSeconds || 0)}
          onPlay={() => { setIsPlaying(true); setAutoplayBlocked(false) }}
          onPause={() => setIsPlaying(false)}
          onEnded={() => { setIsPlaying(false); setCurrentTime(duration || track?.durationSeconds || 0) }}
          onError={() => { if (trackRef.current) { setIsPlaying(false); setError('Audio could not be loaded.') } }}
        />,
        document.body,
      )}
    </AudioPlayerContext.Provider>
  )
}

function PersistentAudioPlayer({
  audioRef,
  track,
  archive,
  archiveOpen,
  isPlaying,
  currentTime,
  duration,
  autoplayBlocked,
  error,
  generatingKey,
  generationError,
  onToggle,
  onSeek,
  onClose,
  onToggleArchive,
  onSelectArchive,
  onGenerate,
  onTimeUpdate,
  onLoadedMetadata,
  onDurationChange,
  onPlay,
  onPause,
  onEnded,
  onError,
}) {
  const total = duration || track?.durationSeconds || 0
  const progress = total > 0 ? Math.min(100, Math.max(0, (currentTime / total) * 100)) : 0
  const label = track?.kind === 'daily' ? 'Daily briefing' : 'Story audio'
  const playLabel = isPlaying ? 'Pause audio' : 'Play audio'
  const archiveTracks = archiveAudioTracks(archive)

  return (
    <div className={`persistent-player ${track ? '' : 'persistent-player--empty'} ${isPlaying ? 'is-playing' : ''}`} role={track ? 'region' : undefined} aria-label={track ? 'Persistent audio player' : undefined}>
      {track ? <>
        <div className="persistent-player__progress" style={{ width: `${progress}%` }} aria-hidden="true" />
        <div className="persistent-player__main">
          <button type="button" className="persistent-player__toggle" onClick={onToggle} aria-label={playLabel}>{isPlaying ? '❚❚' : '▶'}</button>
          <div className="persistent-player__copy">
            <span className="eyebrow">{label}</span>
            <strong title={track.title}>{track.title}</strong>
            {track.subtitle && <span className="persistent-player__subtitle">{track.subtitle}</span>}
          </div>
          <button type="button" className="persistent-player__archive-toggle" onClick={onToggleArchive} aria-label="Open audio archive" aria-haspopup="menu" aria-expanded={archiveOpen}>{archiveOpen ? '▴' : '▾'}</button>
          <span className="persistent-player__time">{formatAudioTime(currentTime)} / {formatAudioTime(total)}</span>
          <button type="button" className="persistent-player__close" onClick={onClose} aria-label="Close audio player">×</button>
        </div>
        <div className="persistent-player__controls">
          <input
            type="range"
            min="0"
            max={Math.max(total, 1)}
            step="0.1"
            value={Math.min(currentTime, Math.max(total, 1))}
            onChange={(event) => onSeek(event.target.value)}
            aria-label="Audio position"
          />
          {autoplayBlocked && <button type="button" className="persistent-player__prompt" onClick={onToggle}>Tap to play</button>}
          {error && <span className="persistent-player__error" role="status">{error}</span>}
        </div>
      </> : (
        <div className="persistent-player__empty-bar">
          <span className="eyebrow">Audio</span>
          <button type="button" className="persistent-player__archive-launcher" onClick={onToggleArchive} aria-label="Open audio archive" aria-haspopup="menu" aria-expanded={archiveOpen}>
            {archive.length ? 'Audio archive' : 'Generate audio'} <span aria-hidden="true">{archiveOpen ? '▴' : '▾'}</span>
          </button>
        </div>
      )}
      {archiveOpen && <AudioArchiveMenu
        archive={archive}
        archiveTracks={archiveTracks}
        currentTrack={track}
        generatingKey={generatingKey}
        generationError={generationError}
        onSelect={onSelectArchive}
        onGenerate={onGenerate}
        onClose={() => onToggleArchive()}
      />}
      <audio
        ref={audioRef}
        className="persistent-player__audio"
        src={track?.url || undefined}
        preload="metadata"
        onTimeUpdate={onTimeUpdate}
        onLoadedMetadata={onLoadedMetadata}
        onDurationChange={onDurationChange}
        onPlay={onPlay}
        onPause={onPause}
        onEnded={onEnded}
        onError={onError}
        aria-hidden="true"
      />
    </div>
  )
}

function AudioArchiveMenu({ archive, archiveTracks, currentTrack, generatingKey, generationError, onSelect, onGenerate, onClose }) {
  const storyId = currentTrack?.kind === 'story' ? currentTrack.storyId : null
  const storyAudioReady = archiveHasStoryAudio(archive, storyId)
  const busy = Boolean(generatingKey)

  return (
    <div className="persistent-player__archive-menu" role="menu" aria-label="Audio archive">
      <div className="audio-archive__header">
        <div><span className="eyebrow">Listen later</span><strong>Audio archive</strong></div>
        <button type="button" className="audio-archive__close" onClick={onClose} aria-label="Close audio archive">×</button>
      </div>
      <div className="audio-archive__generate">
        <button type="button" role="menuitem" className="audio-archive__generate-button" onClick={() => onGenerate('daily')} disabled={busy}>
          <span className="audio-archive__generate-icon" aria-hidden="true">＋</span>
          <span><strong>Generate new audio</strong><small>Daily briefing</small></span>
          <span aria-hidden="true">{generatingKey === 'daily' ? '…' : '↗'}</span>
        </button>
        {storyId != null && <button type="button" role="menuitem" className="audio-archive__generate-button" onClick={() => onGenerate('story', storyId)} disabled={busy}>
          <span className="audio-archive__generate-icon" aria-hidden="true">＋</span>
          <span><strong>{storyAudioReady ? 'Regenerate audio' : 'Generate new audio'}</strong><small>{storyAudioReady ? 'Replace this story’s audio' : 'This story again'}</small></span>
          <span aria-hidden="true">{generatingKey === `story-${storyId}` ? '…' : '↗'}</span>
        </button>}
      </div>
      {generationError && <p className="persistent-player__generation-error" role="alert">{generationError}</p>}
      <div className="audio-archive__list">
        {archiveTracks.length ? archive.map((summary) => {
          const item = archiveTracks.find((candidate) => candidate.id === (summary.kind === 'story' ? `story-${summary.story_id ?? summary.story_ids?.[0] ?? 'unknown'}-${summary.id}` : `daily-${summary.id}`))
          if (!item) return null
          const active = currentTrack?.id === item.id && currentTrack?.url === item.url
          return <button type="button" role="menuitem" key={summary.id} className={`audio-archive__item ${active ? 'is-current' : ''}`} onClick={() => onSelect(summary)}>
            <span className="audio-archive__item-kind">{item.kind === 'daily' ? 'Briefing' : 'Story'}</span>
            <span className="audio-archive__item-copy"><strong>{item.title}</strong><small>{formatAudioDate(summary.created_at)} · {formatAudioTime(item.durationSeconds)}</small></span>
            <span className="audio-archive__item-action" aria-hidden="true">{active ? '▶' : '↗'}</span>
          </button>
        }) : <p className="audio-archive__empty">No generated audio yet. Start with a new daily briefing above.</p>}
      </div>
    </div>
  )
}
