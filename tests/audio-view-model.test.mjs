import test from 'node:test'
import assert from 'node:assert/strict'
import {
  archiveAudioTracks,
  archiveHasStoryAudio,
  audioSummaryTrack,
  dailyAudioTrack,
  formatAudioTime,
  storyAudioTrack,
  storyAudioState,
} from '../src/viewModels/audio.js'

test('formatAudioTime produces stable player timestamps', () => {
  assert.equal(formatAudioTime(0), '0:00')
  assert.equal(formatAudioTime(65.9), '1:05')
  assert.equal(formatAudioTime(undefined), '0:00')
})

test('dailyAudioTrack creates a stable briefing track', () => {
  assert.deepEqual(dailyAudioTrack({
    id: 42,
    title: 'Morning signal',
    audio_url: '/media/voice/daily.wav',
    duration_seconds: 91,
    model: 'local-tts',
  }), {
    id: 'daily-42',
    kind: 'daily',
    title: 'Morning signal',
    url: '/media/voice/daily.wav',
    durationSeconds: 91,
    model: 'local-tts',
  })
  assert.equal(dailyAudioTrack({ id: 42 }), null)
})

test('storyAudioTrack keeps generated-summary identity across archive versions', () => {
  assert.deepEqual(storyAudioTrack(
    { id: 7, title: 'A story worth hearing' },
    { id: 9, title: 'Story brief', audio_url: '/media/voice/story.wav', duration_seconds: 48 },
  ), {
    id: 'story-7-9',
    kind: 'story',
    title: 'Story brief',
    subtitle: 'A story worth hearing',
    url: '/media/voice/story.wav',
    durationSeconds: 48,
    model: '',
    storyId: 7,
  })
})

test('storyAudioState exposes play and regenerate after audio exists', () => {
  assert.deepEqual(storyAudioState({ id: 9, audio_url: '/story.wav' }), {
    ready: true,
    primaryLabel: 'Play summary',
    secondaryLabel: 'Regenerate audio',
  })
  assert.deepEqual(storyAudioState({ id: 9 }), {
    ready: false,
    primaryLabel: 'Generate audio',
    secondaryLabel: null,
  })
})

test('archiveHasStoryAudio identifies a playable summary for the current story', () => {
  const archive = [
    { id: 1, kind: 'story', story_id: 7, audio_url: '/story.wav' },
    { id: 2, kind: 'story', story_id: 8 },
  ]
  assert.equal(archiveHasStoryAudio(archive, 7), true)
  assert.equal(archiveHasStoryAudio(archive, 8), false)
  assert.equal(archiveHasStoryAudio(archive, 9), false)
})

test('audioSummaryTrack normalizes archive rows and skips rows without audio', () => {
  assert.equal(audioSummaryTrack({ id: 1, kind: 'daily' }), null)
  assert.deepEqual(archiveAudioTracks([
    { id: 3, kind: 'daily', title: 'Briefing', audio_url: '/daily.wav' },
    { id: 4, kind: 'story', title: 'Story', story_id: 8, audio_url: '/story.wav' },
    { id: 5, kind: 'story', title: 'Missing audio', story_id: 9 },
  ]), [
    {
      id: 'daily-3',
      kind: 'daily',
      title: 'Briefing',
      url: '/daily.wav',
      durationSeconds: 0,
      model: '',
    },
    {
      id: 'story-8-4',
      kind: 'story',
      title: 'Story',
      subtitle: '',
      url: '/story.wav',
      durationSeconds: 0,
      model: '',
      storyId: 8,
    },
  ])
})

test('audioSummaryTrack classifies a custom summary as a playable custom track', () => {
  assert.deepEqual(audioSummaryTrack({
    id: 11,
    kind: 'custom',
    title: 'My picks',
    audio_url: '/media/voice/custom.wav',
    duration_seconds: 120,
    model: 'local-tts',
    story_ids: [7, 8],
  }), {
    id: 'custom-11',
    kind: 'custom',
    title: 'My picks',
    url: '/media/voice/custom.wav',
    durationSeconds: 120,
    model: 'local-tts',
  })
})

test('audioSummaryTrack labels a custom summary without a title as Custom briefing', () => {
  const track = audioSummaryTrack({
    id: 12,
    kind: 'custom',
    audio_url: '/media/voice/custom2.wav',
  })
  assert.equal(track.kind, 'custom')
  assert.equal(track.title, 'Custom briefing')
  assert.equal(track.id, 'custom-12')
})

test('audioSummaryTrack labels a deep-dive custom summary without a title as Deep dive', () => {
  const track = audioSummaryTrack({
    id: 13,
    kind: 'custom',
    deep_dive: true,
    audio_url: '/media/voice/deep.wav',
  })
  assert.equal(track.kind, 'custom')
  assert.equal(track.title, 'Deep dive')
  assert.equal(track.id, 'custom-13')
})
