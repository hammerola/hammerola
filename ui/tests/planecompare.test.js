// Two revisions of a schematic laid over each other (ecad-viewer/packages/
// ecad-viewer-app/src/viewers/schematic/plane-comparison.ts): the sheets each
// view of the comparison puts on the plane, where they stand, and which change
// each item on them is painted as, by the viewer's own painter into a renderer
// that draws nothing; and the targets a diff of several sheet files makes. The
// sheets are synthetic s-expressions read by the viewer's own parser. How the
// colours look is checked in a browser, not here.

import { SchematicParser } from 'kicad-parser'
import { describe, expect, it } from 'vitest'

import { Color } from '../../ecad-viewer/packages/ecad-viewer-app/src/base/color.ts'
import { prepareComparisonDocuments } from '../../ecad-viewer/packages/ecad-viewer-app/src/ecad-viewer/document-comparison.ts'
import { NullRenderer } from '../../ecad-viewer/packages/ecad-viewer-app/src/graphics/null-renderer.ts'
import { KicadSch } from '../../ecad-viewer/packages/ecad-viewer-app/src/kicad/index.ts'
import { SchematicInstanceContext } from '../../ecad-viewer/packages/ecad-viewer-app/src/kicad/schematic.ts'
import themes from '../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/themes/index.ts'
import { DIFF_STATUS_COLORS } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/base/diff-presentation.ts'
import { LayerNames, LayerSet } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/schematic/layers.ts'
import { SchematicPainter } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/schematic/painter.ts'
import { compare_planes } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/schematic/plane-comparison.ts'
import { apply_schematic_render_defaults } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/schematic/render-state.ts'

const effects = '(effects (font (size 1.27 1.27)))'
const field = (name, value) => `(property "${name}" "${value}" (at 0 0 0) ${effects})`
const stroke = '(stroke (width 0) (type default))'
/** A resistor with one pin of the revision whose root sheet is `root`: `left` on
 *  the sheet placed by `sl`, `right` on `sr`'s. */
const resistor = (root) => (uuid, left, right = left) => `(symbol (lib_id "D:R") (at 50 50 0) (unit 1) (uuid "${uuid}") ${field('Reference', left)}
  (instances (project "p" (path "${root}/sl" (reference "${left}") (unit 1)) (path "${root}/sr" (reference "${right}") (unit 1)))))`
const [was, now] = ['/was', '/root'].map(resistor)
const wire = (uuid) => `(wire (pts (xy 10 10) (xy 20 10)) ${stroke} (uuid "${uuid}"))`
const placed = (uuid, file) => `(sheet (at 100 100) (size 40 30) ${stroke} (uuid "${uuid}") ${field('Sheetname', uuid)} ${field('Sheetfile', file)}
  (pin "IN" input (at 100 110 180) (uuid "${uuid}-in") ${effects}))`
const read = (file, paper, ...items) => new KicadSch(file, new SchematicParser().parse(`(kicad_sch (version 20250610) (generator "eeschema") (paper "${paper}")
  (lib_symbols (symbol "D:R" (symbol "R_0_1" (rectangle (start -2 1) (end 2 -1) ${stroke} (fill (type background))))
    (symbol "R_1_1" (pin passive line (at -5 0 0) (length 3) (name "~" ${effects}) (number "1" ${effects}))))) ${items.join('\n')})`))

/** A revision's sheet instances: the sheet `root` and, by the uuid of its symbol there, each one placed on it. */
function revision(root, files, sheets) {
  const page = (key, document, extra) => ({ key, name: key, document, sheet_path: key, context: new SchematicInstanceContext(document, key), ...extra })
  return [page(root, files.top, { number: '1' }),
    ...Object.entries(sheets).map(([uuid, [file, number]]) => page(`${root}/${uuid}`, files[file], { parent_key: root, sheet_uuid: uuid, number }))]
}

