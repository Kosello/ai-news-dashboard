export function formatAudioTime(seconds) {
  const value = Number(seconds)
  if (!Number.isFinite(value) || value < 0) return '0:00'
  const minutes = Math.floor(value / 60)
  const remaining = Math.floor(value % 60)
  return `${minutes}:${String(remaining).padStart(2, '0')}`
}

export function formatAudioDate(value) {
  if (!value) return 'Date unknown'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Date unknown'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}

export function audioSummaryTrack(summary) {
  if (!summary?.audio_url) return null
  const kind = summary.kind === 'story' ? 'story' : summary.kind === 'custom' ? 'custom' : 'daily'
  const storyId = summary.story_id ?? summary.story_ids?.[0] ?? null
  const id = kind === 'story'
    ? `story-${storyId ?? 'unknown'}-${summary.id ?? 'latest'}`
    : `${kind}-${summary.id ?? 'latest'}`

  return {
    id,
    kind,
    title: summary.title || (kind === 'daily' ? 'Today’s briefing' : kind === 'custom' ? (summary.deep_dive ? 'Deep dive' : 'Custom briefing') : 'Story summary'),
    ...(kind === 'story' ? { subtitle: summary.story_title || '', storyId } : {}),
    url: summary.audio_url,
    durationSeconds: Number(summary.duration_seconds) || 0,
    model: summary.model || '',
  }
}

export function archiveAudioTracks(archive = []) {
  return archive.map(audioSummaryTrack).filter(Boolean)
}

export function dailyAudioTrack(summary) {
  const track = audioSummaryTrack(summary)
  return track?.kind === 'daily' ? track : null
}

export function storyAudioTrack(story, summary) {
  if (!story || !summary?.audio_url) return null
  return audioSummaryTrack({
    ...summary,
    kind: 'story',
    story_id: story.id,
    story_title: story.title,
    title: summary.title || story.title || 'Story summary',
  })
}

export function storyAudioState(summary) {
  const ready = Boolean(summary?.audio_url)
  return {
    ready,
    primaryLabel: ready ? 'Play summary' : 'Generate audio',
    secondaryLabel: ready ? 'Regenerate audio' : null,
  }
}

export function archiveHasStoryAudio(archive = [], storyId) {
  if (storyId == null) return false
  return archive.some((summary) => (
    summary?.kind === 'story'
    && String(summary.story_id ?? summary.story_ids?.[0]) === String(storyId)
    && Boolean(summary.audio_url)
  ))
}
