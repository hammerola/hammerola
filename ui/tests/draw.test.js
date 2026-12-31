// A comment's drawing: its data (sketch.js), when the strip and the layer are on
// the page (`composerView` in comments.jsx), where the first stroke hangs the
// comment, the layer's own presses and keys (DrawLayer.jsx, mounted), and how
// the views take a stroke's place.

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest'

vi.mock('/_v/ecad-viewer.js', () => ({}))

import { armHint, composerView, drawingHere, firstPen, typeInto } from '../src/comments.jsx'
import DrawLayer from '../src/DrawLayer.jsx'
import GerberView from '../src/GerberView.jsx'
import KicadView from '../src/KicadView.jsx'
import { add, boxOf, clear, FIRST_PEN, strokePoints, undo } from '../src/sketch.js'
import { drained } from './component.js'

const EMPTY = { items: [], past: [] }
const LINE = { kind: 'line', ink: 'red', from: [10, 20], to: [30, 60] }
const OVAL = { kind: 'oval', ink: 'red', from: [0, 0], to: [20, 10] }

describe('the drawing', () => {
  it('is undone step by step, a Clear included, and is never written in place', () => {
    const two = add(add(EMPTY, LINE), OVAL)
    const wiped = clear(two)
    expect([wiped.items, undo(wiped).items, undo(undo(wiped)).items]).toEqual([[], [LINE, OVAL], [LINE]])
    expect([undo(EMPTY), clear(EMPTY), EMPTY.items]).toEqual([EMPTY, EMPTY, []])
  })

  it('says where a stroke runs, from its start', () => {
    expect(strokePoints(LINE)[0]).toEqual([10, 20])
    expect(strokePoints(LINE).at(-1)).toEqual([30, 60])
    expect(boxOf(strokePoints(OVAL))).toEqual({ left: 0, top: 0, right: 20, bottom: 10 })
    expect(boxOf(strokePoints({ kind: 'rect', from: [5, 5], to: [1, 9] })))
      .toEqual({ left: 1, top: 5, right: 5, bottom: 9 })
    expect(strokePoints({ kind: 'text', at: [7, 8] })).toEqual([[7, 8]])
  })
})

// -- on the page ---------------------------------------------------------------

const BOARD = { id: 'b.kicad_pcb', name: 'board', type: 'board', file: 'b.kicad_pcb' }
const NOTES = { id: 'n.md', name: 'notes', type: 'markdown', file: 'n.md' }
const DRAWING = { view: 'assembled', doc: null, size: [800, 600], still: {}, items: [LINE], past: [[]] }

/** The page as `composerView` sees it: its state and its write. */
function page(state = {}, { docOpen = null, tools = null, compared = false, viewer = false } = {}) {
  const model = { frame: vi.fn(), face: vi.fn(), place: vi.fn() }
  const toast = vi.fn()
  const box = { current: { focus: vi.fn() } }
  const c = { state: { view: 'assembled', tool: 'comment', pen: { tool: 'pen', ink: 'red' }, composer: null,
    feed: [], narrow: false, picture: false, ...state } }
  const setState = (patch, done) => {
    c.state = { ...c.state, ...(typeof patch === 'function' ? patch(c.state) : patch) }
    if (done) done()
  }
  c.values = () => composerView(c.state, { viewer, docOpen, tools, model, compared, box, stop: (f) => f,
    set: setState, setState, toast, sendComment: vi.fn() })
  return Object.assign(c, { model, toast, setState, focus: box.current.focus })
}

const on = (v) => [v.stripOn, !!v.drawLayer]

/** A phone: a finger is what the reader points with. */
const byFinger = () => vi.stubGlobal('matchMedia', (query) => ({ matches: query === '(pointer: coarse)' }))

