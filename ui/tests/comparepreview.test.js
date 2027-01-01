// The element of the KiCad viewer with two revisions in it
// (ecad-viewer/packages/ecad-viewer-app/src/ecad-viewer/ecad_viewer.ts) as the
// page drives it: what `previewDocumentDiff` says of the place of a change in
// the view on screen, what a selection that view has nothing of leaves lit, and
// which layers of a board stay drawn from view to view. The element, the
// comparison and the board's viewer (viewers/board/viewer.ts) are the viewer's
// own. What needs a GPU, a worker or a package ui/ does not install is stood in
// for: the renderer, the project that reads the files and the apps round the
// canvases.

import { BoardParser, SchematicParser } from 'kicad-parser'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BBox } from '../../ecad-viewer/packages/ecad-viewer-app/src/base/math/index.ts'
import { KicadPCB, KicadSch } from '../../ecad-viewer/packages/ecad-viewer-app/src/kicad/index.ts'
import themes from '../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/themes/index.ts'
import { BoardViewer } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/board/viewer.ts'

vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/graphics/webgl/index.ts', async () => {
  const { NullRenderer } = await import('../../ecad-viewer/packages/ecad-viewer-app/src/graphics/null-renderer.ts')
  return { WebGL2Renderer: class extends NullRenderer {
    constructor(canvas) { super(); this.canvas = canvas }
  } }
})
vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/project.ts', () => ({
  AssertType: { SCH: 0, PCB: 1 },
  getParserPerfSnapshot: () => ({ parserInvocations: 0 }),
  normalize_variant_name: () => null,
  resolve_variant_request: () => ({ effective: null, requested: null, known: true }),
  /** The files of one revision by their names, a schematic's each one sheet. */
  Project: class extends EventTarget {
    documents = new Map()
    bom_items = []
    get has_boards() { return this.of(KicadPCB).length > 0 }
    get has_schematics() { return this.of(KicadSch).length > 0 }
    get pages() { return this.of(KicadSch).map((document) => ({ project_path: document.filename, filename: document.filename, document })) }
    of(type) { return [...this.documents.values()].filter((document) => document instanceof type) }
    async load({ blobs }) {
      for (const { filename: name, content } of blobs) {
        this.documents.set(name, name.endsWith('_pcb') ? new KicadPCB(name, new BoardParser().parse(content)) : new KicadSch(name, new SchematicParser().parse(content)))
      }
    }
    reset() { this.documents = new Map() }
    adopt(other) { this.documents = other.documents }
    dispose() {}
    file_by_name(name) { return this.documents.get(name) }
    get_first_page() { return this.of(KicadPCB)[0] }
    schematics() { return this.of(KicadSch) }
    on_loaded() {}
    set_active_variant() {}
  },
}))
/** The board's viewer, and the plane a schematic is on. */
let viewer, plane
vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/elements/kc-board/app.ts', () => {
  customElements.define('kc-board-app', class extends HTMLElement {
    viewer = viewer = new BoardViewer(document.createElement('canvas'), true, themes.default.board)
    viewerReady = this.viewer.setup()
    async load(board) { await this.viewerReady; await this.viewer.load(board) }
    revealLoadedContent() {}
  })
  return {}
})
vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/elements/kc-schematic/app.ts', () => {
  customElements.define('kc-schematic-app', class extends HTMLElement {
    plane = plane = {
      diff_boxes: ({ sourceId }) => this.sheets.filter(({ diff }) => diff.itemsBySourceId.has(sourceId)).map(() => [new BBox(0, 0, 9, 9)]),
      ...Object.fromEntries(['mark_diff', 'show_box', 'set_active', 'set_variant', 'set_viewport_insets', 'draw'].map((name) => [name, vi.fn()])),
    }
    async show_plane() {}
    async show_compared({ views }, mode) { this.sheets = views[mode] }
  })
  return {}
})
vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/elements/bom/app.ts', () => ({ BomApp: function BomApp() { return document.createElement('div') } }))
vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/ecad-viewer/tab_header.ts', () => ({ TabHeaderElement: function TabHeaderElement() { return document.createElement('div') } }))
vi.mock('../../ecad-viewer/packages/ecad-viewer-app/src/utils/zip_utils.ts', () => ({}))