// `amp` is placed twice, grows from A4 to A3, loses the part p2 and the wire
// w1, gains the part p4 and the wire w2 and has p3 changed; the sheet `old` is
// gone, `new` has come, and nothing of `note` is changed.
const BEFORE = revision('/was', {
  top: read('top.kicad_sch', 'A4', placed('sl', 'amp.kicad_sch'), placed('sr', 'amp.kicad_sch'), placed('so', 'old.kicad_sch'), placed('st', 'note.kicad_sch')),
  amp: read('amp.kicad_sch', 'A4', was('p1', 'R1', 'R11'), was('p2', 'R2', 'R12'), was('p3', 'R3', 'R13'), wire('w1')),
  old: read('old.kicad_sch', 'A4', was('q1', 'R7'), wire('w7')),
  note: read('note.kicad_sch', 'A4', wire('w9')),
}, { sl: ['amp', '2'], sr: ['amp', '3'], so: ['old', '4'], st: ['note', '5'] })
const AFTER = revision('/root', {
  top: read('top.kicad_sch', 'A4', placed('sl', 'amp.kicad_sch'), placed('sr', 'amp.kicad_sch'), placed('sn', 'new.kicad_sch'), placed('st', 'note.kicad_sch')),
  amp: read('amp.kicad_sch', 'A3', now('p1', 'R1', 'R11'), now('p3', 'R3', 'R13'), now('p4', 'R4', 'R14'), wire('w2')),
  new: read('new.kicad_sch', 'A4', now('q2', 'R8'), wire('w8')),
  note: read('note.kicad_sch', 'A4', wire('w9')),
}, { sl: ['amp', '2'], sr: ['amp', '3'], sn: ['new', '4'], st: ['note', '5'] })

const change = (kind, id, typeName = 'SCH_SYMBOL') => ({ id, typeName, kind, properties: [], children: [] })
const DIFF = { documents: [
  { path: 'top.kicad_sch', docType: 'sch', changes: [change('modified', 'sl', 'SCH_SHEET'), change('removed', 'so', 'SCH_SHEET'), change('added', 'sn', 'SCH_SHEET')] },
  { path: 'amp.kicad_sch', docType: 'sch', changes: [change('removed', 'p2'), change('removed', 'w1', 'SCH_LINE'), change('modified', 'p3'), change('added', 'p4'), change('added', 'w2', 'SCH_LINE')] },
  // the wires of the two are not named: a sheet of one revision is coloured whole
  { path: 'old.kicad_sch', docType: 'sch', changes: [change('removed', 'q1')] },
  { path: 'new.kicad_sch', docType: 'sch', changes: [change('added', 'q2')] },
] }
const { indexes, targets } = prepareComparisonDocuments(DIFF, undefined, 'prism')
const COMPARED = compare_planes(BEFORE, AFTER, new Map(indexes.map((index) => [index.document.path, index])))
const nameOf = ({ page }) => page.sheet_uuid ?? 'top'
const sheetOf = (view, uuid) => COMPARED.views[view].find((sheet) => nameOf(sheet) === uuid)

const NAMES = Object.fromEntries(Object.entries(DIFF_STATUS_COLORS).map(([name, colour]) => [Color.from_css(colour).to_css(), name]))

/** What each item of a compared sheet is painted as, a part with the
 *  designator it is drawn with and its pins after it; and the painted layers. */
function paint({ page, diff }, later_on_top = true) {
  const theme = themes.default.schematic
  const gfx = Object.defineProperty(new NullRenderer(), 'later_on_top', { value: later_on_top })
  apply_schematic_render_defaults(gfx, theme)
  const layers = new LayerSet(theme)
  const painter = new SchematicPainter(gfx, layers, theme)
  painter.diff_presentation = diff
  painter.instance_context = page.context
  const items = {}
  for (const one of new Set(painter.painters.values())) {
    const draw = one.paint.bind(one)
    one.paint = (layer, item, ...rest) => {
      const name = item.number && item.parent ? `${item.parent.uuid}.${item.number}` : item.uuid
      const as = NAMES[gfx.color_transform?.(Color.black).with_alpha(1).to_css()] ?? 'unchanged'
      if (name) items[name] = item.lib_symbol ? `${as} ${painter.active_instance_context.reference(item)}` : as
      draw(layer, item, ...rest)
    }
  }
  painter.paint(page.document, diff.referenceItems)
  return { items, layers }
}