describe('the strip and the layer', () => {
  it('stand while the tool is armed or the composer is shown, the layer with a drawing tool in hand', () => {
    expect(on(page().values())).toEqual([true, true])
    expect(on(page({ tool: null }).values())).toEqual([false, false])
    expect(on(page({ tool: null, composer: { text: '' } }).values())).toEqual([true, true])
    expect(on(page({ pen: FIRST_PEN }).values())).toEqual([true, false])
  })

  it('are not there over markdown, the picture of Render, a comparison or without the token', () => {
    const tools = { frame() {}, face() {}, place() {} }
    expect(on(page({}, { docOpen: BOARD, tools }).values())).toEqual([true, true])
    // a view that hands no frame yet, and markdown, whose view hands none ever
    expect(on(page({}, { docOpen: BOARD }).values())).toEqual([false, false])
    expect(on(page({}, { docOpen: NOTES }).values())).toEqual([false, false])
    expect(on(page({ picture: true }).values())).toEqual([false, false])
    expect(on(page({}, { compared: true }).values())).toEqual([false, false])
    expect(on(page({}, { viewer: true }).values())).toEqual([false, false])
  })

  it('show a drawing over its own view only, with Point out of service there and the pencils anywhere else', () => {
    const composer = { text: '', drawing: DRAWING }
    const here = page({ tool: null, composer, pen: FIRST_PEN }).values()
    expect([here.drawLayer.drawing, here.pointOff, here.undoOff]).toEqual([DRAWING, true, false])
    expect(here.compFrameText).toBe('frame + your drawing — attached automatically')
    const away = page({ composer, view: 'print' }).values()
    expect([away.drawLayer, away.pen.tool, away.pointOff, !!away.pensOff, away.undoOff, away.clearOff])
      .toEqual([null, 'point', false, true, true, true])
  })

  it('lets a drawing over a build that has left be cleared, to draw again', () => {
    const c = page({ composer: { text: 'keep', drawing: { ...DRAWING, view: null } } })
    expect([c.values().drawLayer, !!c.values().pensOff, c.values().clearOff]).toEqual([null, true, false])
    c.values().penClear()
    expect([!!c.values().drawLayer, c.values().pensOff, c.state.composer.text]).toEqual([true, false, 'keep'])
  })

  it('is off the page for a draft about another document, and over a comparison', () => {
    const tools = { frame() {}, face() {}, place() {} }
    const drawing = { ...DRAWING, doc: BOARD.file, view: null }
    const composer = { text: '', doc: 'other.kicad_pcb', drawing }
    const c = page({ composer }, { docOpen: BOARD, tools }).values()
    expect([c.drawLayer, !!c.pensOff, drawingHere(composer, BOARD, null)]).toEqual([null, true, null])
    expect(page({ composer: { text: '', drawing: DRAWING } }, { compared: true }).values().drawLayer).toBeNull()
  })

  it('takes the drawing off the draft with the last stroke undone, the draft staying', () => {
    const c = page({ composer: { text: 'keep', drawing: DRAWING } })
    c.values().penUndo()
    expect(c.state.composer).toEqual({ text: 'keep', drawing: null })
  })

  it('shows the live view after a Clear, and the strokes again after its undo', () => {
    const c = page({ composer: { text: 'keep', drawing: DRAWING } })
    c.values().penClear()
    const { drawLayer, undoOff, pensOff, compFrameText } = c.values()
    expect([drawLayer.drawing, drawLayer.undoable, undoOff, pensOff]).toEqual([null, true, false, false])
    expect(compFrameText).toBe('camera frame — attached automatically')
    c.values().penUndo()
    expect(c.values().drawLayer.drawing.items).toEqual([LINE])
  })

  it('drops a drawing whose frame did not come, and says so', () => {
    const c = page({ composer: { text: '', drawing: DRAWING } })
    c.values().drawLayer.onFail(DRAWING.still)
    expect([c.state.composer.drawing, c.toast.mock.calls]).toEqual([null, [['Could not take the frame']]])
  })
})

