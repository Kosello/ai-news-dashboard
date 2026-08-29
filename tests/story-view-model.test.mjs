import test from 'node:test'
import assert from 'node:assert/strict'
import {
  feedbackOptions,
  readingTime,
  signalLabel,
  sourceGroups,
  todayLabel,
  whyThis,
} from '../src/viewModels/story.js'

test('signalLabel turns score and decay into a human-readable state', () => {
  assert.deepEqual(signalLabel({ signal: 91, importance: 0.92, decay: 'slow' }), {
    label: 'High signal',
    tone: 'strong',
    detail: 'Worth your attention now',
  })
  assert.deepEqual(signalLabel({ signal: 48, importance: 0.62, decay: 'very_fast' }), {
    label: 'Aging',
    tone: 'muted',
    detail: 'Freshness is fading',
  })
})

test('sourceGroups creates readable evidence buckets', () => {
  const groups = sourceGroups({
    sources: [
      { name: 'Official release', kind: 'Official' },
      { name: 'Independent analysis', kind: 'Analysis' },
      { name: 'Discussion', kind: 'Reddit' },
    ],
  })
  assert.deepEqual(groups.map((group) => group.key), ['primary', 'corroborating', 'context'])
  assert.equal(groups[0].items[0].name, 'Official release')
})

test('whyThis explains global and personal ranking signals', () => {
  assert.deepEqual(whyThis({
    signal: 88,
    importance: 0.91,
    timeAgo: '2h ago',
    matched: [{ keyword: 'local ai', weight: 1.4 }],
    sources: [{ name: 'A' }, { name: 'B' }],
  }), [
    'High importance this morning',
    'Matches your interest in local ai',
    'Covered by 2 sources',
    'Fresh in the last day',
  ])
})

test('readingTime returns a useful compact estimate', () => {
  assert.equal(readingTime('One two three four five six seven eight nine ten'), '1 min read')
  assert.equal(readingTime(''), '2 min read')
})

test('todayLabel uses a human briefing date instead of a hard-coded day', () => {
  assert.equal(todayLabel(new Date('2026-08-25T12:00:00Z')), 'Tuesday · 25 August')
})

test('feedbackOptions exposes reversible, reasoned actions', () => {
  assert.deepEqual(feedbackOptions().map((option) => option.key), [
    'more', 'less', 'irrelevant', 'speculative', 'source', 'important',
  ])
})