describe('two revisions of a schematic on the plane', () => {
  it('have every sheet in one place in all three views, those of the older one alone after the rest', () => {
    const places = (view) => COMPARED.views[view].map((sheet) => [nameOf(sheet), sheet.offset.x, sheet.offset.y])
    const composite = places('composite')
    expect(composite.map(([key]) => key)).toEqual(['top', 'sl', 'sr', 'sn', 'st', 'so'])
    const [top, sl, sr, , st, so] = composite
    // the root's A4 is 297 mm wide; the cell of `sl` takes the newer A3, 420 mm
    expect(sl.slice(1)).toEqual([347, 0])
    expect(composite.some(([, x]) => x === 347 + 420 + 50)).toBe(true)
    expect(places('comparison')).toEqual(composite.slice(0, 5))
    expect(places('reference')).toEqual([top, sl, sr, so, st])
  })

  it('composite paints each change on every sheet of its file, with that sheet\'s designators, a removed part with its pins', () => {
    const amp = (...[r1, r2, r3, r4]) => ({
      p1: `unchanged ${r1}`, 'p1.1': 'unchanged', p2: `removed ${r2}`, 'p2.1': 'removed', w1: 'removed',
      p3: `modified ${r3}`, 'p3.1': 'modified', p4: `added ${r4}`, 'p4.1': 'added', w2: 'added',
    })
    expect(paint(sheetOf('composite', 'sl')).items).toEqual(amp('R1', 'R2', 'R3', 'R4'))
    expect(paint(sheetOf('composite', 'sr')).items).toEqual(amp('R11', 'R12', 'R13', 'R14'))
    // an entry of a sheet symbol, which the file lists apart, goes with the symbol
    expect(paint(sheetOf('composite', 'top')).items).toEqual({
      sl: 'modified', 'sl-in': 'modified', sr: 'unchanged', 'sr-in': 'unchanged', so: 'removed', 'so-in': 'removed',
      sn: 'added', 'sn-in': 'added', st: 'unchanged', 'st-in': 'unchanged',
    })
  })

  it('composite mutes a sheet with no change and colours whole one that only one revision has', () => {
    expect(['st', 'sn', 'so'].map((uuid) => paint(sheetOf('composite', uuid)).items)).toEqual([
      { w9: 'unchanged' }, { q2: 'added R8', 'q2.1': 'added', w8: 'added' }, { q1: 'removed R7', 'q1.1': 'removed', w7: 'removed' },
    ])
  })

  it('of one revision alone paint its own items, those changed in colour', () => {
    expect(paint(sheetOf('reference', 'sr')).items).toEqual({
      p1: 'unchanged R11', 'p1.1': 'unchanged', p2: 'removed R12', 'p2.1': 'removed', p3: 'modified R13', 'p3.1': 'modified', w1: 'removed',
    })
    expect(paint(sheetOf('comparison', 'sr')).items).toEqual({
      p1: 'unchanged R11', 'p1.1': 'unchanged', p3: 'modified R13', 'p3.1': 'modified', p4: 'added R14', 'p4.1': 'added', w2: 'added',
    })
  })

  it('draw a removed item under the ones there now, whichever of two the renderer keeps on top', () => {
    const wires = (later_on_top) => paint(sheetOf('composite', 'sl'), later_on_top).layers.by_name(LayerNames.wire).items.map((item) => item.uuid)
    expect([wires(true), wires(false)]).toEqual([['w1', 'w2'], ['w2', 'w1']])
  })
})

describe('the targets of a diff', () => {
  it('are those of all its schematic sheets, each in its own file, a wire among them no routing', () => {
    expect(targets.size).toBe(2 * 10)
    const place = (id) => targets.get(`change:${id}`).visuals.map(({ path, sourceId, routing }) => [path, sourceId, routing])
    expect([place('so'), place('w1')]).toEqual([[['top.kicad_sch', 'so', false]], [['amp.kicad_sch', 'w1', false]]])
  })

  it('tell one uuid in two files apart by an id that names the file', () => {
    const moved = (path, kind) => ({ path, docType: 'sch', changes: [change(kind, `${path}/u1`)] })
    const both = prepareComparisonDocuments({ documents: [moved('a.kicad_sch', 'removed'), moved('b.kicad_sch', 'added')] }, undefined, 'prism').targets
    expect(['a.kicad_sch', 'b.kicad_sch'].map((file) => both.get(`change:${file}/u1`).visuals.map(({ path, sourceId, category }) => [path, sourceId, category])))
      .toEqual([[['a.kicad_sch', 'u1', 'removed']], [['b.kicad_sch', 'u1', 'added']]])
  })

  it('need the document named where the diff holds several boards', () => {
    const board = (path) => ({ path, docType: 'pcb', changes: [] })
    expect(() => prepareComparisonDocuments({ documents: [board('a.kicad_pcb'), board('b.kicad_pcb')] }, undefined, 'prism')).toThrow('documentPath is required')
  })
})
