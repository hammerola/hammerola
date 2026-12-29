// viewer/src/rendering/studio-shadow.ts — which parts cast a shadow in Studio,
// how often the shadow map is rendered and what it covers. How the shadows look
// is looked at on a screenshot.
//
// Reached through the shipped bundle, as peeling.test.js explains: the
// declarations are cut out of its text and run against three's own module.

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

import * as THREE from '../../static/_v/three.module.js'

const SOURCE = readFileSync(resolve(process.cwd(), '../static/_v/three-cad-viewer.esm.js'), 'utf8')

/** The bundle's text from `first` to the end of the block that `last` opens. */
function text(first, last = first, indent = '') {
  const start = SOURCE.indexOf(`\n${indent}${first}`)
  const end = SOURCE.indexOf(`\n${indent}}`, SOURCE.indexOf(`\n${indent}${last}`, start))
  if (start < 0 || end < 0) throw new Error(`the bundle no longer declares ${first} … ${last}`)
  return `${SOURCE.slice(start, end + indent.length + 2)}\n`
}

/** three with a room prefilter that needs no GPU. */
const three = {
  ...THREE,
  PMREMGenerator: class {
    fromScene() { return { texture: new THREE.Texture(), dispose() {} } }
    dispose() {}
  },
}

const { StudioLook, Viewer, assignPassLayers, restorePassLayers } = new Function('THREE', 'deepDispose', `
${text('function isObjectGroup(')}
${text('const PEEL_LAYER = ', 'function restorePassLayers(')}
${text('const MAP_SIZE = ', 'function patchShadowMaterial(')}
${text('const legacy = ', 'class StudioLook {')}
class Viewer {
  constructor(parts) { Object.assign(this, parts); ${text('this.update = (updateMarker', undefined, '        ')} }
  ${text('setStudio(on) {', undefined, '    ')}
  checkChanges() {}
}
return { StudioLook, Viewer, assignPassLayers, restorePassLayers };`)(three, () => {})

/** A leaf with a 10 mm cube for faces, standing at `x`, `y`, `z`. */
function part(x, y, z, opacity = 1) {
  const group = new THREE.Group()
  group.isObjectGroup = true
  group.front = new THREE.Mesh(new THREE.BoxGeometry(10, 10, 10),
    new THREE.MeshStandardMaterial({ transparent: true, opacity }))
  group.add(group.front)
  group.position.set(x, y, z)
  return group
}

/** Studio over a model of `groups`, with the camera at the usual corner. */
function studio(groups) {
  const model = { groups, rootGroup: new THREE.Group().add(...Object.values(groups)) }
  const scene = new THREE.Scene().add(model.rootGroup)
  const camera = new THREE.OrthographicCamera()
  camera.up.set(0, 0, 1)
  camera.position.set(100, -100, 80)
  camera.lookAt(0, 0, 0)
  const look = new StudioLook()
  look.attach(scene, {}, model, true)
  look.aim(camera)
  const lights = () => scene.children.filter((object) => object.isLight && object.castShadow)
  return { scene, camera, look, lights, ground: scene.children.find((object) => object.isMesh) }
}

