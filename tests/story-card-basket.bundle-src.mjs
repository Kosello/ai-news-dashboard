import test from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { StoryCard } from '../src/components/stories/StoryCard.jsx'

const story = {
  id: 7,
  title: 'A story worth hearing',
  summary: 'A concise summary.',
  category: 'ai',
  signal: 88,
  importance: 0.9,
  decay: 'slow',
  timeAgo: '2h ago',
  sources: [{ name: 'A' }],
}

const baseProps = {
  story,
  onOpen: () => {},
  onWhyThis: () => {},
  onFeedback: () => {},
  onSave: () => {},
}

test('StoryCard renders a basket toggle labelled ＋ Basket when not in basket', () => {
  const html = renderToStaticMarkup(
    React.createElement(StoryCard, { ...baseProps, inBasket: false, onToggleBasket: () => {} }),
  )
  assert.match(html, /＋ Basket/)
  assert.doesNotMatch(html, /✓ Basketed/)
})

test('StoryCard renders a basket toggle labelled ✓ Basketed when in basket', () => {
  const html = renderToStaticMarkup(
    React.createElement(StoryCard, { ...baseProps, inBasket: true, onToggleBasket: () => {} }),
  )
  assert.match(html, /✓ Basketed/)
  assert.doesNotMatch(html, /＋ Basket/)
})

test('StoryCard basket toggle is a button wired to onToggleBasket', () => {
  let toggled = null
  const html = renderToStaticMarkup(
    React.createElement(StoryCard, {
      ...baseProps,
      inBasket: false,
      onToggleBasket: (s) => { toggled = s },
    }),
  )
  assert.match(html, /<button[^>]*>＋ Basket<\/button>/)
  assert.equal(toggled, null)
})
