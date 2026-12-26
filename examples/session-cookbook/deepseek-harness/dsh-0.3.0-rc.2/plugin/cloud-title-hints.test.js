import assert from 'node:assert/strict'
import test from 'node:test'
import { installCloudTitleHints } from './cloud-title-hints.js'

test('cold lists use cloud Title via sessionProjections.getProjectionsFromCache and restore on unload', () => {
  let dispose
  let block
  const seenOptions = []
  const original = (_header, _keys, options) => {
    seenOptions.push(options)
    return block
  }
  const projections = { getProjectionsFromCache: original }
  const ctx = {
    inject(_names, callback) {
      callback({
        sessionProjections: projections,
        effect(setup) { dispose = setup() },
      })
    },
  }
  const titles = new Map([['test', '云端标题']])
  installCloudTitleHints(ctx, titles)

  assert.deepEqual(
    projections.getProjectionsFromCache({ id: 'test' }, undefined, { acceptLowerFormatVersion: true }),
    { asOfSeq: 0, values: { title: '云端标题' }, meta: {} },
  )
  assert.deepEqual(seenOptions[0], { acceptLowerFormatVersion: true })

  // ReadonlySet key selection (as returned by summaryKeys())
  assert.deepEqual(
    projections.getProjectionsFromCache({ id: 'test' }, new Set(['title', 'sessionListMetadata'])),
    { asOfSeq: 0, values: { title: '云端标题' }, meta: {} },
  )
  assert.equal(projections.getProjectionsFromCache({ id: 'test' }, new Set(['other'])), undefined)

  block = { asOfSeq: 8, values: undefined, meta: { m: 1 } }
  assert.deepEqual(
    projections.getProjectionsFromCache({ id: 'test' }),
    { asOfSeq: 8, values: { title: '云端标题' }, meta: { m: 1 } },
  )
  block = { asOfSeq: 8, values: { title: '原生标题', other: 1 }, meta: {} }
  assert.equal(projections.getProjectionsFromCache({ id: 'test' }), block)
  block = { asOfSeq: 8, values: { title: null, other: 1 }, meta: {} }
  assert.deepEqual(
    projections.getProjectionsFromCache({ id: 'test' }),
    { asOfSeq: 8, values: { title: '云端标题', other: 1 }, meta: {} },
  )
  assert.equal(projections.getProjectionsFromCache({ id: 'test' }, ['other']), block)
  assert.equal(projections.getProjectionsFromCache({ id: 'missing' }), block)

  dispose()
  assert.equal(projections.getProjectionsFromCache, original)
})
