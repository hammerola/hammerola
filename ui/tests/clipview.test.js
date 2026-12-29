// The player of an assembly clip (ui/src/ClipView.jsx): the real component in a
// page, over the real `<hmr-viewport posed>` and a viewer with no GPU (fakes.js)
// whose nodes and camera are three's own. The clock and the animation frames are
// driven by hand. The clips are the cases of clip.test.js, so where a part has
// to stand is clip.py's word here too.

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/viewport/library.js', () => ({ loadViewerLibrary: vi.fn(), loadMeshoptDecoder: vi.fn() }))

import * as THREE from '../../static/_v/three.module.js'
import '../src/viewport/index.js'
import ClipView from '../src/ClipView.jsx'
import { FIELD_OF_VIEW } from '../src/clip.js'
import { MODEL } from '../src/events.js'
import { loadViewerLibrary } from '../src/viewport/library.js'
import { drained, runFrames, stubFrames } from './component.js'
import { fakeViewer, perspectiveCamera } from './fakes.js'
import cases from './fixtures/clip-cases.json'

const [PORTRAIT, LANDSCAPE] = cases.clips
const DOC = { id: 'demo.clip', name: 'demo.clip', type: 'clip', file: 'demo.clip', bytes: 900 }
const VIEWS = [{ id: 'assembled', file: 'v.json', bytes: 9 }]
const SPACE = { key: ' ', bubbles: true, cancelable: true }

let now, viewer, groups, drew, context, unmount

/** The view of the cases with the ids the hub publishes, and its nodes in
 *  `groups` as the viewer builds them. */
const stood = (node, path) => {
  const group = new THREE.Group()
  group.position.set(...node.loc[0])
  group.quaternion.set(...node.loc[1])
  groups[path] = group
  const parts = node.parts && node.parts.map((child) => stood(child, `${path}/${child.name}`))
  if (parts) parts.forEach((child) => group.add(groups[child.id]))
  return { ...node, id: path, ...(parts ? { parts } : {}) }
}

beforeEach(() => {
  now = 1000
  vi.spyOn(performance, 'now').mockImplementation(() => now)
  stubFrames()
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  context = { fillRect: vi.fn(), fillText: vi.fn(), measureText: () => ({ width: 40 }), drawImage: vi.fn() }
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext')
    .mockImplementation(function getContext() { return Object.assign(context, { canvas: this }) })
})

afterEach(async () => {
  if (unmount) await unmount()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

/** The clip on a page: its text (`file`, null where the hub has none), the
 *  build's views and the page's doors. Settled: on screen or refused. */
async function opened(file, { views = VIEWS, ...more } = {}) {
  groups = {}
  const view = stood(cases.view, '/Group')
  const [width, height] = (file && file.size) || [1080, 1920]
  viewer = Object.assign(fakeViewer({
    camera: perspectiveCamera(THREE), groups,
    states: { '/Group/cover/screw': [1, 1], '/Group/frame/post': [1, 1], '/Group/frame/base': [1, 1] },
  }), { render: vi.fn(), resizeCadView: vi.fn(), setStudioGround: vi.fn() })
  viewer.camera.getCamera().aspect = width / height
  viewer.clipping.refreshCapColors = vi.fn()
  // The library draws at the end of this call; the spy it drew with is every
  // frame there was.
  drew = viewer.update
  const stand = viewer.setCameraLocationSettings
  viewer.setCameraLocationSettings = (...args) => {
    stand(...args)
    viewer.update(true, args.at(-1))
  }
  loadViewerLibrary.mockResolvedValue({
    THREE,
    Viewer: function Viewer() { return viewer },
    Display: function Display(box) {
      box.innerHTML = '<div class="tcv_cad_viewer"><div class="tcv_cad_view"></div></div>'
    },
  })
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    if (url === '/b/demo.clip' && file !== null) {
      return new Response(typeof file === 'string' ? file : JSON.stringify(file))
    }
    return url === '/b/v.json' ? new Response(JSON.stringify(view)) : new Response('', { status: 404 })
  }))
  const props = { doc: DOC, url: '/b/demo.clip', base: '/b/', views, onTools: vi.fn(), onReady: vi.fn(), ...more }
  const page = document.body.appendChild(document.createElement('div'))
  const root = createRoot(page)
  const draw = (over) => act(() => root.render(createElement(ClipView, { ...props, ...over })))
  unmount = async () => {
    unmount = null
    await act(async () => root.unmount())
    page.remove()
  }
  await draw()
  // The files and the frames `painted` waits for come one after another.
  for (let i = 0; i < 40 && !props.onReady.mock.calls.length; i += 1) {
    await act(async () => { await drained(); runFrames() })
  }
  const slider = () => page.querySelector('input')
  return {
    page, props, draw,
    /** What the strip says: the button, the time and where the slider is. */
    strip: () => [page.querySelector('[title="Play"],[title="Pause"]').title,
      /[\d.]+ \/ [\d.]+ s$/.exec(page.textContent)[0], Math.round(slider().value * 1e6) / 1e6],
    press: () => act(() => page.querySelector('[title="Play"],[title="Pause"]').click()),
    drag: (at) => act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(slider(), String(at))
      slider().dispatchEvent(new Event('input', { bubbles: true }))
    }),
    key: (over, from = document.body) => act(() => {
      from.dispatchEvent(new KeyboardEvent('keydown', { ...SPACE, ...over }))
    }),
    /** The clock moved on by `seconds` and an animation frame after it. */
    pass: (seconds) => act(() => {
      now += seconds * 1000
      runFrames()
    }),
  }
}

