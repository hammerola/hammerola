// @vitest-environment node
//
// A view's GLB read back by the page (ui/src/viewport/glbview.js), against the
// JSON the same build wrote. The fixture GLB is the real encoder's
// (src/cadbuild/viewglb.py) over the committed fixture JSON; tests/test_view_fixture.py
// holds the two files together. The decoder is the one the page imports by URL.
//
// Node and not jsdom: nothing here touches a document, and the decoder's
// WebAssembly and the typed arrays are then all of one realm.

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { describe, expect, it } from 'vitest'

import { MeshoptDecoder } from '../../static/_v/meshopt_decoder.module.js'
import { viewFromGlb } from '../src/viewport/glbview.js'
import assembled from './fixtures/assembled.json'

const GLB = readFileSync(fileURLToPath(new URL('./fixtures/assembled.glb', import.meta.url)))
const GEOMETRY = ['vertices', 'normals', 'triangles', 'edges']

function leaves(node, out = []) {
  if (node.shape && typeof node.shape === 'object') out.push(node)
  for (const child of node.parts || []) leaves(child, out)
  return out
}

/** The document with every leaf's four buffers left out. */
function skeleton(node) {
  const copy = { ...node }
  if (node.shape) {
    copy.shape = Object.fromEntries(Object.entries(node.shape).filter(([key]) => !GEOMETRY.includes(key)))
  }
  if (node.parts) copy.parts = node.parts.map(skeleton)
  return copy
}

/** Each triangle started at its smallest corner: meshopt may start one at
 *  another, keeping the order of the triangles and the winding of each. */
function turned(triangles) {
  const out = []
  for (let at = 0; at < triangles.length; at += 3) {
    const corners = Array.from(triangles.slice(at, at + 3))
    const first = corners.indexOf(Math.min(...corners))
    out.push([...corners.slice(first), ...corners.slice(0, first)])
  }
  return out
}

const largest = (got, want) => Math.max(0, ...Array.from(got, (value, i) => Math.abs(value - want[i])))

describe('a view read out of its GLB', () => {
  it('is the document its JSON parses into, with the four buffers typed', async () => {
    const doc = await viewFromGlb(GLB, MeshoptDecoder)
    expect(skeleton(doc)).toEqual(skeleton(assembled))

    // One 16-bit grid over the whole view as drawn: a step is the scale the
    // quantization put on the nodes / 32767. Three of the four leaves are
    // placed by a `loc` of their own, and come back in their own frame.
    const gltf = JSON.parse(new TextDecoder().decode(GLB.subarray(20, 20 + GLB.readUInt32LE(12))))
    const step = Math.max(...gltf.nodes.map((node) => (node.scale ? node.scale[0] : 0))) / 32767
    expect(step).toBeGreaterThan(0)

    const pairs = leaves(doc).map((leaf, i) => [leaf.shape, leaves(assembled)[i].shape])
    expect(pairs).toHaveLength(4)
    for (const [got, want] of pairs) {
      expect(got.vertices).toBeInstanceOf(Float32Array)
      expect(got.normals).toBeInstanceOf(Float32Array)
      expect(got.edges).toBeInstanceOf(Float32Array)
      expect(got.triangles).toBeInstanceOf(Uint32Array)
      expect(got.vertices).toHaveLength(want.vertices.length)
      expect(largest(got.vertices, want.vertices)).toBeLessThanOrEqual(step)
      expect(got.edges).toHaveLength(want.edges.length * 3)
      expect(largest(got.edges, want.edges.flat())).toBeLessThanOrEqual(step)
      expect(largest(got.normals, want.normals)).toBeLessThan(2e-4)
      expect(turned(got.triangles)).toEqual(turned(want.triangles))
    }
  })

  it('refuses bytes that are not a GLB, and a GLB that carries no view', async () => {
    await expect(viewFromGlb(new TextEncoder().encode('{"parts": []}'), MeshoptDecoder))
      .rejects.toThrow('not a glTF 2.0 binary')
    const json = new TextEncoder().encode('{"asset":{"version":"2.0"}}')
    const bare = new Uint8Array(20 + json.length)
    const head = new DataView(bare.buffer)
    head.setUint32(0, 0x46546c67, true)
    head.setUint32(4, 2, true)
    head.setUint32(8, bare.length, true)
    head.setUint32(12, json.length, true)
    head.setUint32(16, 0x4e4f534a, true)
    bare.set(json, 20)
    await expect(viewFromGlb(bare, MeshoptDecoder)).rejects.toThrow('carries no view document')
  })
})
