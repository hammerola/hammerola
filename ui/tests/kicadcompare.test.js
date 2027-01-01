// Two revisions of a schematic or a board laid over each other
// (KicadCompare.jsx): what the viewer is asked for and when, and what the card
// over it does.
//
// The viewer needs a GPU and is checked in a browser. Here its element is a
// plain DOM element carrying the methods the component calls, with a drawing in
// its shadow tree whose camera `setPresentation` refits, as a board's does. The
// component is the real class with `setState` merging in place, its tree read
// off `render()`; the two builds are answered by a stubbed `fetch`.

import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'

vi.mock('/_v/ecad-viewer.js', () => ({}))

import { DIFF_STATUS_COLORS } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/base/diff-presentation.ts'
import { KICAD_DIFF_COLOURS, rereadPage } from '../src/hub.js'
import KicadCompare, { comparable } from '../src/KicadCompare.jsx'
import { emptied } from '../src/kicaddiff.js'
import PcbPanel from '../src/PcbPanel.jsx'
import { collect, texts } from './eltree.js'

const PAIR = ['aaaaaaa111', 'bbbbbbb222']
const BASES = PAIR.map((rev) => `/project/kicad0001/${rev}/`)
const SCHEMATIC = { id: 'hw__amp.kicad_sch', name: 'Amp', type: 'schematic', file: 'hw/amp.kicad_sch', bytes: 10,
  kicad: { schematics: ['hw/amp.kicad_sch'], project: 'hw/amp.kicad_pro' } }
const BOARD = { id: 'hw__amp.kicad_pcb', name: 'Board', type: 'board', file: 'hw/amp.kicad_pcb', bytes: 20,
  kicad: { project: 'hw/amp.kicad_pro' } }
const PROJECT = '{}'

const wire = (uuid, x) => `(wire (pts (xy 0 0) (xy ${x} 0)) (uuid "${uuid}"))`
const label = (uuid, name) => `(label "${name}" (at 1 0 0) (uuid "${uuid}"))`
const SHEETS = [`(kicad_sch (version 20250114) ${wire('w1', 5)} ${label('l1', 'MCLK')})`,
  `(kicad_sch (version 20250114) ${wire('w1', 9)} ${label('l1', 'BCLK')})`]
/** The changed wire and the changed label, as the viewer is told of them. */
const [WIRE, LABEL] = ['w1', 'l1'].map((uuid) => `${SCHEMATIC.file}/${uuid}`)
const BOARDS = [`(kicad_pcb (version 20241229) (segment (start 0 0) (end 1 0) (net "GND") (uuid "t1")))`,
  `(kicad_pcb (version 20241229) (segment (start 0 0) (end 2 0) (net "GND") (uuid "t1")))`]

/** The hub with the document in the builds `has` says, its text `files[i]`, the
 *  builds made at `built`. */
function hub(doc, files, has = [true, true], built = []) {
  const answers = Object.fromEntries(BASES.flatMap((base, at) => [
    [`${base}meta.json`, JSON.stringify({ documents: has[at] ? [doc] : [], built: built[at] })],
    ...(has[at] ? [[`${base}${doc.file}`, files[at]], [`${base}${doc.kicad.project}`, PROJECT]] : [])]))
  vi.stubGlobal('fetch', vi.fn(async (url) => (url in answers ? new Response(answers[url]) : new Response('', { status: 404 }))))
}

/** The element, the calls made of it in `calls`. */
function viewer(name) {
  const element = document.createElement('ecad-viewer')
  const drawing = document.createElement(name)
  // On screen: 10 by 10 round the centre.
  const camera = { center: { x: 0, y: 0, set: (x, y) => Object.assign(camera.center, { x, y }) }, zoom: 1,
    get bbox() {
      const { x, y } = camera.center
      return { x: x - 5, y: y - 5, x2: x + 5, y2: y + 5 }
    } }
  drawing.viewer = { viewport: { camera }, draw: vi.fn(), zoom_fit_top_item: vi.fn() }
  element.attachShadow({ mode: 'open' }).append(drawing)
  const session = {
    setPresentation: vi.fn(async () => { Object.assign(camera, { zoom: 99 }) }), dispose: vi.fn(),
  }
  return Object.assign(element, {
    camera, session, drawing, prepareComparison: vi.fn(async () => session), setViewportInsets: vi.fn(),
    selectDocumentDiff: vi.fn(), previewDocumentDiff: vi.fn(), clearDocumentDiffSelection: vi.fn(),
  })
}