describe('the first stroke', () => {
  const stroke = () => ({ drawing: DRAWING, points: [[1, 2]], box: boxOf([[1, 2]]) })

  it('asks the view what it lies on, and lands on the draft that makes', () => {
    const c = page()
    const made = { part: 'lid', partId: '/model/lid', text: '' }
    c.model.place.mockImplementation(() => c.setState({ composer: made }))
    const given = stroke()
    c.values().drawLayer.onStart(given)
    expect(c.model.place).toHaveBeenCalledWith({ points: [[1, 2]], box: given.box })
    expect(c.state.composer).toEqual({ ...made, drawing: DRAWING })
    expect(c.state.tool).toBeNull()
    expect(c.focus).toHaveBeenCalled()
  })

  it('leaves the keyboard of a touch screen down, a pin raising it', () => {
    byFinger()
    const c = page({ pen: firstPen() })
    c.values().drawLayer.onStart(stroke())
    c.values().focusText()
    expect(c.focus).not.toHaveBeenCalled()
    const box = { current: { focus: vi.fn() } }
    typeInto(box, firstPen())
    expect(box.current.focus).not.toHaveBeenCalled()
    typeInto(box, FIRST_PEN)
    expect(box.current.focus).toHaveBeenCalledTimes(1)
  })

  it('is offered to a finger where the view takes one, and markdown keeps its passage', () => {
    const hints = () => [null, BOARD, { type: 'clip' }, { type: 'markdown' }].map(armHint)
    const byMouse = hints()
    byFinger()
    expect(hints()).toEqual(['Draw with a finger, two fingers move the view',
      'Draw with a finger, two fingers move the view', 'Draw with a finger', byMouse[3]])
    expect(byMouse.filter((said) => said.startsWith('Draw'))).toEqual([])
  })

  it('leaves a draft already shown where it hangs', () => {
    const composer = { part: 'lid', partId: '/model/lid', text: 'wider' }
    const c = page({ composer })
    c.values().drawLayer.onStart(stroke())
    expect(c.model.place).not.toHaveBeenCalled()
    expect(c.state.composer).toEqual({ ...composer, drawing: DRAWING })
    expect(c.state.tool).toBeNull()
  })

  it('makes a draft tied to nothing where the view finds nothing', () => {
    const c = page()
    c.values().drawLayer.onStart(stroke())
    expect(c.state.composer).toEqual({ part: 'model', partId: null, key: null, p: null, n: null, meas: null,
      text: '', photo: null, drawing: DRAWING })
    const board = page({}, { docOpen: BOARD, tools: { frame() {}, face() {}, place: vi.fn() } })
    board.values().drawLayer.onStart(stroke())
    expect(board.state.composer).toMatchObject({ doc: BOARD.file, part: 'board', partId: null, drawing: DRAWING })
  })
})

// -- the layer, mounted --------------------------------------------------------

/** A mounted layer over a surface, with a window listener in the page's place. */
async function mounted(props = {}) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const host = document.createElement('div')
  document.body.appendChild(host)
  // the view: a clear canvas on a coloured card
  const card = document.createElement('div')
  const face = document.createElement('canvas')
  card.style.backgroundColor = 'rgb(1, 2, 3)'
  card.appendChild(face)
  document.body.appendChild(card)
  face.getBoundingClientRect = () => ({ left: 10, top: 20, width: 100, height: 50 })
  const surface = { view: 'assembled', doc: null, hold: vi.fn(), frame: vi.fn(() => new Promise(() => {})),
    face: () => face }
  const doors = { onStart: vi.fn(), onChange: vi.fn(), onFail: vi.fn(), focusText: vi.fn() }
  const root = createRoot(host)
  const draw = (over) => act(async () => root.render(createElement(DrawLayer,
    { z: 5, pen: { tool: 'line', ink: 'blue' }, drawing: null, surface, ...doors, ...props, ...over })))
  await draw()
  const layer = host.querySelector('[data-draw-layer]')
  Object.defineProperties(layer, { clientWidth: { value: 800 }, clientHeight: { value: 600 } })
  layer.setPointerCapture = () => {}
  const paged = vi.fn()
  window.addEventListener('keydown', paged)
  onTestFinished(async () => {
    window.removeEventListener('keydown', paged)
    await act(async () => root.unmount())
    host.remove()
    card.remove()
  })
  const pointer = (type, x, y, button = 0) => act(async () => {
    layer.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button }))
  })
  const finger = (type, id, x, y) => act(async () => {
    layer.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y,
      pointerId: id, pointerType: 'touch', isPrimary: id === 1 }))
  })
  const key = (init) => act(async () => {
    layer.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }))
  })
  return { layer, face, surface, paged, pointer, finger, key, draw, ...doors }
}

