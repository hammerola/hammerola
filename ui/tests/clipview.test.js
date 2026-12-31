// The player of an assembly clip (ui/src/ClipView.jsx): the real component in a
// page, over the real `<hmr-viewport posed>` and a viewer with no GPU (fakes.js)
// whose nodes and camera are three's own. The clock and the animation frames are
// driven by hand. The clips are the cases of clip.test.js, so where a part has
// to stand is clip.py's word here too.

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/viewport/library.js', () => ({ loadViewerLibrary: vi.fn(), loadMeshoptDecoder: vi.fn() }))
vi.mock('../src/clipvideo.js', () => ({
  canMakeVideo: vi.fn(), canMakeSound: vi.fn(), makeVideo: vi.fn(),
}))

import * as THREE from '../../static/_v/three.module.js'
import '../src/viewport/index.js'
import ClipView from '../src/ClipView.jsx'
import { FIELD_OF_VIEW, frameCount } from '../src/clip.js'
import { canMakeSound, canMakeVideo, makeVideo } from '../src/clipvideo.js'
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
  canMakeVideo.mockResolvedValue(true)
  canMakeSound.mockResolvedValue(true)
  makeVideo.mockReset()
  context = { fillRect: vi.fn(), fillText: vi.fn(), measureText: () => ({ width: 40 }), drawImage: vi.fn() }
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext')
    .mockImplementation(function getContext() {
      // The spies are one set for all canvases; which canvas is each context's own.
      context.canvas = this
      return Object.create(context, { canvas: { value: this } })
    })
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
      /[\d.]+ \/ [\d.]+ s/.exec(page.textContent)[0], Math.round(slider().value * 1e6) / 1e6],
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

it('saves the whole clip as a video, each frame of it drawn at the clip\'s size', async () => {
  const c = await opened(PORTRAIT.clip)
  const video = new Blob(['mp4'])
  const at = PORTRAIT.moments[0].at
  let count = 0
  makeVideo.mockImplementation(async (canvas, fps, frames, music, paint) => {
    expect(music).toBeNull()
    count = frames
    expect([canvas.width, canvas.height, fps]).toEqual([1080, 1920, 30])
    context.drawImage.mockClear()
    // The drawing buffer at the video's size, as the element's own size makes it.
    Object.assign(viewer.renderer.domElement, { width: 1080, height: 1920 })
    viewer.resizeCadView.mockClear()
    for (let frame = 0; frame < frames; frame += 1) {
      expect(paint(frame)).toBe(true)
      if (frame === Math.round(at * fps)) stands(momentAt(PORTRAIT, at))
    }
    expect(context.drawImage).toHaveBeenCalledTimes(frames)
    expect(viewer.resizeCadView).not.toHaveBeenCalled()
    return video
  })
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:1'), revokeObjectURL: vi.fn() }))
  let saved = null
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() { saved = [this.download, this.href] })
  await act(async () => { c.page.querySelector('[title^="Download the video"]').click() })
  expect(count).toBe(PORTRAIT.clip.shots.reduce((sum, shot) => sum + frameCount(shot, 30), 0))
  expect(saved).toEqual(['demo.mp4', 'blob:1'])
  expect(URL.createObjectURL).toHaveBeenCalledWith(video)
  expect(c.page.querySelector('[title^="Download the video"]')).not.toBeNull()
})

it('stops saving the video on a press, and takes no other control meanwhile', async () => {
  const c = await opened(PORTRAIT.clip)
  let paint, done
  makeVideo.mockImplementation((canvas, fps, frames, music, draw) => {
    paint = draw
    return new Promise((resolve) => { done = resolve })
  })
  await act(async () => { c.page.querySelector('[title^="Download the video"]').click() })
  act(() => { expect(paint(0)).toBe(true) })
  // The element's size times the density is the clip's, on every display.
  const drawn = () => {
    const { width, height } = c.page.querySelector('hmr-viewport').style
    return [viewer.renderer.setPixelRatio.mock.lastCall, width, height]
  }
  expect(drawn()).toEqual([[2], '540px', '960px'])
  expect(c.page.querySelector('input').disabled).toBe(true)
  c.key()
  expect(c.strip()[0]).toBe('Play')
  // Pressed again before the encoder has stopped, it is still a Stop.
  act(() => c.page.querySelector('[title="Stop"]').click())
  act(() => c.page.querySelector('[title="Stop"]').click())
  expect(paint(1)).toBe(false)
  expect(makeVideo).toHaveBeenCalledTimes(1)
  await act(async () => done(null))
  expect(c.page.querySelector('input').disabled).toBe(false)
  expect(drawn()).toEqual([[1], '100%', '100%'])
})

it('offers no video where the browser cannot make one', async () => {
  canMakeVideo.mockResolvedValue(false)
  const c = await opened(PORTRAIT.clip)
  expect(c.page.querySelector('[title^="Download the video"]')).toBeNull()
})

