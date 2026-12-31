// A comment's drawing: its data (sketch.js), when the strip and the layer are on
// the page (`composerView` in comments.jsx), where the first stroke hangs the
// comment, the layer's own presses and keys (DrawLayer.jsx, mounted), and how
// the views take a stroke's place.

import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest'

vi.mock('/_v/ecad-viewer.js', () => ({}))

import { armHint, commenting, commentingHere, composerView, drawingHere, firstPen, modeOff, typeInto } from '../src/comments.jsx'
import DrawLayer from '../src/DrawLayer.jsx'
import GerberView from '../src/GerberView.jsx'
import KicadView, { AREA_EVENT } from '../src/KicadView.jsx'
import { add, boxOf, clear, drawnBox, FIRST_PEN, ovalOf, strokePoints, undo } from '../src/sketch.js'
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
    expect(boxOf(strokePoints({ kind: 'rect', from: [5, 5], to: [1, 9] })))
      .toEqual({ left: 1, top: 5, right: 5, bottom: 9 })
    expect(strokePoints({ kind: 'text', at: [7, 8] })).toEqual([[7, 8]])
  })

  it('puts an oval round the rectangle dragged, whichever way, through its corners', () => {
    for (const item of [OVAL, { ...OVAL, from: OVAL.to, to: OVAL.from }]) {
      const { x, y, rx, ry } = ovalOf(item)
      for (const [px, py] of [[0, 0], [20, 0], [0, 10], [20, 10]]) {
        expect(((px - x) / rx) ** 2 + ((py - y) / ry) ** 2).toBeCloseTo(1)
      }
      expect(strokePoints(item)[0][0]).toBeCloseTo(x - rx)
    }
  })

  it('has one box round everything drawn, a text whole', () => {
    expect(drawnBox([LINE, { kind: 'pen', points: [[5, 30], [8, 90]] }, { kind: 'text', at: [25, 1], text: 'here', width: 40 }]))
      .toEqual({ left: 5, top: 1, right: 65, bottom: 90 })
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
    expect(here.compFrameText).toBe('frame with your drawing — attached automatically')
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
  const stroke = () => ({ drawing: DRAWING, points: [[1, 2]] })
  // how a stroke lands on the draft: with no area taken by hand before it
  const LANDED = { ...DRAWING, from: null }

  it('asks the view what it lies on, and lands on the draft that makes', () => {
    const c = page()
    const made = { part: 'lid', partId: '/model/lid', text: '' }
    c.model.place.mockImplementation(() => c.setState({ composer: made }))
    c.values().drawLayer.onStart(stroke())
    expect(c.model.place).toHaveBeenCalledWith({ points: [[1, 2]] })
    expect(c.state.composer).toEqual({ ...made, again: true, drawing: LANDED })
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
    expect(c.state.composer).toEqual({ ...composer, again: true, drawing: LANDED })
    expect(c.state.tool).toBeNull()
  })

  it('makes a draft tied to nothing where the view finds nothing', () => {
    const c = page()
    c.values().drawLayer.onStart(stroke())
    expect(c.state.composer).toEqual({ part: 'model', partId: null, key: null, p: null, n: null, meas: null,
      text: '', photo: null, again: true, drawing: LANDED })
    const board = page({}, { docOpen: BOARD, tools: { frame() {}, face() {}, place: vi.fn() } })
    board.values().drawLayer.onStart(stroke())
    expect(board.state.composer).toMatchObject({ doc: BOARD.file, part: 'board', partId: null, drawing: DRAWING })
  })
})

describe('a drawing on a flat view', () => {
  // the frame stands 100 px into the layer; a millimetre of the board is a pixel of it
  const areaOf = ({ left, top, right, bottom }) => ({ frame: 'board', sheet: null,
    area: [left, top, right - left, bottom - top], items: [`at ${left}`] })
  const still = { rect: { left: 100, top: 0, width: 600, height: 600 }, areaOf }
  const RECT = { kind: 'rect', ink: 'red', from: [300, 10], to: [320, 90] }
  const first = () => ({ drawing: { ...DRAWING, view: null, doc: BOARD.file, still }, points: [] })
  const board = (state) => page(state, { docOpen: BOARD, tools: { frame() {}, face() {}, areas() {} } })

  it('hangs its comment on the area round every stroke, as they come and go', () => {
    const c = board()
    c.values().drawLayer.onStart(first())
    expect(c.state.composer).toMatchObject({ doc: BOARD.file, frame: 'board', area: [-90, 20, 20, 40], items: ['at -90'] })
    c.values().compType({ target: { value: 'both of these' } })
    c.values().drawLayer.onChange((now) => add(now, RECT))
    expect(c.state.composer).toMatchObject({ area: [-90, 10, 310, 80], text: 'both of these', again: true })
    c.values().penUndo()
    expect(c.state.composer).toMatchObject({ area: [-90, 20, 20, 40], text: 'both of these' })
    // drawn afresh after a Clear, it owes nothing to what was wiped
    c.values().penClear()
    c.values().drawLayer.onStart({ ...first(), drawing: { ...first().drawing, items: [RECT] } })
    expect(c.state.composer.area).toEqual([200, 10, 20, 80])
  })

  it('keeps the place taken by hand before it inside, and goes back to it with nothing drawn', () => {
    const c = board({ tool: null, composer: { doc: BOARD.file, text: '', sheet: null, area: [500, 50, 0, 0], items: ['R5'] } })
    c.values().drawLayer.onStart(first())
    expect(c.state.composer).toMatchObject({ area: [-90, 20, 590, 40], items: ['R5', 'at -90'] })
    c.values().penUndo()
    expect(c.state.composer).toMatchObject({ area: [500, 50, 0, 0], items: ['R5'], drawing: null })
  })
})