/** A drawing the page hands the layer, its frame still to come. */
const standing = () => ({ ...DRAWING, still: { rect: {}, ready: new Promise(() => {}) } })

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('the drawing layer', () => {
  it('holds the view, asks its frame and hands the first stroke to the page, clamped to the layer', async () => {
    const c = await mounted()
    await c.pointer('pointerdown', 30, 40)
    await c.pointer('pointermove', 900, 90)
    await c.pointer('pointerup', 900, 90)
    expect([c.surface.hold.mock.calls.length, c.surface.frame.mock.calls.length]).toEqual([1, 1])
    const [{ drawing, points, box }] = c.onStart.mock.calls[0]
    expect(drawing.items).toEqual([{ kind: 'line', ink: '#1f6fe0', from: [30, 40], to: [800, 90] }])
    expect([drawing.view, drawing.doc, drawing.size, drawing.still.rect])
      .toEqual(['assembled', null, [800, 600], { left: 10, top: 20, width: 100, height: 50 }])
    expect(drawing.still.grounds).toContain('rgb(1, 2, 3)')
    expect([points[0], box]).toEqual([[30, 40], { left: 30, top: 40, right: 800, bottom: 90 }])
  })

  it('draws with the primary button only, and nothing for a shape that did not move', async () => {
    const c = await mounted()
    await c.pointer('pointerdown', 30, 40, 2)
    await c.pointer('pointerup', 30, 40, 2)
    expect(c.surface.frame).not.toHaveBeenCalled()
    await c.pointer('pointerdown', 30, 40)
    await c.pointer('pointerup', 30, 40)
    expect([c.onStart.mock.calls.length, c.focusText.mock.calls.length]).toEqual([0, 1])
  })

  it('puts a text on Enter and drops one on Escape, each key its own and the keyboard back with the composer', async () => {
    const c = await mounted({ pen: { tool: 'text', ink: 'red' } })
    const input = () => c.layer.querySelector('[data-draw-text]')
    await c.pointer('click', 30, 40)
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input(), 'hole')
      input().dispatchEvent(new Event('input', { bubbles: true }))
    })
    // its default is a line break in the composer, which has the keyboard next
    const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    await act(async () => { input().dispatchEvent(enter) })
    expect(enter.defaultPrevented).toBe(true)
    expect(c.onStart.mock.calls[0][0].drawing.items)
      .toEqual([{ kind: 'text', ink: '#e5322d', at: [30, 40], text: 'hole' }])
    expect(c.focusText).toHaveBeenCalledTimes(1)

    await c.pointer('click', 30, 40)
    c.paged.mockClear()
    await c.key({ key: 'Escape' })
    expect([input(), c.onStart.mock.calls.length, c.paged.mock.calls.length]).toEqual([null, 1, 0])
    expect(c.focusText).toHaveBeenCalledTimes(2)
  })

  it('takes the undo chord of a standing drawing from the page, by the physical key', async () => {
    const c = await mounted({ drawing: standing(), undoable: true })
    await c.key({ code: 'KeyZ', key: 'я', metaKey: true })
    expect([c.onChange.mock.calls, c.paged.mock.calls.length]).toEqual([[[undo]], 0])
  })

  it('takes the chord from a composer with the keyboard once the drawing changes, until a text is typed there', async () => {
    const c = await mounted({ drawing: standing(), undoable: true })
    const text = document.body.appendChild(document.createElement('textarea'))
    onTestFinished(() => text.remove())
    text.focus()
    await c.draw({ drawing: standing() })
    await c.key({ code: 'KeyZ', metaKey: true })
    expect(c.onChange.mock.calls).toEqual([[undo]])
    text.dispatchEvent(new Event('input', { bubbles: true }))
    await c.key({ code: 'KeyZ', metaKey: true })
    expect([c.onChange.mock.calls.length, c.paged.mock.calls.length]).toEqual([1, 1])
    // a Clear in the strip, which leaves no drawing to show
    await c.draw({ drawing: null })
    await c.key({ code: 'KeyZ', metaKey: true })
    expect(c.onChange).toHaveBeenCalledTimes(2)
  })

  it('keeps a stroke on the drawing when the layer has grown since it was begun', async () => {
    const c = await mounted({ drawing: { ...standing(), size: [400, 300] } })
    await c.pointer('pointerdown', 30, 40)
    await c.pointer('pointermove', 700, 500)
    await c.pointer('pointerup', 700, 500)
    const [[change]] = c.onChange.mock.calls
    expect(change(EMPTY).items).toEqual([{ kind: 'line', ink: '#1f6fe0', from: [30, 40], to: [400, 300] }])
  })

  it('takes a stroke where it is seen when the layer has shrunk since the drawing was begun', async () => {
    const c = await mounted({ drawing: { ...standing(), size: [1600, 600] } })
    await c.pointer('pointerdown', 30, 40)
    await c.pointer('pointermove', 400, 100)
    await c.pointer('pointerup', 400, 100)
    const [[change]] = c.onChange.mock.calls
    expect(change(EMPTY).items).toEqual([{ kind: 'line', ink: '#1f6fe0', from: [60, 80], to: [800, 200] }])
  })

  it('gives two fingers to the view under it as a touchpad\'s, the stroke of the first dropped', async () => {
    const c = await mounted()
    const wheels = []
    document.elementFromPoint = () => c.face
    onTestFinished(() => { delete document.elementFromPoint })
    c.face.addEventListener('wheel', (e) => wheels.push([e.ctrlKey, e.deltaX, e.deltaY, e.clientX, e.fingers]))
    await c.finger('pointerdown', 1, 100, 100)
    await c.finger('pointermove', 1, 110, 100)
    await c.finger('pointerdown', 2, 210, 100)
    await c.finger('pointermove', 2, 310, 100)
    // twice as far apart, about the point between them, which went 50px right
    expect(wheels).toEqual([
      [true, 0, expect.closeTo(-100 * Math.log(2), 9), 160, true], [false, -50, 0, 160, true]])
    await c.finger('pointerup', 1, 110, 100)
    await c.finger('pointermove', 2, 320, 120)
    await c.finger('pointerup', 2, 320, 120)
    expect([wheels.length, c.onStart.mock.calls.length]).toEqual([2, 0])
    // and one finger draws again
    await c.finger('pointerdown', 1, 100, 100)
    await c.finger('pointermove', 1, 150, 100)
    await c.finger('pointerup', 1, 150, 100)
    expect(c.onStart).toHaveBeenCalledTimes(1)
  })

  it('leaves the chord to the page with no drawing', async () => {
    const c = await mounted()
    await c.key({ code: 'KeyZ', ctrlKey: true })
    expect([c.onChange.mock.calls.length, c.paged.mock.calls.length]).toEqual([0, 1])
  })

  it('tells the page of a frame that did not come', async () => {
    const c = await mounted()
    c.surface.frame.mockResolvedValue(null)
    await c.pointer('pointerdown', 30, 40)
    await act(async () => { await drained() })
    expect(c.onFail).toHaveBeenCalledTimes(1)
  })
})

