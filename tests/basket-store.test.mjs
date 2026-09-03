import test from 'node:test'
import assert from 'node:assert/strict'
import { useStore } from '../src/store.js'

function resetBasket() {
  useStore.setState({ basket: [] })
}

test('toggleBasket adds an absent story id and removes a present one', () => {
  resetBasket()
  useStore.getState().toggleBasket(7)
  assert.deepEqual(useStore.getState().basket, [7])
  useStore.getState().toggleBasket(7)
  assert.deepEqual(useStore.getState().basket, [])
})

test('toggleBasket preserves order and does not duplicate ids', () => {
  resetBasket()
  useStore.getState().toggleBasket(3)
  useStore.getState().toggleBasket(1)
  useStore.getState().toggleBasket(3)
  assert.deepEqual(useStore.getState().basket, [1])
})

test('clearBasket empties the basket', () => {
  resetBasket()
  useStore.getState().toggleBasket(3)
  useStore.getState().toggleBasket(1)
  useStore.getState().clearBasket()
  assert.deepEqual(useStore.getState().basket, [])
})