const { ECadViewer } = await import('../../ecad-viewer/packages/ecad-viewer-app/src/ecad-viewer/ecad_viewer.ts')

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(800)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(600)
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

let element
/** Two revisions of the file `path` in the element; the session of the comparison. */
function compare(path, docType, changes, before, after) {
  element = new ECadViewer()
  const files = (content) => [{ filename: path, content }]
  return element.prepareComparison({
    comparisonKey: 'a-b', documentPath: path, diffFormat: 'prism', diff: { documents: [{ path, docType, changes }] },
    reference: { revisionKey: 'a', sources: files(before) }, comparison: { revisionKey: 'b', sources: files(after) },
  })
}
const change = (kind, id, typeName = 'PCB_TRACK') => ({ id, typeName, kind, properties: [], children: [] })
const row = (id) => ({ kind: 'changes', ids: [id] })
const select = async (id) => (await element.selectDocumentDiff(row(id))).status

const track = (uuid, y, layer = 'F.Cu') => `(segment (start 10 ${y}) (end 20 ${y}) (width 1) (layer "${layer}") (net 0) (uuid "${uuid}"))`
const board = (...items) => `(kicad_pcb (version 20260206) (generator "pcbnew") (general (thickness 1.6)) (paper "A4")
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user) (25 "Edge.Cuts" user)) (setup (pad_to_mask_clearance 0)) (net 0 "")
  (gr_rect (start 0 0) (end 50 50) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts") (uuid "edge")) ${items.join(' ')})`
/** A text and a track of each side that differ, a track come and one gone. */
const text = (x) => `(gr_text "T" (at ${x} 45) (layer "F.SilkS") (uuid "text") (effects (font (size 1 1) (thickness 0.1))))`
const boards = () => compare('b.kicad_pcb', 'pcb',
  [change('modified', 'moved'), change('modified', 'back'), change('added', 'new'), change('removed', 'old'), change('modified', 'text', 'PCB_TEXT')],
  board(track('moved', 10), track('back', 11, 'B.Cu'), track('old', 30), text(20)),
  board(track('moved', 20), track('back', 21, 'B.Cu'), track('new', 40), text(30)))

it('previewing a change says where it is in the view on screen, and nothing where it is not', async () => {
  const session = await boards()
  const at = (id) => element.previewDocumentDiff(row(id))
  const all = () => ['moved', 'new', 'old'].map(at)
  // the box the renderer keeps of a line: its ends and its width round them
  const box = (y) => [9, y - 1, 12, 2]
  expect(all()).toEqual([box(20), box(40), box(30)])
  await session.setPresentation('reference')
  expect(all()).toEqual([box(10), null, box(30)])
  await session.setPresentation('comparison')
  expect(all()).toEqual([box(20), box(40), null])

  // It is the box a selection goes to; a selection left on is no preview.
  const { target } = await element.selectDocumentDiff(row('moved'))
  expect(at('moved')).toEqual(target.bounds)
  expect(element.previewDocumentDiff(null)).toBe(null)
})

describe('selecting a change the view on screen does not have', () => {
  it('puts out the one lit before it on a board', async () => {
    const session = await boards()
    await session.setPresentation('comparison')
    /** The shapes lit, and how many items are coloured under them. */
    const seen = () => [viewer.layers.selection_fg.graphics?.shapes.length ?? 0, viewer.diff_presentation.statusByItem.size]
    expect([await select('moved'), ...seen()]).toEqual(['applied', 1, 0])
    expect([await select('old'), ...seen()]).toEqual(['missing', 0, 4])
  })

  it('puts out the one lit before it on a schematic', async () => {
    const sheet = (...labels) => `(kicad_sch (version 20250610) (generator "eeschema") (paper "A4") ${
      labels.map((uuid, i) => `(label "L" (at ${10 * i} 10 0) (effects (font (size 1 1))) (uuid "${uuid}"))`).join(' ')})`
    const session = await compare('s.kicad_sch', 'sch', [change('modified', 'kept', 'SCH_LABEL'), change('removed', 'old', 'SCH_LABEL')],
      sheet('kept', 'old'), sheet('kept'))
    await session.setPresentation('comparison')
    expect(await select('kept')).toBe('applied')
    expect(plane.mark_diff.mock.lastCall[0].map(({ sourceId }) => sourceId)).toEqual(['kept'])
    expect(await select('old')).toBe('missing')
    expect(plane.mark_diff.mock.lastCall).toEqual([null])
  })
})

