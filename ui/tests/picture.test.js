// A part with a picture on it (viewer/src/rendering/picture.ts): what
// `NestedGroup` makes of such a leaf of the view document, and who frees the
// picture. How it looks is looked at on a screenshot.
//
// The whole of the shipped bundle is run, against three's own module: a leaf
// goes through most of the library on its way to a mesh.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it, vi } from 'vitest'

import * as THREE from '../../static/_v/three.module.js'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')

const { NestedGroup, Viewer, COMPONENT_ID_ATTRIBUTE } = new Function('THREE', `
${SOURCE.replace(/^import \* as THREE from .*$/m, '')
    .replace(/^import \{(.*)\} from .*$/m, (_, names) => `const {${names.replace(/ as /g, ': ')}} = THREE;`)
    .replace(/^export \{.*\};$/gm, '')}
return { NestedGroup, Viewer, COMPONENT_ID_ATTRIBUTE };`)(THREE)

/** A leaf as src/cadbuild/views.py writes one: a rectangle of 4 by 2, which
 *  `data` lies on where there is any. */
const leaf = (id, data = null, over = {}) => ({
  id, type: 'shapes', subtype: 'solid', name: id.split('/').pop(), color: '#ffffff', alpha: 1,
  state: [1, 1], loc: [[0, 0, 0], [0, 0, 0, 1]],
  texture: data && { image: { data, format: 'png' }, width: 4, height: 2 },
  shape: {
    vertices: [-2, -1, 0, 2, -1, 0, 2, 1, 0, -2, 1, 0], normals: [0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1],
    triangles: [0, 1, 2, 0, 2, 3], uvs: [0, 0, 1, 0, 1, 1, 0, 1],
    triangles_per_face: [2], face_types: [0], edges: [], edge_types: [], segments_per_edge: [], obj_vertices: [],
  },
  ...over,
})

function model(...parts) {
  const group = new NestedGroup({ version: 3, id: '/m', name: 'm', loc: null, parts },
    800, 600, 0x707070, false, 0.25, 0.3, 0.65, 0, 4)
  group.assignIds = true
  group.render()
  return group
}

describe('a part with a picture on it', () => {
  it('is a part like the rest, lit and picked, with the picture as its map', () => {
    const { groups, registry } = model(leaf('/m/plain'), leaf('/m/label', 'QUJD'))
    const [plain, label] = [groups['/m/plain'].front, groups['/m/label'].front]
    expect(label.material.type).toBe(plain.material.type)
    expect(plain.material.map).toBeNull()
    expect(label.material.map.image.src).toBe('data:image/png;base64,QUJD')
    expect([...label.geometry.getAttribute('uv').array]).toEqual([0, 0, 1, 0, 1, 1, 0, 1])

    const ids = [plain, label].map((front) => front.geometry.getAttribute(COMPONENT_ID_ATTRIBUTE).array[0])
    expect(ids[0]).not.toBe(ids[1])
    expect(ids.map((id) => registry.get(id).path)).toEqual(['/m/plain/faces/faces_0', '/m/label/faces/faces_0'])
  })

  it('finds the line of three\'s shaders it replaces, on both of its faces', () => {
    const { groups } = model(leaf('/m/label', 'QUJD'))
    for (const [mesh, name] of [[groups['/m/label'].front, 'physical'], [groups['/m/label'].back, 'basic']]) {
      const shader = { uniforms: {}, vertexShader: THREE.ShaderLib[name].vertexShader,
        fragmentShader: THREE.ShaderLib[name].fragmentShader }
      mesh.material.onBeforeCompile(shader, { shadowMap: { enabled: false } })
      expect(shader.fragmentShader).toContain('texture2D( map, vMapUv )')
    }
  })

  it('shares one texture with another of the same picture, freed with the model and not with a part', () => {
    const nested = model(leaf('/m/a', 'QUJD'), leaf('/m/b', 'QUJD'), leaf('/m/c', 'REVG'))
    const maps = ['a', 'b', 'c'].map((name) => nested.groups[`/m/${name}`].front.material.map)
    expect([maps[0] === maps[1], maps[0] === maps[2]]).toEqual([true, false])
    const freed = vi.fn()
    for (const map of new Set(maps)) map.addEventListener('dispose', freed)
    nested.groups['/m/a'].front.material.dispose()
    expect(freed).not.toHaveBeenCalled()
    nested.dispose()
    expect(freed).toHaveBeenCalledTimes(2)
  })

  it('has the viewer draw a frame when its picture is decoded, and not once the model is gone', () => {
    const nested = model(leaf('/m/a', 'QUJD'))
    const viewer = { getShapeRenderer: () => ({ render: () => ({ group: nested }) }), update: vi.fn() }
    Viewer.prototype.renderTessellatedShapes.call(viewer, {})
    const { image } = nested.groups['/m/a'].front.material.map
    image.dispatchEvent(new Event('load'))
    expect(viewer.update).toHaveBeenCalledTimes(1)
    nested.dispose()
    image.dispatchEvent(new Event('load'))
    expect(viewer.update).toHaveBeenCalledTimes(1)
  })

  it('is drawn after the parts and before the edges, a panel before the sticker on it', () => {
    const { groups } = model(leaf('/m/sticker', 'QUJD'), leaf('/m/plain'),
      leaf('/m/panel', 'REVG', { texture: { image: { data: 'REVG', format: 'png' }, width: 40, height: 20 } }))
    const [plain, panel, sticker] = ['plain', 'panel', 'sticker'].map((name) => groups[`/m/${name}`].front.renderOrder)
    expect(plain).toBeLessThan(panel)
    expect(panel).toBeLessThan(sticker)
    expect(sticker).toBeLessThan(999)
  })
})
