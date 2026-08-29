import test from 'node:test'
import assert from 'node:assert/strict'
import {
  archiveAudioTracks,
  audioSummaryTrack,
  dailyAudioTrack,
  formatAudioTime,
  storyAudioTrack,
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