describe('Studio`s shadows', () => {
  it('take one shadow map a frame, however many passes draw it, and none with Studio off', () => {
    const shadowMap = { enabled: false, autoUpdate: true, needsUpdate: false, type: THREE.PCFShadowMap }
    const start = { ...shadowMap }
    let maps = 0
    // As three's renderer does at the head of every pass.
    const pass = () => {
      if (!shadowMap.enabled || !(shadowMap.autoUpdate || shadowMap.needsUpdate)) return
      maps++
      shadowMap.needsUpdate = false
    }
    const nothing = new Proxy(() => {}, { get: () => nothing, apply: () => nothing })
    const viewer = new Viewer({
      ready: true, bbox: null, lastBbox: null, idPicker: null, _studio: false, _rendered: null,
      renderer: { shadowMap, clear() {}, setViewport() {} },
      rendered: nothing, state: { get: () => null }, pickingController: nothing, cadTools: nothing,
      _studioLook: { aim() {} }, _studioManager: {},
      _depthPeeling: { render: () => { for (let i = 0; i < 11; i++) pass() } },
    })
    const mapsOfFrame = () => {
      maps = 0
      viewer.update(false, false)
      return maps
    }

    expect(mapsOfFrame()).toBe(0)
    viewer.setStudio(true)
    expect([mapsOfFrame(), mapsOfFrame()]).toEqual([1, 1])
    viewer.setStudio(false)
    expect(mapsOfFrame()).toBe(0)
    expect(shadowMap).toEqual(start)
  })

  it('leave with Studio: no light casts then, and no part', () => {
    const { front } = part(0, 0, 0, 0.5)
    const { scene, look, lights } = studio({ glass: front.parent })
    const state = () => [lights().length, front.castShadow, front.customDepthMaterial !== undefined,
      front.material.shadowSide]
    // Both sides: a cut takes the far one away, and a scan may have none.
    expect(state()).toEqual([1, true, true, THREE.DoubleSide])
    look.detach(scene)
    expect(state()).toEqual([0, false, false, null])
  })

  it('are cast by every part on screen, a see-through one as much as its opacity', () => {
    const groups = { solid: part(0, 0, 0), glass: part(20, 0, 0, 0.3), hidden: part(5000, 0, 0) }
    const fronts = Object.entries(groups).map(([name, { front }]) => [name, front])
    const { front } = groups.hidden
    front.material.visible = false
    const { scene, camera, look, lights } = studio(groups)
    // Each part three draws into the map, with the opacity it draws it with: what
    // casts, is visible and lies on the light's layers in the first pass of a
    // frame, when the see-through parts are set aside for the peeling.
    const casts = () => {
      const snapshot = { objects: [], masks: [] }
      const faces = fronts.map(([, face]) => face).filter((face) => face.material.opacity < 1)
      assignPassLayers(scene, camera, { faces, lines: [] }, snapshot)
      const { layers } = lights()[0].shadow.camera
      const drawn = fronts.filter(([, face]) =>
        face.castShadow && face.material.visible && face.layers.test(layers))
      restorePassLayers(snapshot)
      return Object.fromEntries(drawn.map(([name, { customDepthMaterial }]) =>
        [name, customDepthMaterial.opacity]))
    }
    expect(casts()).toEqual({ solid: 1, glass: 0.3 })
    const { fragmentShader } = THREE.ShaderLib.depth
    expect(() => groups.glass.front.customDepthMaterial.onBeforeCompile({ fragmentShader }))
      .not.toThrow()
    const width = () => lights()[0].shadow.camera.right - lights()[0].shadow.camera.left
    expect(width(), 'the map is not spread over what is hidden').toBeLessThan(100)

    front.material.visible = true
    groups.solid.front.material.opacity = 0.6
    groups.glass.front.material.opacity = 1
    look.aim(camera)
    expect(casts()).toEqual({ solid: 0.6, glass: 1, hidden: 1 })
    expect(width()).toBeGreaterThan(3000)
  })

  it('are read on the ground as often after a change of the pixel ratio as on a fresh load', () => {
    /**
     * A page with Studio on, as the program its ground is drawn by in a frame at
     * `ratio`, uniforms and all. three builds a program once for every key.
     */
    const page = () => {
      const { ground: { material, onBeforeRender } } = studio({ solid: part(0, 0, 0) })
      const programs = new Map()
      return (ratio) => {
        const renderer = { shadowMap: { enabled: true }, getPixelRatio: () => ratio }
        onBeforeRender(renderer)
        const key = material.customProgramCacheKey()
        if (!programs.has(key)) {
          const shader = { uniforms: {}, fragmentShader: THREE.ShaderLib.shadow.fragmentShader }
          material.onBeforeCompile(shader, renderer)
          programs.set(key, shader)
        }
        const { uniforms, fragmentShader } = programs.get(key)
        return fragmentShader.replace(/uniform int (\w+)/g,
          (_, name) => `const int ${name} = ${uniforms[name].value}`)
      }
    }
    const [fine, coarse] = [page()(2), page()(1)]
    expect(fine === coarse, 'the ratio decides how often').toBe(false)
    const switched = page()
    expect([2, 1, 2].map((ratio) => switched(ratio) === (ratio === 2 ? fine : coarse)))
      .toEqual([true, true, true])
  })

  it.each([
    ['under the lowest part, a part moved away', null, -65],
    ['at a height of its own', -300, -300],
  ])('stay on the map and on the ground: %s', (_, level, lies) => {
    const groups = { base: part(0, 0, 0), lid: part(0, 0, 10) }
    const { camera, look, lights, ground } = studio(groups)
    groups.lid.position.set(-400, 150, -60)
    look.aim(camera, level)

    const [light] = lights()
    light.updateMatrixWorld()
    light.shadow.updateMatrices(light)
    const corner = new THREE.Vector3()
    for (const { front } of Object.values(groups)) {
      const { array } = front.geometry.getAttribute('position')
      for (let i = 0; i < array.length; i += 3) {
        corner.fromArray(array, i).applyMatrix4(front.matrixWorld)
        const shadow = corner.clone().addScaledVector(light.position,
          (ground.position.z - corner.z) / light.position.z)
        for (const point of [corner, shadow]) {
          const { x, y, z } = point.project(light.shadow.camera)
          expect(Math.max(Math.abs(x), Math.abs(y), Math.abs(z))).toBeLessThan(1)
        }
      }
    }
    expect(ground.position.z).toBeLessThan(lies)
    expect(ground.position.z).toBeGreaterThan(lies - 1)
  })
})