/** The comparison of `doc`, its files in and drawn. */
async function compared(doc, props = {}) {
  const view = new KicadCompare({ doc, pair: PAIR, exit: vi.fn(), onTools: vi.fn(), onReady: vi.fn(), ...props })
  view.setState = (patch, done) => {
    Object.assign(view.state, patch)
    if (done) done()
  }
  const element = viewer(doc === BOARD ? 'kc-board-viewer' : 'kc-schematic-viewer')
  view.setElement(element)
  view.componentDidMount()
  onTestFinished(() => view.componentWillUnmount())
  await vi.waitFor(() => expect(view.state.ready || view.state.error).toBeTruthy())
  return { view, element }
}

const clickable = (view) => collect(view.render(), (el) => (el.props.onClick ? el : undefined))
/** Presses what reads `said`, a row by its name or a tab by its words. */
const press = (view, said) => clickable(view).find((el) => texts(el)[0] === said).props.onClick({ stopPropagation() {} })
const turned = async (view) => { await view.turned }

beforeEach(() => {
  window.history.replaceState(null, '', `/project/kicad0001/${PAIR[0]}/compare/${PAIR[1]}/`)
  rereadPage(window.location.pathname)
})
afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
  rereadPage('/')
})

describe('two revisions of a document laid over each other', () => {
  it('is for a schematic and a board, and no other document', () => {
    expect([SCHEMATIC, BOARD, { type: 'bom' }, { type: 'pdf' }, { type: 'board3d' }].map(comparable))
      .toEqual([true, true, false, false, false])
  })

  it('hands the viewer both revisions\' files and what differs, and the page its Fit and Frame', async () => {
    hub(SCHEMATIC, SHEETS)
    const { view, element } = await compared(SCHEMATIC)
    const [[asked]] = element.prepareComparison.mock.calls
    const { reference, comparison } = asked
    expect([reference, comparison].map((side) => side.sources)).toEqual(SHEETS.map((content) => [
      { filename: SCHEMATIC.kicad.project, content: PROJECT }, { filename: SCHEMATIC.file, content }]))
    expect(reference.revisionKey).not.toBe(comparison.revisionKey)
    expect(asked.diff.documents).toEqual([{ path: SCHEMATIC.file, docType: 'sch',
      changes: [expect.objectContaining({ id: WIRE, kind: 'modified' }), expect.objectContaining({ id: LABEL, kind: 'modified' })] }])
    // All the sheets of a schematic are compared at once; a board is asked for by its path.
    expect('documentPath' in asked).toBe(false)
    expect(view.props.onReady).toHaveBeenCalled()
    const tools = view.props.onTools.mock.lastCall[0]
    expect(Object.keys(tools)).toEqual(['fit', 'frame'])
    tools.fit()
    expect(element.drawing.viewer.zoom_fit_top_item).toHaveBeenCalledTimes(2)
    hub(BOARD, BOARDS)
    const board = await compared(BOARD)
    expect(board.element.prepareComparison.mock.calls[0][0].documentPath).toBe(BOARD.file)
    expect(collect(board.view.render(), (el) => (el.type === PcbPanel ? el : undefined))).toHaveLength(1)
  })

  it('takes a build that does not list the document for one with nothing on it', async () => {
    hub(BOARD, BOARDS, [false, true])
    const { view, element } = await compared(BOARD)
    const [[{ reference, comparison }]] = element.prepareComparison.mock.calls
    expect(reference.sources).toEqual([{ filename: BOARD.file, content: emptied(BOARDS[1]) }])
    expect(comparison.sources[1].content).toBe(BOARDS[1])
    expect(texts(view.render())).toEqual(expect.arrayContaining(['GND', 'added', '+1 track']))
  })

  it('counts as added what the later build has, whichever of the two was named first', async () => {
    const [older, newer] = [BOARDS[0], BOARDS[1].replace('(segment', `(segment (start 0 5) (end 9 5) (net "VCC") (uuid "t2")) (segment`)]
    hub(BOARD, [newer, older], [true, true], ['2026-12-31T04:33:00Z', '2026-12-26T22:15:00Z'])
    const { view, element } = await compared(BOARD)
    const [[{ reference, comparison }]] = element.prepareComparison.mock.calls
    expect([reference, comparison].map((side) => side.sources[1].content)).toEqual([older, newer])
    expect(texts(view.render())).toEqual(expect.arrayContaining(['VCC', 'added', 'added — only in aaaaaaa']))
  })

  it('goes to what a clicked row names and lights it, and puts it out on a second click', async () => {
    hub(SCHEMATIC, SHEETS)
    const { view, element } = await compared(SCHEMATIC)
    const lit = () => clickable(view).filter((el) => texts(el)[0] === 'BCLK').map((el) => el.props.style.background)
    const [idle] = lit()
    press(view, 'BCLK')
    expect(element.selectDocumentDiff).toHaveBeenLastCalledWith({ kind: 'changes', ids: [LABEL] })
    expect(lit()).not.toEqual([idle])
    press(view, 'Wires')
    expect(element.selectDocumentDiff).toHaveBeenLastCalledWith({ kind: 'changes', ids: [WIRE] })
    expect(lit()).toEqual([idle])
    expect(element.clearDocumentDiffSelection).not.toHaveBeenCalled()
    press(view, 'Wires')
    expect(element.clearDocumentDiffSelection).toHaveBeenCalledTimes(1)
    expect(view.state.lit).toBe(null)
  })

  it('fits the drawing beside the card, and on a narrow window under it, as tall as it is', async () => {
    hub(SCHEMATIC, SHEETS)
    const { view, element } = await compared(SCHEMATIC)
    Object.defineProperty(element, 'clientWidth', { value: 1600 })
    press(view, 'BCLK')
    const beside = element.setViewportInsets.mock.lastCall[0]
    expect([beside.left > beside.right, beside.top]).toEqual([true, undefined])
    view.state.narrow = true
    view.setCard({ offsetHeight: 300 })
    press(view, 'Wires')
    const under = element.setViewportInsets.mock.lastCall[0]
    expect([under.top >= 300, under.left === under.right]).toEqual([true, true])
  })

  it('shows one revision alone from the place the reader is at, the lit row lit in it', async () => {
    hub(SCHEMATIC, SHEETS)
    const { view, element } = await compared(SCHEMATIC)
    await turned(view)
    Object.assign(element.camera, { zoom: 7 })
    element.camera.center.set(30, 40)
    press(view, 'BCLK')
    for (const tab of ['aaaaaaa', 'bbbbbbb']) {
      press(view, tab)
      await turned(view)
    }
    expect(element.session.setPresentation.mock.calls).toEqual([['composite'], ['reference'], ['comparison']])
    expect([element.camera.center.x, element.camera.center.y, element.camera.zoom]).toEqual([30, 40, 7])
    expect(element.previewDocumentDiff).toHaveBeenLastCalledWith({ kind: 'changes', ids: [LABEL] })
  })

  it('goes to the lit row where the revision shown has it out of the view', async () => {
    hub(SCHEMATIC, SHEETS)
    const { view, element } = await compared(SCHEMATIC)
    press(view, 'BCLK')
    await turned(view)
    element.selectDocumentDiff.mockClear()
    // Partly in the view, then beside it, then not in the revision at all.
    for (const [tab, box, gone] of [['aaaaaaa', [4, 4, 3, 3], 0], ['bbbbbbb', [6, 0, 3, 3], 1], ['aaaaaaa', null, 1]]) {
      element.previewDocumentDiff.mockReturnValue(box)
      press(view, tab)
      await turned(view)
      expect(element.selectDocumentDiff).toHaveBeenCalledTimes(gone)
    }
    expect(element.selectDocumentDiff).toHaveBeenLastCalledWith({ kind: 'changes', ids: [LABEL] })
  })

  it('says what went wrong in the card, and lets the viewer go with the page', async () => {
    hub(SCHEMATIC, SHEETS)
    const { view, element } = await compared(SCHEMATIC)
    view.componentWillUnmount()
    expect(element.session.dispose).toHaveBeenCalledTimes(1)
    expect(view.props.onTools).toHaveBeenLastCalledWith(null)
    vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 404 })))
    const broken = await compared(SCHEMATIC)
    expect(texts(broken.view.render())).toContain('The comparison did not finish')
    expect(broken.view.props.onReady).toHaveBeenCalled()
    hub(BOARD, BOARDS, [false, false])
    expect(texts((await compared(BOARD)).view.render())).toContain('Neither revision has this document.')
  })

  it('explains the colours the viewer draws the changes in', () => {
    expect([KICAD_DIFF_COLOURS.added, KICAD_DIFF_COLOURS.removed, KICAD_DIFF_COLOURS.changed])
      .toEqual([DIFF_STATUS_COLORS.added, DIFF_STATUS_COLORS.removed, DIFF_STATUS_COLORS.modified])
  })
})
