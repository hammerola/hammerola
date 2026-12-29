// A part with a material: what Studio writes onto its own materials and takes
// back (`ObjectGroup.setSurface`), how `setStudio` and the document's
// `materials` table reach it, and the attribute its grain is read at.
//
// Reached through the shipped bundle, as peeling.test.js explains: the
// declarations are cut out of its text and run against three's own module.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it, vi } from 'vitest'

import * as THREE from '../../static/_v/three.module.js'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')

const from = SOURCE.indexOf('const HIGHLIGHT_COLOR_SELECTED$1 = ')
const at = SOURCE.indexOf('class ObjectGroup extends THREE.Group {', from)
if (from < 0 || at < 0) throw new Error('the bundle no longer declares ObjectGroup')
const ObjectGroup = new Function('THREE', 'isMesh', `
${SOURCE.slice(from, SOURCE.indexOf('\n}\n', at) + 3)}
return ObjectGroup;`)(THREE, (object) => object.isMesh === true)

/** The text from `signature` to the first closing brace at `indent` after it. */
function declaration(signature, indent = '') {
  const start = SOURCE.indexOf(`\n${indent}${signature}`)
  const end = SOURCE.indexOf(`\n${indent}}\n`, start)
  if (start < 0 || end < 0) throw new Error(`the bundle no longer declares ${signature}`)
  return SOURCE.slice(start, end + indent.length + 3)
}

/** What a metal reflects in Studio (`StudioLook.metalRoom`). */
const ROOM = { texture: new THREE.Texture(), rotation: new THREE.Euler() }

/** `Viewer`'s Studio switch and `NestedGroup`'s reading of the table. */
const { Studio, surfaceOf } = new Function('THREE', 'ObjectGroup', 'STUDIO_EXPOSURE', `
${declaration('function isMaterialXMaterial(')}
${declaration('function switchShadowMap(')}
class Studio {${['setStudio(on) {', '_enterStudio() {', '_leaveStudio() {', '_showDefaultLook(visible) {']
    .map((signature) => declaration(signature, '    ')).join('')}}
class Table {${declaration('_surfaceOf(tag) {', '    ')}}
return { Studio, surfaceOf: (materialsTable, tag) => Table.prototype._surfaceOf.call({ materialsTable }, tag) };`)(
  THREE, ObjectGroup, 0.95)

const grainAttribute = new Function('THREE',
  `${declaration('function grainAttribute(')}\nreturn grainAttribute;`)(THREE)

/** A leaf of alpha `alpha` with a material, as nestedgroup.ts builds one. */
function part(surface, alpha = 1) {
  const group = new ObjectGroup(0.5, alpha, 0x707070, null, 'solid')
  const front = new THREE.MeshPhysicalMaterial({
    color: '#c9a227', metalness: 0.3, roughness: 0.65, opacity: alpha, transparent: true })
  front.depthWrite = alpha === 1
  if (surface.grain) front.userData.grain = { depth: { value: 0 } }
  group.setBack(new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({
    color: '#c9a227', opacity: alpha, transparent: true })))
  group.setFront(new THREE.Mesh(new THREE.BufferGeometry(), front))
  group.surface = surface
  return group
}

const look = (group) => {
  const m = group.front.material
  return [m.color.getHexString(), group.back.material.color.getHexString(),
    group.originalColor.getHexString(), m.metalness, m.roughness, m.clearcoat,
    m.userData.grain?.depth.value, m.envMap, m.opacity, m.depthWrite]
}

