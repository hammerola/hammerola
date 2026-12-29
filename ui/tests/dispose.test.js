// viewer/src/utils/utils.ts `deepDispose` — what a scene that is thrown away
// takes off the GPU with it.
//
// Reached through the shipped bundle, as peeling.test.js explains: the
// declarations are cut out of its text and run against three's own module.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { expect, it } from 'vitest'

import * as THREE from '../../static/_v/three.module.js'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')
const start = SOURCE.indexOf('\nfunction disposeGeometry(')
const end = SOURCE.indexOf('\n}', SOURCE.indexOf('\nfunction deepDispose(', start))
const deepDispose = new Function('THREE', 'gpuTracker', `${SOURCE.slice(start, end + 2)}\nreturn deepDispose`)(
  THREE, { untrack() {} })

it('frees the geometry and the material of every mesh and line, and leaves an object with a dispose of its own to it', () => {
  const freed = []
  const watched = (thing, name) => {
    thing.addEventListener('dispose', () => freed.push(name))
    return thing
  }
  const drawn = (Kind, name) => new Kind(watched(new THREE.BufferGeometry(), `${name}'s geometry`),
    watched(new THREE.Material(), `${name}'s material`))
  const own = drawn(THREE.Mesh, 'own')
  own.dispose = () => freed.push('own')
  const part = new THREE.Group().add(drawn(THREE.Mesh, 'face'), drawn(THREE.LineSegments, 'edge'))
  deepDispose(new THREE.Scene().add(part, own))
  expect(freed.sort()).toEqual([
    "edge's geometry", "edge's material", "face's geometry", "face's material", 'own'])
})