// -- a stroke's place, as each view takes it -------------------------------------

describe('a stroke over a document', () => {
  it('on the Gerbers is the area of its box, in the board\'s units', () => {
    const view = Object.create(GerberView.prototype)
    view.stage = { canvas: { getBoundingClientRect: () => ({ left: 100, top: 50 }) },
      view: { scale: 2, x: 0, y: 0 }, width: 400, height: 200, side: 'top' }
    view.area = vi.fn()
    view.place({ left: 110, top: 60, right: 150, bottom: 90 })
    const [[area]] = view.area.mock.calls
    expect(area.slice(2)).toEqual([20, 15])
  })

  it('on a KiCad drawing is that drag replayed to the viewer, a tiny one widened', () => {
    const element = document.createElement('div')
    const drawn = document.createElement('kc-board-viewer')
    element.attachShadow({ mode: 'open' }).appendChild(drawn)
    drawn.canvas = document.createElement('canvas')
    drawn.viewer = { viewport: { camera: { zoom: 4 } } }
    const view = Object.create(KicadView.prototype)
    view.elements = { pcb: element }
    view.side = () => 'pcb'
    const heard = []
    const hear = (event) => heard.push([event.type, event.button, event.clientX, event.clientY])
    drawn.canvas.addEventListener('mousedown', hear)
    window.addEventListener('mouseup', hear)
    onTestFinished(() => window.removeEventListener('mouseup', hear))
    view.placeDrawn({ left: 10, top: 20, right: 50, bottom: 22 })
    expect(heard).toEqual([['mousedown', 0, 10, 17], ['mouseup', 0, 50, 25]])
    // zoomed in, eight pixels are under the least area the viewer takes
    heard.length = 0
    drawn.viewer.viewport.camera.zoom = 100
    view.placeDrawn({ left: 100, top: 100, right: 100, bottom: 100 })
    expect(heard).toEqual([['mousedown', 0, 70, 70], ['mouseup', 0, 130, 130]])
  })
})