/** Every part on screen and the camera, against a moment of the cases. */
function stands({ placements, camera }) {
  groups['/Group'].updateMatrixWorld(true)
  const [position, quaternion] = [new THREE.Vector3(), new THREE.Quaternion()]
  for (const [path, [at, facing]] of Object.entries(placements)) {
    groups[`/Group/${path}`].matrixWorld.decompose(position, quaternion, new THREE.Vector3())
    at.forEach((value, i) => expect(position.toArray()[i], path).toBeCloseTo(value, 6))
    expect(Math.abs(quaternion.dot(new THREE.Quaternion(...facing))), path).toBeCloseTo(1, 9)
  }
  const { position: eye, target, quaternion: turn } = viewer.locationCalls.at(-1)
  target.forEach((value, i) => expect(value).toBeCloseTo(camera.target[i], 6))
  eye.forEach((value, i) => expect(value).toBeCloseTo(camera.target[i] + camera.distance * camera.toward[i], 6))
  const axis = (...along) => new THREE.Vector3(...along).applyQuaternion(new THREE.Quaternion(...turn)).toArray()
  axis(1, 0, 0).forEach((value, i) => expect(value).toBeCloseTo(camera.right[i], 6))
  axis(0, 1, 0).forEach((value, i) => expect(value).toBeCloseTo(camera.up[i], 6))
}
const momentAt = (one, at) => one.moments.find((moment) => moment.at === at)

it('opens paused on its first frame, and tells the page that it can save one', async () => {
  const c = await opened(PORTRAIT.clip)
  expect(c.strip()).toEqual(['Play', '0.0 / 3.5 s', 0])
  stands(momentAt(PORTRAIT, 0))
  expect(c.props.onReady).toHaveBeenCalledTimes(1)
  expect(Object.keys(c.props.onTools.mock.calls.at(-1)[0])).toEqual(['frame'])
})

it('shows the moment the slider is dragged to, every part and the camera where the video has them', async () => {
  const c = await opened(PORTRAIT.clip)
  await c.press()
  for (const at of [0.9, 1.5, 2.1, 3.2]) {
    await c.drag(at)
    await c.pass(0)
    expect(c.strip()).toEqual(['Play', `${at.toFixed(1)} / 3.5 s`, at])
    stands(momentAt(PORTRAIT, at))
  }
})