/** The page's sound, and the reader's pick of a file for it: `heard` is every
 *  start and stop of the music, `pick` a file whose sound is `buffer`, none
 *  where the browser cannot read it. */
function sounded(c) {
  const heard = []
  const context = {
    decodeAudioData: vi.fn(), resume: vi.fn(), close: vi.fn(), destination: {},
    createBufferSource: () => {
      const source = {
        connect: vi.fn(),
        start: (when, from, seconds) => heard.push([source.buffer.name, from, Math.round(seconds * 1e6) / 1e6]),
        stop: () => heard.push('stop'),
      }
      return source
    },
  }
  vi.stubGlobal('AudioContext', function AudioContext() { return context })
  return {
    heard,
    context,
    pick: (name, buffer) => act(async () => {
      if (buffer) context.decodeAudioData.mockResolvedValue(buffer)
      else context.decodeAudioData.mockRejectedValue(new Error('no sound'))
      const input = c.page.querySelector('input[type="file"]')
      Object.defineProperty(input, 'files', { configurable: true, value: [new File(['sound'], name)] })
      input.dispatchEvent(new Event('change', { bubbles: true }))
      await drained()
    }),
  }
}

it('plays the music from the moment under the slider while the clip plays, and puts it in the video', async () => {
  const c = await opened(PORTRAIT.clip)
  const music = sounded(c)
  const tune = { name: 'tune' }
  await c.press()
  await c.pass(0.5)
  await music.pick('tune.mp3', tune)
  expect(music.heard).toEqual([['tune', 0.5, 3]])
  await c.drag(0.9)
  await c.press()
  expect(music.heard.slice(1)).toEqual(['stop', ['tune', 0.9, 2.6]])
  // Over with the clip, however long the file is.
  await c.pass(9)
  expect(music.heard.slice(3)).toEqual(['stop'])
  makeVideo.mockResolvedValue(null)
  await act(async () => { c.page.querySelector('[title^="Download the video"]').click() })
  expect(makeVideo.mock.calls.at(-1)[3]).toBe(tune)
  await act(async () => { c.page.querySelector('[title="Remove the music, tune.mp3"]').click() })
  await c.press()
  expect(music.heard).toHaveLength(4)
  await unmount()
  expect(music.context.close).toHaveBeenCalledTimes(1)
})

it('names the music while it is read, and makes no video before that nor keeps one removed meanwhile', async () => {
  const c = await opened(PORTRAIT.clip)
  const music = sounded(c)
  let read
  await music.pick('long.mp3', new Promise((resolve) => { read = resolve }))
  expect(c.page.textContent).toContain('long.mp3')
  expect(c.page.querySelector('[title^="Download the video"]').style.pointerEvents).toBe('none')
  await act(async () => { c.page.querySelector('[title="Remove the music, long.mp3"]').click() })
  await act(async () => { read({ name: 'long' }) })
  expect(c.page.textContent).not.toContain('long.mp3')
  expect(c.page.querySelector('[title^="Download the video"]').style.pointerEvents).toBe('')
})

it('says that a file is no music the browser can read, and plays on without it', async () => {
  const c = await opened(PORTRAIT.clip)
  const music = sounded(c)
  await music.pick('notes.txt', null)
  expect(c.page.textContent).toContain('Cannot read notes.txt')
  await c.press()
  expect([c.strip()[0], music.heard]).toEqual(['Pause', []])
})

it('offers no music where the video could not carry it', async () => {
  canMakeSound.mockResolvedValue(false)
  const c = await opened(PORTRAIT.clip)
  expect(c.page.querySelector('[title^="Add music"]')).toBeNull()
  expect(c.page.querySelector('[title^="Download the video"]')).not.toBeNull()
})

/** The page's comments as `docComment` hands them. */
const comments = (over) => ({
  on: true, marks: [], focus: null, onArea: vi.fn(), onMarker: vi.fn(), onFocused: vi.fn(), onLost: vi.fn(), ...over,
})
/** A mark of this clip at `at` seconds. */
const marked = (id, at, over) => ({
  id, doc: DOC.file, moment: { at, shot: 1, t: at }, area: [270, 480, 0, 0], part: null, active: false, ...over,
})
const found = (c, selector) => [...c.page.querySelectorAll(selector)]
const click = (element, over) => act(() => {
  element.dispatchEvent(new MouseEvent('click', { bubbles: true, ...over }))
})