describe('a part with a material', () => {
  it('takes it in Studio and is put back as it was, on the materials it had', () => {
    const group = part({ color: '#404040', metalness: 1, roughness: 0.1, clearcoat: 1,
      grain: { type: 'noise', size: 0.3, depth: 0.02 } })
    const materials = [group.front.material, group.back.material]
    const plain = look(group)

    group.setSurface(ROOM)
    group.setSurface(ROOM)
    expect(look(group))
      .toEqual(['404040', '404040', '404040', 1, 0.1, 1, 0.02, ROOM.texture, 1, true])

    group.setSurface(null)
    expect(look(group)).toEqual(plain)
    expect([group.front.material, group.back.material]).toEqual(materials)
  })

  it('keeps the tint of a selection and takes the colour once it is dropped', () => {
    const group = part({ color: '#404040', metalness: 0, roughness: 0.5 })
    group.toggleSelection()
    const tint = group.front.material.color.getHexString()
    group.setSurface(ROOM)
    expect(group.front.material.color.getHexString()).toBe(tint)
    group.toggleSelection()
    expect(group.front.material.color.getHexString()).toBe('404040')
  })

  it('of glass is see-through in Studio, ghosted no less so, and solid again after', () => {
    const glass = part({ color: '#ffffff', metalness: 0, roughness: 0, transmission: 1 })
    glass.setSurface(ROOM)
    expect([glass.front.material.opacity, glass.front.material.depthWrite]).toEqual([0.25, false])

    glass.opacity = 0.6
    glass.setTransparent(true)
    expect(glass.front.material.opacity).toBe(0.25)
    glass.opacity = 0.1
    glass.setTransparent(true)
    expect(glass.front.material.opacity).toBeCloseTo(0.1)
    glass.setTransparent(false)
    expect(glass.front.material.opacity).toBe(0.25)

    glass.setSurface(null)
    expect([glass.front.material.opacity, glass.back.material.opacity, glass.front.material.depthWrite])
      .toEqual([1, 1, true])
  })
})

describe('the document\'s table of materials', () => {
  const table = {
    brass: { color: '#f2e6b2', metalness: 1, roughness: 0.15 },
    named: 'builtin:chrome',
    preset: { builtin: 'chrome' },
    textured: { values: {}, textures: {} },
  }

  it('gives a surface where it spells the values out, not where it refers elsewhere', () => {
    expect(surfaceOf(table, 'brass')).toBe(table.brass)
    for (const tag of ['named', 'preset', 'textured', 'missing', '', undefined]) {
      expect(surfaceOf(table, tag), String(tag)).toBeNull()
    }
    expect(surfaceOf(null, 'brass')).toBeNull()
  })

  it('is written onto its part by setStudio and taken back', () => {
    const group = part(surfaceOf(table, 'brass'))
    const viewer = Object.assign(new Studio(), {
      _studio: false,
      _studioLook: { attach: vi.fn(), detach: vi.fn(), metalRoom: ROOM },
      renderer: { toneMapping: THREE.NoToneMapping, toneMappingExposure: 1, shadowMap: {} },
      rendered: {
        scene: {}, ambientLight: {}, directLight: {},
        nestedGroup: { groups: { '/Group/a': group } },
        clipping: { refreshCapColors: vi.fn() },
      },
      state: { get: () => 'Z' },
      pickingController: { clearHover: vi.fn() },
      update: vi.fn(),
    })
    const plain = look(group)

    viewer.setStudio(true)
    expect(look(group).slice(0, 5)).toEqual(['f2e6b2', 'f2e6b2', 'f2e6b2', 1, 0.15])
    viewer.setStudio(false)
    expect(look(group)).toEqual(plain)
    expect(viewer.rendered.clipping.refreshCapColors).toHaveBeenCalledTimes(2)
  })
})

describe('the attribute the grain is read at', () => {
  // Longest along Y.
  const position = new THREE.BufferAttribute(new Float32Array([0, 0, 0, 1, 9, 2]), 3)
  const box = new THREE.Box3().setFromBufferAttribute(position)

  it('puts the longest side of the part first for a brushed grain', () => {
    expect([...grainAttribute(position, box, 'brushed').array]).toEqual([0, 0, 0, 9, 2, 1])
  })

  it('is the position itself for noise', () => {
    expect(grainAttribute(position, box, 'noise')).toBe(position)
  })
})