it('hides what the shot hides, through the lens of the video, which is given for the longer side', async () => {
  const seen = () => {
    const { fov, aspect } = viewer.camera.getCamera()
    return (Math.atan(Math.tan((fov * Math.PI) / 360) * Math.max(1, aspect)) * 360) / Math.PI
  }
  await opened(PORTRAIT.clip)
  expect(seen()).toBeCloseTo(FIELD_OF_VIEW, 9)
  expect(viewer.setStates).not.toHaveBeenCalled()
  await unmount()
  await opened(LANDSCAPE.clip)
  expect(seen()).toBeCloseTo(FIELD_OF_VIEW, 9)
  expect(viewer.setStates.mock.calls.at(-1)).toEqual([
    { '/Group/cover/screw': [0, 0], '/Group/frame/post': [0, 0], '/Group/frame/base': [0, 0] },
  ])
})

it('keeps the ground of a shot under the lowest point the shot has', async () => {
  const shots = [...PORTRAIT.clip.shots, ...LANDSCAPE.clip.shots]
  const c = await opened({ shots })
  const lowest = [...PORTRAIT.extents, ...LANDSCAPE.extents].map(([low]) => low[2])
  let start = 0
  for (const [i, { seconds }] of shots.entries()) {
    for (const at of [start, start + seconds * 0.7]) {
      await c.drag(at)
      await c.pass(0)
      expect(viewer.setStudioGround.mock.calls.at(-1)[0]).toBeCloseTo(lowest[i], 6)
    }
    start += seconds
  }
})

it('plays by the clock, stops on the last frame, and starts over from there', async () => {
  const c = await opened(PORTRAIT.clip)
  await c.press()
  expect(c.strip()[0]).toBe('Pause')
  await c.pass(0.9)
  expect(c.strip()).toEqual(['Pause', '0.9 / 3.5 s', 0.9])
  stands(momentAt(PORTRAIT, 0.9))
  // A slow machine skips what it had no frame for.
  await c.pass(2.3)
  expect(c.strip()[1]).toBe('3.2 / 3.5 s')
  stands(momentAt(PORTRAIT, 3.2))
  await c.pass(9)
  expect(c.strip()).toEqual(['Play', '3.5 / 3.5 s', 3.5])
  drew.mockClear()
  await c.pass(1)
  expect(drew).not.toHaveBeenCalled()
  await c.press()
  await c.pass(0)
  expect(c.strip()).toEqual(['Pause', '0.0 / 3.5 s', 0])
  stands(momentAt(PORTRAIT, 0))
  // Paused in the middle, it goes on from there.
  await c.pass(0.9)
  await c.press()
  await c.pass(5)
  expect(c.strip()).toEqual(['Play', '0.9 / 3.5 s', 0.9])
  await c.press()
  await c.pass(0.6)
  stands(momentAt(PORTRAIT, 1.5))
})

it('starts over from the last frame the slider was dragged to, whatever the seconds add up to', async () => {
  // 8.200000000000001 s in floating point, and the slider hands back 8.2.
  const [{ camera }] = LANDSCAPE.clip.shots
  const c = await opened({ shots: [1.8, 1.8, 2.8, 1.8].map((seconds) => ({ seconds, camera })) })
  for (const at of [8.2, 8.17]) {
    await c.drag(at)
    await c.pass(0)
    await c.press()
    await c.pass(0.5)
    expect(c.strip()).toEqual(['Pause', '0.5 / 8.2 s', 0.5])
  }
})

it('draws no frame twice, and none while the GPU is at the one before', async () => {
  const c = await opened(PORTRAIT.clip)
  const busy = vi.spyOn(c.page.querySelector('hmr-viewport'), 'isDrawing').mockReturnValue(true)
  drew.mockClear()
  await c.press()
  await c.pass(0.9)
  expect([drew.mock.calls.length, c.strip()[1]]).toEqual([0, '0.9 / 3.5 s'])
  busy.mockReturnValue(false)
  await c.pass(0)
  await c.pass(0.01)
  expect(drew).toHaveBeenCalledTimes(1)
})

