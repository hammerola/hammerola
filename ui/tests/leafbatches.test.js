// viewer/src/rendering/leaf-batches.ts — which leaves are drawn as one object,
// where the merged object stands, and what is left of it outside a frame.
//
// Reached through the shipped bundle, as peeling.test.js explains: the
// component-id attribute, `isObjectGroup` and the module itself are cut out of
// its text and run against three's own module. No GPU here: a frame is the
// list of objects the passes find under the model's root.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as THREE from '../../static/_v/three.module.js'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')

const disposeGeometry = vi.fn()

function library() {
  const cut = (from, last = from) => {
    const start = SOURCE.indexOf(from)
    const at = SOURCE.indexOf(last, start)
    if (start < 0 || at < 0) throw new Error(`the bundle no longer declares ${last}`)
    return SOURCE.slice(start, SOURCE.indexOf('\n}\n', at) + 3)
  }
  return new Function('THREE', 'disposeGeometry', 'gpuTracker', `
${cut('function isObjectGroup(')}
${cut('const COMPONENT_ID_ATTRIBUTE = ', 'function applyComponentIds(')}
${SOURCE.match(/^const GRAIN_ATTRIBUTE = .*$/m)[0]}
${cut('var Role;', 'class LeafBatches {')}
return { LeafBatches, applyComponentIds };`)(THREE, disposeGeometry, { trackGeometry: (geometry) => geometry })
}

const { LeafBatches, applyComponentIds } = library()

beforeEach(() => disposeGeometry.mockClear())

/** The fat-line geometry of three's addons, as far as merging reads it. */
class FatGeometry extends THREE.InstancedBufferGeometry {
  setPositions(array) {
    const data = new THREE.InstancedInterleavedBuffer(new Float32Array(array), 6, 1)
    this.setAttribute('instanceStart', new THREE.InterleavedBufferAttribute(data, 3, 0))
    this.setAttribute('instanceEnd', new THREE.InterleavedBufferAttribute(data, 3, 3))
    return this
  }
}

class FatLines extends THREE.Mesh {
  isLineSegments2 = true
}

let ids = 0

/** A leaf as nestedgroup.ts builds one: a triangle for its faces, a segment for its edges. */
function leaf(color, at = [0, 0, 0]) {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 0, 1, 0], 3))
  geometry.setAttribute('normal', new THREE.Float32BufferAttribute([0, 0, 1, 0, 0, 1, 0, 0, 1], 3))
  geometry.setIndex([0, 1, 2])
  const group = new THREE.Group()
  group.isObjectGroup = true
  group.componentId = ++ids
  applyComponentIds(geometry, new Uint32Array(3).fill(ids))
  group.front = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color, transparent: true }))
  group.back = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color, transparent: true, side: THREE.BackSide }))
  const line = new THREE.MeshBasicMaterial({ color: 0x404040 })
  line.type = 'LineMaterial'
  line.linewidth = 1
  group.edges = new FatLines(new FatGeometry().setPositions([0, 0, 0, 1, 0, 0]), line)
  group.edges.renderOrder = 999
  group.edges.layers.enable(2)
  applyComponentIds(group.edges.geometry, new Uint32Array(1).fill(ids), true)
  group.vertices = null
  group.add(group.back, group.front, group.edges)
  group.position.set(...at)
  return group
}

function compound(...children) {
  const group = new THREE.Group()
  group.isCompoundGroup = true
  if (children.length > 0) group.add(...children)
  return group
}

/** A scene with a model under `root`, and `frame()`, the objects one frame draws. */
function stage(...children) {
  const scene = new THREE.Scene()
  const root = compound(...children)
  scene.add(root)
  const batches = new LeafBatches()
  const frame = () => {
    let drawn
    batches.draw(scene, root, (translucent) => {
      drawn = { objects: [...root.children], translucent }
    })
    return drawn
  }
  /** The front faces a frame draws, each as the ids of the leaves in it. */
  const fronts = () => frame().objects
    .filter((o) => o.material?.type === 'MeshStandardMaterial')
    .map((o) => [...new Set(o.geometry.getAttribute('componentId').array)])
  return { scene, root, batches, frame, fronts }
}

/** The corners a drawn object puts on screen, in world coordinates. */
function corners(object, name = 'position') {
  const attribute = object.geometry.getAttribute(name)
  return Array.from({ length: attribute.count }, (_, i) =>
    new THREE.Vector3().fromBufferAttribute(attribute, i).applyMatrix4(object.matrixWorld).toArray())
}

const triangleAt = ([x, y, z]) => [[x, y, z], [x + 1, y, z], [x, y + 1, z]]
const frontOf = ({ objects }) => objects.find((o) => o.material.type === 'MeshStandardMaterial')
const linesOf = ({ objects }) => objects.filter((o) => o.isLineSegments2)
const round = (list) => list.map((v) => Math.round(v * 1e6) / 1e6 + 0)

