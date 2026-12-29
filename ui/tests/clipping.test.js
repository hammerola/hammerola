// viewer/src/scene/clipping.ts — which solids get a cap on the cut, when it is
// built, and how far it reaches.
//
// The stencil cap is right only for a closed surface wound one way: on an open
// mesh (a board's copper, mask and silkscreen, a decal) it paints the whole
// sheet onto the plane, and on a closed one with triangles wound against each
// other it paints those triangles. `closedSurface` decides, from the leaf
// alone: a B-rep leaf (it has edges) always, a mesh leaf when every welded edge
// is walked as often from one end as from the other.
//
// Reached through the shipped bundle, as peeling.test.js explains: everything
// from the default normals to the end of `class Clipping` is cut out of its text
// and run against three's own module, with a solid of this file's own standing
// for the library's `ObjectGroup`.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it, vi } from 'vitest'

import * as THREE from '../../static/_v/three.module.js'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')

/** A solid as `Clipping` takes one: its front face, its geometry, and what it
 *  has been given to be drawn before a cap. */
class Solid extends THREE.Group {
  constructor(faces, { at = [0, 0, 0], color = 0x808080 } = {}) {
    super()
    Object.assign(this, leaf(faces), { subtype: 'solid' })
    this.front = new THREE.Mesh(this.shapeGeometry, new THREE.MeshStandardMaterial({ color }))
    this.originalColor = new THREE.Color(color)
    this.add(this.front)
    this.position.set(...at)
    this.updateMatrixWorld(true)
  }

  addClipping(group) { this.add(group) }
}

/** From the default normals to the end of `class Clipping`. */
function library() {
  const start = SOURCE.indexOf('const DEFAULT_NORMALS = [')
  const at = SOURCE.indexOf('class Clipping extends THREE.Group {', start)
  if (start < 0 || at < 0) {
    throw new Error('the bundle no longer declares the clipping module')
  }
  return new Function('THREE', 'ObjectGroup', 'CLIP_INDICES', `
${SOURCE.slice(start, SOURCE.indexOf('\n}\n', at) + 3)}
return { closedSurface, Clipping };`)(THREE, Solid, [0, 1, 2])
}

const { closedSurface, Clipping } = library()

// A unit cube's six faces, each with corners of its own, as a mesh leaf
// writes them (`_mesh_leaf` in src/cadbuild/views.py).
const FACES = [
  [[0, 0, 0], [0, 1, 0], [1, 1, 0], [1, 0, 0]],
  [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]],
  [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]],
  [[0, 1, 0], [0, 1, 1], [1, 1, 1], [1, 1, 0]],
  [[0, 0, 0], [0, 0, 1], [0, 1, 1], [0, 1, 0]],
  [[1, 0, 0], [1, 1, 0], [1, 1, 1], [1, 0, 1]],
]

/** A solid group as nestedgroup.ts builds one: `edges` set for a B-rep leaf,
 *  null for a mesh leaf, and its geometry indexed. */
function leaf(faces, { edges = false } = {}) {
  const positions = []
  const index = []
  for (const face of faces) {
    const base = positions.length / 3
    for (const corner of face) positions.push(...corner)
    index.push(base, base + 1, base + 2, base, base + 2, base + 3)
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(positions), 3))
  geometry.setIndex(index)
  return { edges: edges ? {} : null, shapeGeometry: geometry }
}

describe('which solids are capped on the cut', () => {
  it('caps a mesh whose faces close up, each face with corners of its own', () => {
    expect(closedSurface(leaf(FACES))).toBe(true)
  })

  it('does not cap a mesh with a face missing', () => {
    expect(closedSurface(leaf(FACES.slice(1)))).toBe(false)
  })

  it('does not cap a sheet on top of one facing down, as a board layer pair is', () => {
    expect(closedSurface(leaf([FACES[0], FACES[1]]))).toBe(false)
  })

  it('does not cap a closed mesh with one face wound the wrong way', () => {
    const faces = FACES.map((face) => [...face])
    faces[0].reverse()
    expect(closedSurface(leaf(faces))).toBe(false)
  })

  it('caps a mesh turned inside out as a whole', () => {
    expect(closedSurface(leaf(FACES.map((face) => [...face].reverse())))).toBe(true)
  })

  it('welds a corner written as -0 with the same corner written as 0', () => {
    const faces = FACES.map((face) => face.map((corner) => [...corner]))
    faces[0][0] = [-0, -0, -0]
    expect(closedSurface(leaf(faces))).toBe(true)
  })

  it('caps a B-rep solid without testing its tessellation', () => {
    expect(closedSurface(leaf(FACES.slice(1), { edges: true }))).toBe(true)
  })
})

/** The clipping of a model of `solids`, its planes parked open at half of `size`,
 *  and `frame()`, which does what a frame with the section on does. */
function cutting(solids, { size = 100 } = {}) {
  const groups = Object.fromEntries(solids.map((solid, i) => [`/model/${i}`, solid]))
  const clipping = new Clipping([0, 0, 0], size, { rootGroup: new THREE.Group(), groups }, {}, 'light')
  const created = vi.fn()
  clipping.onCapsCreated = created
  const camera = new THREE.OrthographicCamera(-40, 40, 30, -30)
  const caps = (solid) => clipping._capUnits.find((unit) => unit.solid === solid).capMeshes
  return {
    clipping,
    created,
    caps,
    frame: () => clipping.cull(camera, 800, 600, true),
    /** The planes whose cut faces of `solid` are drawn. */
    shown: (solid) => caps(solid).filter((cap) => cap.visible).map((cap) => cap.index),
  }
}