describe('the layers of a board being compared', () => {
  /** The layers drawn, and the active one, as the page reads them. */
  const layers = () => {
    const all = element.getPcbViewState().layers
    return [all.filter((one) => one.visible).map((one) => one.name), all.find((one) => one.highlighted)?.name]
  }

  it('stay hidden and active from view to view, and from row to row', async () => {
    const session = await boards()
    expect(layers()).toEqual([['F.Cu', 'B.Cu', 'F.SilkS', 'Edge.Cuts'], undefined])
    element.setPcbLayerVisibility('B.Cu', false)
    element.setPcbLayerHighlight('F.Cu')
    const kept = [['F.Cu', 'F.SilkS', 'Edge.Cuts'], 'F.Cu']
    for (const view of ['reference', 'comparison', 'composite']) {
      await session.setPresentation(view)
      expect(layers(), view).toEqual(kept)
    }
    await select('text')
    expect(layers()).toEqual(kept)
    // what is lit is not dimmed with the rest beside the active layer
    expect(viewer.layers.selection_fg.highlighted).toBe(true)
    // a track shows the copper it is on alone, and not one that is hidden
    await select('moved')
    expect(layers()).toEqual([['F.Cu'], 'F.Cu'])
    await select('back')
    expect(layers()).toEqual(kept)
    element.clearDocumentDiffSelection()
    expect(layers()).toEqual(kept)
  })

  it('return as the reader left them while a change was lit', async () => {
    const session = await boards()
    await select('moved')
    expect(layers()[0]).toEqual(['F.Cu'])
    element.setPcbLayerVisibility('F.SilkS', true)
    element.setPcbLayerVisibility('F.SilkS', false)
    element.setPcbLayerVisibility('F.Cu', false)
    await select('back')
    expect(layers()).toEqual([['B.Cu'], undefined])
    element.setPcbLayerHighlight('F.Cu')
    await select('text')
    expect(layers()).toEqual([['F.Cu', 'B.Cu', 'Edge.Cuts'], 'F.Cu'])
    await select('back')
    // the active layer, which this track is not on, would only dim it
    expect(layers()).toEqual([['B.Cu'], undefined])
    await session.setPresentation('reference')
    expect(layers()).toEqual([['F.Cu', 'B.Cu', 'Edge.Cuts'], 'F.Cu'])
    await select('back')
    element.setPcbLayerVisibility('F.Cu', false)
    element.clearDocumentDiffSelection()
    expect(layers()).toEqual([['B.Cu', 'Edge.Cuts'], undefined])
    await select('back')
    element.setPcbLayerHighlight('F.Cu')
    element.applyPcbLayerPreset('front')
    element.clearDocumentDiffSelection()
    expect(layers()).toEqual([['F.Cu', 'F.SilkS', 'Edge.Cuts'], undefined])
  })

  it('of one revision alone are as the reader left them after the other was on screen', async () => {
    const inner = (text) => text.replace('(2 "B.Cu" signal)', '(4 "In1.Cu" signal) (2 "B.Cu" signal)')
    const session = await compare('b.kicad_pcb', 'pcb', [change('modified', 'moved')],
      board(track('moved', 10)), inner(board(track('moved', 20))))
    const thereAndBack = async () => {
      await session.setPresentation('reference')
      expect(layers()[0]).not.toContain('In1.Cu')
      await session.setPresentation('composite')
    }
    // a lit track hid it, the reader did not
    await select('moved')
    await thereAndBack()
    expect(layers()[0]).toContain('In1.Cu')
    // and the reader did
    element.setPcbLayerVisibility('In1.Cu', false)
    await thereAndBack()
    expect(layers()[0]).not.toContain('In1.Cu')
  })

  it('tells the page when the layers a lit track hid are back', async () => {
    await boards()
    await select('moved')
    const told = vi.fn(() => layers()[0])
    element.addEventListener('ecad-viewer:view-state-change', told)
    element.clearDocumentDiffSelection()
    expect(told).toHaveLastReturnedWith(['F.Cu', 'B.Cu', 'F.SilkS', 'Edge.Cuts'])
  })
})