describe('a drawing over a build that has left', () => {
  it('leaves the draft the place it was given since, as it is cleared', () => {
    const still = { rect: { left: 0, top: 0 }, areaOf: vi.fn() }
    const from = { area: [1, 1, 0, 0], sheet: null, items: [] }
    const c = page({ composer: { doc: BOARD.file, area: [7, 7, 2, 2], text: '',
      drawing: { ...DRAWING, view: null, doc: null, still, from } } }, { docOpen: BOARD, tools: { frame() {}, face() {}, areas() {} } })
    c.values().penClear()
    expect([c.state.composer.area, still.areaOf.mock.calls.length]).toEqual([[7, 7, 2, 2], 0])
  })
})

describe('the Comment mode', () => {
  it('stands through a draft and is taken up again as it closes, until it is turned off', () => {
    const c = page()
    c.values().drawLayer.onStart({ drawing: DRAWING, points: [] })
    expect([c.state.tool, commenting(c.state)]).toEqual([null, true])
    c.values().compCancel()
    expect([c.state.composer, c.state.tool, on(c.values())]).toEqual([null, 'comment', [true, true]])
    // off over a draft: the draft stays, and closing it leaves the tool down
    c.values().drawLayer.onStart({ drawing: DRAWING, points: [] })
    c.setState(modeOff(c.state))
    expect([!!c.state.composer.drawing, commenting(c.state)]).toEqual([true, false])
    c.values().compCancel()
    expect([c.state.tool, on(c.values())]).toEqual([null, [false, false]])
  })

  it('is off over another view than the one the draft stands on, where a press turns it on', () => {
    const s = { tool: null, composer: { doc: BOARD.file, again: true } }
    const other = { id: 's', type: 'schematic', file: 's.kicad_sch' }
    expect([BOARD, other, null].map((doc) => commentingHere(s, doc))).toEqual([true, false, false])
    expect(commentingHere({ ...s, tool: 'comment' }, other)).toBe(true)
  })

  it('takes the draft to another spot with Point', () => {
    const c = page({ tool: null, composer: { text: 'keep' } })
    c.values().pickTool('line')
    expect(c.state.tool).toBeNull()
    c.values().pickTool('point')
    expect([c.state.tool, c.state.composer.text]).toEqual(['comment', 'keep'])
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
    face: () => face, moment: () => ({ at: 2, shot: 2, t: 0.5 }) }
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
    const [{ drawing, points }] = c.onStart.mock.calls[0]
    expect(drawing.items).toEqual([{ kind: 'line', ink: '#1f6fe0', from: [30, 40], to: [800, 90] }])
    expect([drawing.view, drawing.doc, drawing.moment, drawing.size, drawing.still.rect])
      .toEqual(['assembled', null, 2, [800, 600], { left: 10, top: 20, width: 100, height: 50 }])
    expect(drawing.still.grounds).toContain('rgb(1, 2, 3)')
    expect([points[0], points.at(-1)]).toEqual([[30, 40], [800, 90]])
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
      .toEqual([{ kind: 'text', ink: '#e5322d', at: [30, 40], text: 'hole', width: 0 }])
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
    view.state = { layers: [], shown: {}, failed: {}, side: 'top' }
    view.stage = { view: { scale: 2, x: 0, y: 0 }, width: 400, height: 200, side: 'top' }
    const areaOf = view.areas()
    // the board as it stood when the drawing was begun, wherever it is moved since
    view.stage.view = { scale: 9, x: 50, y: 50 }
    expect(areaOf({ left: 200, top: 60, right: 240, bottom: 100 })).toMatchObject({ frame: 'board', area: [0, 0, 20, 20] })
  })

  it('on a KiCad drawing is the area as the viewer places it on its sheet, a dot widened', () => {
    const element = document.createElement('div')
    const drawn = document.createElement('kc-schematic-viewer')
    element.attachShadow({ mode: 'open' }).appendChild(drawn)
    const camera = { bbox: { x: 100, y: 50, w: 200, h: 100 }, viewport_size: { x: 400, y: 200 } }
    drawn.viewer = Object.assign(new EventTarget(), { viewport: { camera } })
    element.itemsInArea = (context, bounds, sheet) => [context, bounds[2], sheet]
    const view = Object.create(KicadView.prototype)
    const onArea = vi.fn()
    Object.assign(view, { props: { comment: { onArea } }, elements: { SCH: element }, asked: null,
      side: () => 'SCH', onScreen: () => true, members: () => ({ SCH: { file: 'a.kicad_sch' } }) })
    // the element's relay: the area on the sheet it is on, at once
    drawn.viewer.addEventListener(AREA_EVENT, ({ detail }) => view.area('SCH', { ...detail, page: 'sub.kicad_sch' }))
    const areaOf = view.areasDrawn()
    camera.bbox = { x: 0, y: 0, w: 1, h: 1 }
    expect(areaOf({ left: 20, top: 40, right: 60, bottom: 80 })).toEqual({ frame: 'sheet', sheet: 'sub.kicad_sch',
      area: [110, 70, 20, 20], items: ['SCH', 20, 'sub.kicad_sch'] })
    expect(areaOf({ left: 100, top: 100, right: 100, bottom: 100 }).area).toEqual([148, 98, 4, 4])
    expect(onArea).not.toHaveBeenCalled()
  })
})