it('plays and pauses on Space, unless the key is somebody else\'s', async () => {
  const c = await opened(PORTRAIT.clip)
  await c.key()
  expect(c.strip()[0]).toBe('Pause')
  await c.key()
  expect(c.strip()[0]).toBe('Play')
  // A window of the page over the clip, and one already answered.
  await c.draw({ windowOpen: true })
  await c.key()
  await c.draw({ windowOpen: false })
  await c.key({ repeat: true })
  await c.key({ metaKey: true })
  // A field being typed into, a button with the focus.
  for (const tag of ['textarea', 'button']) {
    const other = c.page.appendChild(document.createElement(tag))
    other.focus()
    await c.key()
    other.remove()
  }
  expect(c.strip()[0]).toBe('Play')
  // The slider has the focus after a drag, and Space is still the clip's.
  c.page.querySelector('input').focus()
  await c.key()
  expect(c.strip()[0]).toBe('Pause')
  // The model under the clip has it, and its viewer keeps the key to itself.
  const model = c.page.appendChild(document.createElement('div'))
  model.addEventListener('keydown', (event) => { event.preventDefault(); event.stopPropagation() })
  await c.key({}, model)
  expect(c.strip()[0]).toBe('Play')
})

it('saves the frame on screen at the clip\'s size, with its labels', async () => {
  const c = await opened(PORTRAIT.clip)
  await c.drag(0.9)
  await c.pass(0)
  const png = new Blob(['png'])
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((done) => done(png))
  viewer.resizeCadView.mockClear()
  context.fillText.mockClear()
  expect(await c.props.onTools.mock.calls.at(-1)[0].frame()).toBe(png)
  expect([context.canvas.width, context.canvas.height]).toEqual([1080, 1920])
  expect(viewer.resizeCadView.mock.calls[0].filter((_, i) => i !== 1).slice(0, 2)).toEqual([1080, 1920])
  expect(viewer.resizeCadView).toHaveBeenCalledTimes(2)
  const lettered = context.fillText.mock.calls.map(([text]) => text)
  expect(lettered).toEqual(momentAt(PORTRAIT, 0.9).labels.map(({ text }) => text))
})

const shot = PORTRAIT.clip.shots[0]
it.each([
  ['a file that is not a clip', '{"shot', {}, 'demo.clip: the file is not valid JSON: '],
  ['a view the build lacks', { ...PORTRAIT.clip, view: 'closed' }, {},
    "demo.clip: 'closed' is no view of this build; near it: 'assembled'"],
  ['a build of documents alone', PORTRAIT.clip, { views: null },
    "demo.clip: 'assembled' is no view of this build; near it: it has none"],
  ['a part the view lacks', { shots: [{ ...shot, hide: ['cover/scrw'] }] }, {},
    "demo.clip: shot 1 hide entry 1: 'cover/scrw' is no part or group of the view 'assembled'"],
  ['a file the hub has not got', null, {}, 'demo.clip did not load: HTTP 404'],
  ['a model that does not load', PORTRAIT.clip, { views: [{ ...VIEWS[0], file: 'gone.json' }] },
    'demo.clip: the model did not load: gone.json -> HTTP 404'],
])('says what is wrong in place of the picture: %s', async (_, file, props, message) => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  const c = await opened(file, props)
  expect(c.page.textContent).toMatch(message)
  expect(c.page.querySelectorAll('hmr-viewport,canvas,input')).toHaveLength(0)
  expect(c.props.onReady).toHaveBeenCalledTimes(1)
  expect(c.props.onTools).not.toHaveBeenCalled()
  // No player for the key to start, and no viewer left of one that was made.
  await c.key()
  await drained()
  expect(viewer.dispose).toHaveBeenCalledTimes(viewer.render.mock.calls.length)
})

it('frees the viewer when it is left while it plays, and keeps its model from the page while it is there', async () => {
  const heard = vi.fn()
  window.addEventListener(MODEL, heard)
  const c = await opened(PORTRAIT.clip)
  const hosted = c.page.querySelector('hmr-viewport')
  window.removeEventListener(MODEL, heard)
  expect(heard).not.toHaveBeenCalled()
  await c.press()
  await unmount()
  expect(viewer.dispose).toHaveBeenCalledTimes(1)
  expect(hosted.viewer).toBeNull()
  drew.mockClear()
  now += 900
  runFrames()
  window.dispatchEvent(new KeyboardEvent('keydown', SPACE))
  runFrames()
  expect(drew).not.toHaveBeenCalled()
})