describe('leaves that look alike', () => {
  it('are drawn as one object, each where it stands and under its own id', () => {
    const a = leaf('red', [5, 0, 0])
    const b = leaf('red', [0, 7, 0])
    const c = leaf('blue')
    const s = stage(compound(a), b, c)
    const tree = s.root.children
    const { objects } = s.frame()

    // One front, one back for the red pair, the blue leaf's own two, and one
    // object for the edges, which are of one colour on all three.
    expect(objects).toHaveLength(5)
    expect(objects).toEqual(expect.arrayContaining([c.front, c.back]))
    const front = frontOf({ objects })
    expect(corners(front)).toEqual([...triangleAt([5, 0, 0]), ...triangleAt([0, 7, 0])])
    expect([...front.geometry.index.array]).toEqual([0, 1, 2, 3, 4, 5])
    expect([...front.geometry.getAttribute('componentId').array])
      .toEqual([a, a, a, b, b, b].map((l) => l.componentId))
    const back = objects.find((o) => o !== c.back && o.material.side === THREE.BackSide)
    expect(back.geometry, 'the backs are the same triangles').toBe(front.geometry)
    const edges = objects.find((o) => o.isLineSegments2)
    expect(corners(edges, 'instanceEnd')).toEqual([[6, 0, 0], [1, 7, 0], [1, 0, 0]])

    expect(s.root.children, 'the tree is itself again after the frame').toBe(tree)
    expect(a.children).toEqual([a.back, a.front, a.edges])
  })

  // How each per-leaf operation of the page writes on the leaf's own objects.
  const CHANGES = {
    hidden: [(l) => { l.front.material.visible = false }, (l) => { l.front.material.visible = true }, []],
    'made translucent': [(l) => { l.front.material.opacity = 0.3 }, (l) => { l.front.material.opacity = 1 }],
    recoloured: [(l) => { l.front.material.color.set('green') }, (l) => { l.front.material.color.set('red') }],
    'given a depth offset of its own': [
      (l) => { l.front.material.polygonOffsetUnits = 9 }, (l) => { l.front.material.polygonOffsetUnits = 0 }],
    reordered: [(l) => { l.front.renderOrder = 3 }, (l) => { l.front.renderOrder = 0 }],
    clipped: [(l) => { l.front.material.clippingPlanes = [new THREE.Plane()] },
      (l) => { l.front.material.clippingPlanes = null }],
    'on a layer of its own': [(l) => { l.front.layers.enable(3) }, (l) => { l.front.layers.disable(3) }],
    'drawn from both sides': [
      (l) => { l.front.material.side = THREE.DoubleSide }, (l) => { l.front.material.side = THREE.FrontSide }],
    'seen through the others': [
      (l) => { l.front.material.depthTest = false }, (l) => { l.front.material.depthTest = true }],
    'drawn by another program': [
      (l) => { l.front.material.customProgramCacheKey = () => 'own'; l.front.material.needsUpdate = true },
      (l) => { delete l.front.material.customProgramCacheKey; l.front.material.needsUpdate = true }],
  }
  for (const [name, [change, undo, alone]] of Object.entries(CHANGES)) {
    it(`part with one that is ${name}, and take it back when it is as they are again`, () => {
      const [a, b, c] = [leaf('red'), leaf('red'), leaf('red')]
      const s = stage(a, b, c)
      const all = [[a, b, c].map((l) => l.componentId)]
      expect(s.fronts()).toEqual(all)
      change(b)
      const rest = [a.componentId, c.componentId]
      expect(s.fronts().sort((x, y) => y.length - x.length)).toEqual([rest, ...(alone ?? [[b.componentId]])])
      undo(b)
      expect(s.fronts()).toEqual(all)
    })
  }

  it('are one object with a material of their own too, unless their grain or coat differs', () => {
    // As nestedgroup.ts makes a leaf with a material and grain.
    const grained = (at) => {
      const l = leaf('red', at)
      const material = new THREE.MeshPhysicalMaterial({ color: 'red', transparent: true })
      material.userData = { surface: true,
        grain: { depth: { value: 0 }, period: { value: new THREE.Vector3(1, 1, 1) } } }
      l.front.material = material
      l.front.geometry.setAttribute('grainPosition', l.front.geometry.getAttribute('position'))
      return l
    }
    const pair = [grained([5, 0, 0]), grained([0, 7, 0])]
    const s = stage(...pair)
    const front = s.frame().objects.find((o) => o.material.isMeshPhysicalMaterial)
    expect(corners(front)).toEqual([...triangleAt([5, 0, 0]), ...triangleAt([0, 7, 0])])
    // The grain stays in each leaf's own frame.
    expect([...front.geometry.getAttribute('grainPosition').array])
      .toEqual([0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0])

    const fronts = () => s.frame().objects.filter((o) => o.material.isMeshPhysicalMaterial)
    for (const [change, undo] of [
      [(m) => { m.userData.grain.depth.value = 0.1 }, (m) => { m.userData.grain.depth.value = 0 }],
      [(m) => { m.userData.grain.period.value.x = 40 }, (m) => { m.userData.grain.period.value.x = 1 }],
      [(m) => { m.clearcoat = 1 }, (m) => { m.clearcoat = 0 }],
    ]) {
      change(pair[1].front.material)
      expect(fronts()).toHaveLength(2)
      undo(pair[1].front.material)
      expect(fronts()).toHaveLength(1)
    }
  })

  it('leave a physical material that is no leaf\'s own look to be drawn alone', () => {
    const pair = [leaf('red'), leaf('red')]
    for (const l of pair) l.front.material = new THREE.MeshPhysicalMaterial({ color: 'red', transparent: true })
    expect(stage(...pair).frame().objects).toEqual(expect.arrayContaining([pair[0].front, pair[1].front]))
  })

  it('part by how translucent they are', () => {
    const pair = [leaf('red'), leaf('red')]
    for (const l of pair) l.front.material.opacity = 0.5
    const s = stage(...pair)
    expect(s.fronts()).toHaveLength(1)
    pair[1].front.material.opacity = 0.3
    expect(s.fronts()).toHaveLength(2)
  })

  it('keep their turn: the merged normals, and the bounds the culling and the peel rectangle read', () => {
    const turned = leaf('red', [0, 7, 0])
    turned.rotation.x = Math.PI / 2
    const { geometry } = frontOf(stage(leaf('red'), turned).frame())
    expect(round([...geometry.getAttribute('normal').array].slice(9, 12))).toEqual([0, -1, 0])
    const { boundingBox: box, boundingSphere: sphere } = geometry
    expect(round([...box.min.toArray(), ...box.max.toArray()])).toEqual([0, 0, 0, 1, 7, 1])
    expect(sphere.radius).toBeCloseTo(Math.hypot(1, 7, 1) / 2)
  })

  it('draw their lines with the hook, the layers, the order and the ids of the leaves, a replaced geometry too', () => {
    const pair = [leaf('red'), leaf('red')]
    const hook = () => {}
    for (const l of pair) l.edges.onBeforeRender = hook
    const s = stage(...pair)
    const [batch] = linesOf(s.frame())
    expect([batch.onBeforeRender, batch.renderOrder, batch.layers.mask])
      .toEqual([hook, 999, pair[0].edges.layers.mask])
    expect([...batch.geometry.getAttribute('componentId').array]).toEqual(pair.map((l) => l.componentId))
    for (const l of pair) l.edges.geometry = new FatGeometry().setPositions([0, 0, 5, 1, 0, 5])
    expect(corners(linesOf(s.frame())[0], 'instanceStart')).toEqual([[0, 0, 5], [0, 0, 5]])
    pair[1].edges.onBeforeRender = () => {}
    expect(linesOf(s.frame())).toHaveLength(2)
  })

  it('cast and take shadows as the leaves do, a see-through one by its opacity', () => {
    const pair = [leaf('red'), leaf('red')]
    const caster = new THREE.MeshDepthMaterial({ opacity: 0.5 })
    for (const { front } of pair) {
      front.material.opacity = 0.5
      Object.assign(front, { castShadow: true, receiveShadow: true, customDepthMaterial: caster })
    }
    const { castShadow, receiveShadow, customDepthMaterial } = frontOf(stage(...pair).frame())
    expect([castShadow, receiveShadow, customDepthMaterial]).toEqual([true, true, caster])
  })

  it('part by the width of a line and the size of a point', () => {
    const pair = [leaf('red'), leaf('red')]
    for (const l of pair) {
      l.vertices = new THREE.Points(l.front.geometry.clone(), new THREE.PointsMaterial({ size: 4 }))
      l.add(l.vertices)
    }
    const s = stage(...pair)
    const drawn = () => {
      const { objects } = s.frame()
      return [linesOf({ objects }).length, objects.filter((o) => o.isPoints).length]
    }
    expect(drawn()).toEqual([1, 1])
    pair[1].edges.material.linewidth = 2
    pair[1].vertices.material.size = 8
    expect(drawn()).toEqual([2, 2])
  })

  it('leave out a leaf whose material cannot be shared, and whatever is not a leaf', () => {
    const textured = leaf('red')
    textured.front.material.map = new THREE.Texture()
    const widget = new THREE.Group()
    widget.add(new THREE.Mesh())
    const s = stage(leaf('red'), textured, leaf('red'), widget)
    const { objects } = s.frame()
    expect(objects).toContain(textured.front)
    expect(objects).toContain(widget)
  })
})

