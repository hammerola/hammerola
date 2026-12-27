// viewer/src/rendering/tree-model.ts — what a write of the leaves' states costs.
//
// The page hides one leaf by writing the states of all of them (`applyHidden`,
// ui/src/viewport/parts.js), and each change makes the tree look at the siblings
// of every node above it, so a leaf already in the asked state has to cost
// nothing. Reached through the shipped bundle, as peeling.test.js explains.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { expect, it, vi } from 'vitest'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')

function library() {
  const start = SOURCE.indexOf('const States = {')
  const at = SOURCE.indexOf('class TreeModel {', start)
  if (start < 0 || at < 0) throw new Error('the bundle no longer declares TreeModel')
  return new Function(`${SOURCE.slice(start, SOURCE.indexOf('\n}\n', at) + 3)}
return { TreeModel };`)()
}

const { TreeModel } = library()

it('reports the leaf that changed and its group, not the ones written as they were', () => {
  const onStateChange = vi.fn()
  const tree = new TreeModel({ model: { a: [1, 1], b: [1, 1], c: [1, 1] } }, { onStateChange })
  tree.setStates({ '/model/a': [1, 1], '/model/b': [0, 0], '/model/c': [1, 1] })
  expect([...new Set(onStateChange.mock.calls.map(([node]) => node.name))]).toEqual(['b', 'model'])
  expect(tree.getStates()).toEqual({ '/model/a': [1, 1], '/model/b': [0, 0], '/model/c': [1, 1] })

  // One icon of the two: the edges back, the faces still hidden.
  tree.setState('/model/b', [0, 1])
  expect(tree.getState('/model/b')).toEqual([0, 1])
})