describe('the caps of a cut', () => {
  it('stand on a closed solid the plane goes through, not on an open one', () => {
    const [sheets, cube] = [new Solid([FACES[0], FACES[1]]), new Solid(FACES)]
    const s = cutting([sheets, cube])
    s.clipping.setConstant(2, 0.5)
    s.frame()
    expect([s.shown(sheets), s.shown(cube)]).toEqual([[], [2]])
  })

  it('are built for a solid and a plane when the one first cuts the other, and reported', () => {
    const [cube, far] = [new Solid(FACES), new Solid(FACES, { at: [0, 0, 20] })]
    const s = cutting([cube, far])
    s.frame()
    expect([s.caps(cube), s.caps(far)]).toEqual([[], []])
    expect(s.created).not.toHaveBeenCalled()

    s.clipping.setConstant(2, 0.5)
    s.frame()
    const [cap] = s.caps(cube)
    expect(s.caps(far)).toEqual([])
    expect(s.created).toHaveBeenCalledTimes(1)

    // The plane goes past and comes back: off the screen, then the same cap.
    s.clipping.setConstant(2, 5)
    s.frame()
    expect(s.shown(cube)).toEqual([])
    s.clipping.setConstant(2, 0.5)
    s.frame()
    expect(s.caps(cube)).toEqual([cap])
    expect(s.shown(cube)).toEqual([2])
    expect(s.created).toHaveBeenCalledTimes(1)
  })

  it('are drawn by plane and by place in the model, whatever was cut first', () => {
    // A cap clears the stencil of its own solid, so the three meshes of a cut
    // have to be neighbours in the order three draws in: `renderOrder`, then
    // the material's id.
    const [first, second] = [new Solid(FACES), new Solid(FACES, { at: [0, 0, 20] })]
    const s = cutting([first, second])
    s.clipping.setConstant(2, 20.5)
    s.frame()
    s.clipping.setConstant(2, 0.5)
    s.clipping.setConstant(1, 0.5)
    s.frame()
    const cuts = [[first, 1], [second, 1], [first, 2], [second, 2]].map(([solid, index]) => {
      const cap = s.caps(solid).find((c) => c.index === index)
      const stencils = solid.getObjectByName(`clipping-${index}`).children
      const [front, back] = stencils
      expect([front.renderOrder, back.renderOrder]).toEqual([cap.renderOrder, cap.renderOrder])
      expect([back.material.id, cap.material.id]).toEqual([front.material.id + 1, front.material.id + 2])
      return cap.renderOrder
    })
    expect(cuts).toEqual([...new Set(cuts)].sort((a, b) => a - b))
    expect(cuts.at(-1), 'nothing ordered by whole numbers comes between them').toBeLessThan(1)
  })

  it('go with a solid that is hidden and come back with it', () => {
    const cube = new Solid(FACES)
    const s = cutting([cube])
    s.clipping.setConstant(2, 0.5)
    s.frame()
    cube.front.material.visible = false
    s.frame()
    expect(s.shown(cube)).toEqual([])
    expect(cube.getObjectByName('clipping-2').visible, 'its stencils with it').toBe(false)
    cube.front.material.visible = true
    s.frame()
    expect(s.shown(cube)).toEqual([2])
  })

  it('are limited in number among the solids that are cut, not among all of them', () => {
    // More solids than the budget holds, all larger on screen than the one cut.
    const wide = FACES.map((face) => face.map((corner) => corner.map((v) => 4 * v)))
    const others = Array.from({ length: 450 }, () => new Solid(wide, { at: [0, 0, 20] }))
    const cube = new Solid(FACES)
    const s = cutting([...others, cube])
    s.clipping.setConstant(2, 0.5)
    s.frame()
    expect(s.shown(cube)).toEqual([2])
  })

  it('take the part\'s colour again when it has changed', () => {
    const cube = new Solid(FACES, { color: 0x123456 })
    const s = cutting([cube])
    s.clipping.setConstant(2, 0.5)
    s.clipping.setObjectColorCaps(true)
    s.frame()
    const [cap] = s.caps(cube)
    cube.originalColor.setHex(0x404040)
    s.clipping.refreshCapColors()
    expect(cap.material.color.getHex()).toBe(0x404040)
  })

  it('take the colour of their solid while asked to, of their plane otherwise', () => {
    const cube = new Solid(FACES, { color: 0x123456 })
    const s = cutting([cube])
    s.clipping.setObjectColorCaps(true)
    s.clipping.setConstant(2, 0.5)
    s.frame()
    const [cap] = s.caps(cube)
    expect(cap.material.color.getHex()).toBe(0x123456)
    s.clipping.setObjectColorCaps(false)
    expect(cap.material.color.getHex()).toBe(0x0000ff)
  })

  it('grow by doubling until they cover a solid carried past them', () => {
    // A side cut at x = 0.5 through a cube a joint lifted to z = 40..41. The
    // quad, 10 across about (0.5, 0, 0) where the origin projects, is sized
    // for the scene as rendered and reaches nowhere near the section.
    const cube = new Solid(FACES, { at: [0, 0, 40] })
    const s = cutting([cube], { size: 10 })
    s.clipping.setConstant(0, 0.5)
    s.frame()
    const [cap] = s.caps(cube)
    const { size } = cap
    // Half the quad reaches every corner of the section, (0.5, 0..1, 40..41).
    for (const [y, z] of [[0, 40], [0, 41], [1, 40], [1, 41]]) {
      expect(0.5 * size).toBeGreaterThanOrEqual(Math.hypot(y, z))
    }
    // A power of two of the size it had, so the hatch keeps its pitch levels.
    expect(Number.isInteger(Math.log2(size / 10))).toBe(true)
    // Back at the origin, the quad stays as large.
    cube.position.z = 0
    cube.updateMatrixWorld(true)
    s.frame()
    expect(cap.size).toBe(size)
  })
})