describe('a group that has moved', () => {
  it('carries a batch of its own, which moving it further does not merge again', () => {
    const still = [leaf('red'), leaf('red', [2, 0, 0])]
    const arm = compound(leaf('red', [4, 0, 0]), leaf('red', [6, 0, 0]))
    arm.position.set(0, 10, 0)
    const s = stage(...still, arm)
    expect(s.fronts()).toHaveLength(1)

    const armBatch = () => s.frame().objects.filter((o) => o.material.type === 'MeshStandardMaterial')[1]
    arm.position.x = 100
    expect(s.fronts().map((batch) => batch.length)).toEqual([2, 2])
    const { geometry } = armBatch()
    arm.rotation.z = Math.PI / 2
    const batch = armBatch()
    expect(batch.geometry).toBe(geometry)
    // The leaf at x = 4 of the arm, a quarter turn about the arm's origin.
    const [x, y, z] = corners(batch)[0]
    expect([x, y, z].map((v) => Math.round(v * 1e6) / 1e6)).toEqual([100, 14, 0])
  })
})

describe('the passes of a frame', () => {
  it('find the world matrices up to date, and three told not to compute them again', () => {
    const a = leaf('red')
    const s = stage(a)
    a.position.x = 3
    s.batches.draw(s.scene, s.root, () => {
      expect(s.scene.matrixWorldAutoUpdate).toBe(false)
      expect(a.front.matrixWorld.elements[12]).toBe(3)
    })
    expect(s.scene.matrixWorldAutoUpdate).toBe(true)
  })

  it('leave the scene as it was when one throws', () => {
    const s = stage(leaf('red'), leaf('red'))
    const tree = s.root.children
    expect(() => s.batches.draw(s.scene, s.root, () => { throw new Error('lost context') })).toThrow('lost context')
    expect(s.root.children).toBe(tree)
    expect(s.scene.matrixWorldAutoUpdate).toBe(true)
  })

  it('are told what draws the translucent leaves: the faces apart from the edges', () => {
    const glass = [leaf('red'), leaf('red'), leaf('blue')]
    for (const l of glass) l.front.material.opacity = l.back.material.opacity = 0.5
    const hidden = leaf('green')
    hidden.front.material.opacity = 0.5
    hidden.front.material.visible = false
    const solid = leaf('red')
    const { objects, translucent } = stage(...glass, hidden, solid).frame()
    // Of the red pair one front and one back, and the blue leaf's own.
    expect(translucent.faces).toHaveLength(4)
    expect(translucent.faces).toEqual(expect.arrayContaining([glass[2].front, glass[2].back]))
    expect(translucent.faces).not.toContain(solid.front)
    // The edges of the glass; those of the others belong to the opaque pass.
    expect(translucent.lines).toHaveLength(1)
    expect(corners(translucent.lines[0], 'instanceStart')).toHaveLength(3)
    expect(objects).toEqual(expect.arrayContaining([...translucent.faces, ...translucent.lines]))
  })
})