it('pauses as the Comment tool is armed, and takes a click as a point of the frame drawn', async () => {
  const comment = comments({ on: false })
  const c = await opened({ shots: [...PORTRAIT.clip.shots, ...LANDSCAPE.clip.shots] }, { comment })
  expect(found(c, '[data-placing]')).toHaveLength(0)
  await c.press()
  await c.pass(0.5)
  await c.draw({ comment: { ...comment, on: true } })
  expect(c.strip()[0]).toBe('Play')
  const [layer] = found(c, '[data-placing]')
  layer.getBoundingClientRect = () => ({ left: 10, top: 20, width: 270, height: 480 })
  // What the pick buffer has under the pixel: a face of the screw.
  const pickAt = vi.fn(() => ({ info: { path: '/Group/cover/screw/faces/faces_0', topo: 'face' } }))
  viewer.idPicker.pickAt = pickAt
  // Played on with Space, a click only pauses.
  await c.key()
  await click(layer)
  expect([c.strip()[0], comment.onArea.mock.calls.length]).toEqual(['Play', 0])
  // A moment between two frames of the second shot: the frame drawn is taken.
  await c.drag(2.01)
  await c.pass(0)
  await click(layer, { clientX: 10 + 135, clientY: 20 + 120 })
  expect(pickAt).toHaveBeenLastCalledWith(135, 120, { windowSize: 1 })
  // Drawn again for the parts where the pose has them now.
  expect(viewer.idPicker.setDirty).toHaveBeenCalled()
  expect(comment.onArea).toHaveBeenLastCalledWith(DOC, {
    frame: 'clip', moment: { at: 2, shot: 2, t: 0.5 }, area: [540, 480, 0, 0], part: 'cover/screw',
  })
  expect(c.strip()[2]).toBe(2)
  // The background names no part, and the edge of the picture is inside it.
  pickAt.mockReturnValue(null)
  await click(layer, { clientX: 10 + 270, clientY: 20 })
  const [, place] = comment.onArea.mock.calls.at(-1)
  expect([place.area, place.part]).toEqual([[1079, 0, 0, 0], undefined])
})

it('shows a comment as a dot, and as a ring on its own frame alone; one past the end is lost', async () => {
  const comment = comments({
    on: false,
    marks: [marked('c1', 0.9), marked('late', 9), marked('draft', 9), marked('other', 1, { doc: 'b.clip' })],
  })
  const c = await opened(PORTRAIT.clip, { comment })
  const rings = () => found(c, '[data-mark]').map((one) => one.dataset.mark)
  expect(found(c, '[data-dot]').map((one) => [one.dataset.dot, one.title])).toEqual([['c1', '0.9 s']])
  expect(comment.onLost.mock.calls).toEqual([[DOC.file, ['late']]])
  expect(rings()).toEqual([])
  await c.press()
  await click(found(c, '[data-dot]')[0])
  await c.pass(0)
  expect(c.strip()).toEqual(['Play', '0.9 / 3.5 s', 0.9])
  stands(momentAt(PORTRAIT, 0.9))
  expect(rings()).toEqual(['c1'])
  await click(found(c, '[data-mark]')[0])
  expect(comment.onMarker.mock.calls).toEqual([['c1'], ['c1']])
  // Not while it plays through that frame, nor on the next one.
  await c.press()
  expect(rings()).toEqual([])
  await c.drag(0.9 + 1 / 30)
  expect(rings()).toEqual([])
  // A row of the rail asks for the moment, once per asking.
  const focus = { doc: DOC.file, moment: { at: 0.9, shot: 1, t: 0.9 } }
  await c.draw({ comment: { ...comment, focus } })
  await c.pass(0)
  expect(c.strip()[2]).toBe(0.9)
  await c.drag(2)
  await c.draw({ comment: { ...comment, focus } })
  expect(c.strip()[2]).toBe(2)
  expect(comment.onFocused).toHaveBeenCalledTimes(1)
  expect(comment.onLost).toHaveBeenCalledTimes(1)
})

it('sends the frame of the draft\'s moment, marked, wherever the slider went', async () => {
  const c = await opened(PORTRAIT.clip, { comment: comments() })
  const png = new Blob(['png'])
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((done) => done(png))
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(540)
  Object.assign(context, { beginPath: vi.fn(), arc: vi.fn(), stroke: vi.fn(), fill: vi.fn() })
  await c.drag(3.2)
  await c.pass(0)
  context.fillText.mockClear()
  const draft = { doc: DOC.file, moment: { at: 0.9, shot: 1, t: 0.9 }, area: [270, 480, 0, 0] }
  let sent
  await act(async () => { sent = await c.props.onTools.mock.calls.at(-1)[0].frame(draft) })
  expect(sent).toBe(png)
  expect(c.strip()[2]).toBe(0.9)
  stands(momentAt(PORTRAIT, 0.9))
  expect(context.fillText.mock.calls.map(([text]) => text).slice(-momentAt(PORTRAIT, 0.9).labels.length))
    .toEqual(momentAt(PORTRAIT, 0.9).labels.map(({ text }) => text))
  // The mark is drawn round the draft's point.
  expect(new Set(context.arc.mock.calls.map(([x, y]) => `${x} ${y}`))).toEqual(new Set(['270 480']))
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