describe('merged geometries', () => {
  it('outlive a frame that draws none of them, and go when something else is merged', () => {
    const [a, b, c] = [leaf('red'), leaf('red'), leaf('red')]
    const s = stage(a, b, c)
    const { geometry } = frontOf(s.frame())
    // One leaf isolated and all shown again: the set is drawn as it was merged.
    a.visible = b.visible = false
    expect(s.frame().objects).toEqual([c.back, c.front, c.edges])
    a.visible = b.visible = true
    expect(frontOf(s.frame()).geometry).toBe(geometry)
    expect(disposeGeometry).not.toHaveBeenCalled()

    a.visible = false
    expect(frontOf(s.frame()).geometry).not.toBe(geometry)
    expect(disposeGeometry).toHaveBeenCalledWith(geometry)
  })

  it('are released with the model', () => {
    const s = stage(leaf('red'), leaf('red'))
    const { geometry } = frontOf(s.frame())
    s.batches.dispose()
    expect(disposeGeometry).toHaveBeenCalledWith(geometry)
  })
})

it('is what the file the hub serves draws a frame and picks through', () => {
  // A rebase of the fork can keep leaf-batches.ts and lose a place that uses it:
  // the picture stays right and every test above green, and only the speed goes.
  expect(SOURCE).toContain('nestedGroup.batches.draw(scene, nestedGroup.rootGroup, ')
  expect(SOURCE).toContain('batches.draw(scene, rootGroup, () => {')
})
