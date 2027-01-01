// Two revisions of a board laid over each other (ecad-viewer/packages/
// ecad-viewer-app/src/viewers/base/diff-presentation.ts and the board's
// painters): which items each view of the comparison colours, how a changed
// zone is drawn, where a change inside a footprint is found and what is lit when
// it is selected. The boards are synthetic s-expressions shaped as KiCad 10
// writes them, read by the viewer's own parser and painted by its own painter
// into a renderer that draws nothing. How the colours look is checked in a
// browser, not here.

import { BoardParser, SchematicParser } from 'kicad-parser'
import { describe, expect, it } from 'vitest'

import { BBox } from '../../ecad-viewer/packages/ecad-viewer-app/src/base/math/index.ts'
import { prepareComparisonDocuments } from '../../ecad-viewer/packages/ecad-viewer-app/src/ecad-viewer/document-comparison.ts'
import { NullRenderer } from '../../ecad-viewer/packages/ecad-viewer-app/src/graphics/null-renderer.ts'
import { KicadPCB, KicadSch } from '../../ecad-viewer/packages/ecad-viewer-app/src/kicad/index.ts'
import themes from '../../ecad-viewer/packages/ecad-viewer-app/src/kicanvas/themes/index.ts'
import {
  build_diff_presentation, build_diff_side_presentation, diff_items, diff_status_color,
} from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/base/diff-presentation.ts'
import { LayerSet } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/board/layers.ts'
import { BoardPainter } from '../../ecad-viewer/packages/ecad-viewer-app/src/viewers/board/painter.ts'

const LAYERS = '(0 "F.Cu" signal) (4 "In1.Cu" signal) (2 "B.Cu" signal) (1 "F.Mask" user) (3 "B.Mask" user)'
  + ' (5 "F.SilkS" user) (7 "B.SilkS" user) (25 "Edge.Cuts" user)'
const board = (...items) => new KicadPCB('b.kicad_pcb', new BoardParser().parse('(kicad_pcb (version 20260206) (generator "pcbnew")'
  + ` (general (thickness 1.6)) (paper "A4") (layers ${LAYERS}) (setup (pad_to_mask_clearance 0))\n${items.join('\n')}\n)`))

/** A part turned 90° at (`x`, 10): a pad, a silkscreen line `line` and its
 *  designator at `text` of its own frame. An item's uuid is the part's and its own name. */
const part = (ref, x, { text = '0 -3', hide = false, line = true } = {}) => `(footprint "T" (layer "F.Cu") (uuid "${ref}") (at ${x} 10 90)
  (property "Reference" "${ref}" (at ${text} 90) (layer "F.SilkS") ${hide ? '(hide yes)' : ''} (uuid "${ref}-ref") (effects (font (size 1 1) (thickness 0.15))))
  ${line ? `(fp_line (start -1 1) (end 1 1) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "${ref}-line"))` : ''}
  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (uuid "${ref}-pad")))`

const xy = (points) => `(pts ${points.map(([x, y]) => `(xy ${x} ${y})`).join(' ')})`
const outlineTo = (x) => [[0, 20], [x, 20], [x, 40], [0, 40]]
const ISLANDS = [[[1, 21], [9, 21], [9, 39]], [[11, 21], [19, 21], [19, 39]]]
/** A zone of two islands within its outline, or with no fill a rule area. */
const zone = (uuid, layer, x, islands = ISLANDS) => `(zone (layer "${layer}") (uuid "${uuid}") (hatch edge 0.5) (connect_pads (clearance 0.2)) (min_thickness 0.2)
  ${islands.length ? '(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.4))' : '(keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))'}
  (polygon ${xy(outlineTo(x))}) ${islands.map((points) => `(filled_polygon (layer "${layer}") ${xy(points)})`).join(' ')})`

// R1's designator has moved and R3's has been hidden, R2 has moved whole, R4
// stands but for its line, which is gone, and its designator, which is hidden
// and named as gone, and R5 is gone whole; the plane has grown, a rule area has
// come, and the plane beside it is as it was.
const BEFORE = board(part('R1', 20, { text: '0 3' }), part('R2', 38), part('R3', 60), part('R4', 80), part('R5', 100),
  zone('plane', 'In1.Cu', 50), zone('same', 'In1.Cu', 60))
const AFTER = board(part('R1', 20), part('R2', 40), part('R3', 60, { hide: true }), part('R4', 80, { hide: true, line: false }),
  zone('plane', 'In1.Cu', 70), zone('same', 'In1.Cu', 60), zone('rule', 'F.Cu', 30, []))

const change = (kind, id, typeName) => ({ id, typeName, kind, properties: [], children: [] })
const DIFF = { documents: [{ path: 'b.kicad_pcb', docType: 'pcb', changes: [
  change('modified', 'R1-ref', 'PCB_FIELD'), change('modified', 'R2', 'FOOTPRINT'), change('modified', 'R3-ref', 'PCB_FIELD'),
  change('removed', 'R4-line', 'PCB_SHAPE'), change('removed', 'R4-ref', 'PCB_FIELD'), change('removed', 'R5', 'FOOTPRINT'),
  change('modified', 'plane', 'ZONE'), change('added', 'rule', 'ZONE'),
] }] }
const [INDEX] = prepareComparisonDocuments(DIFF, undefined, 'prism').indexes
const COMPOSITE = [AFTER, build_diff_presentation(INDEX, BEFORE, AFTER)]
const OLDER = [BEFORE, build_diff_side_presentation(INDEX, BEFORE, 'reference')]
const NEWER = [AFTER, build_diff_side_presentation(INDEX, AFTER, 'comparison')]

/** `document` painted under `diff`: what each item was painted as, and the layers. */
function paint([document, diff = null]) {
  const gfx = new NullRenderer()
  const layers = new LayerSet(document, themes.default.board)
  const painter = new BoardPainter(gfx, layers, themes.default.board)
  painter.diff_presentation = diff
  const items = new Set()
  for (const one of new Set(painter.painters.values())) {
    const draw = one.paint.bind(one)
    one.paint = (layer, item, ...rest) => {
      if (item.uuid) items.add(`${item.uuid} ${painter.paint_status}`)
      draw(layer, item, ...rest)
    }
  }
  painter.paint(document, diff?.referenceItems)
  return { painter, layers, items: [...items].sort() }
}
/** What the parts were painted as, with their items. */
const parts = (view) => paint(view).items.filter((item) => item.startsWith('R'))
const whole = (ref, status, ...names) => [`${ref} ${status}`, ...names.map((name) => `${ref}-${name} ${status}`)]

const find = ([, diff], sourceId) => diff_items(diff, { path: 'b.kicad_pcb', sourceId, sourceSide: 'comparison' })[0]
const shapes = (layer) => layer.graphics.shapes
const points = (layer) => shapes(layer).flatMap((shape) => shape.points.map(({ x, y }) => [+x.toFixed(3), +y.toFixed(3)]))
const isColour = (colour, status) => colour.with_alpha(1).to_css() === diff_status_color(status).with_alpha(1).to_css()

describe('a change inside a footprint', () => {
  it('colours that item alone in the overlay, one that is gone over the part that stands', () => {
    expect(parts(COMPOSITE)).toEqual([
      'R1 unchanged', 'R1-line unchanged', 'R1-pad unchanged', 'R1-ref modified',
      ...whole('R2', 'modified', 'line', 'pad', 'ref'),
      'R3 unchanged', 'R3-line unchanged', 'R3-pad unchanged', 'R3-ref modified',
      ...whole('R4', 'unchanged', 'pad', 'ref'), 'R4-line removed', 'R4-ref removed',
      ...whole('R5', 'removed', 'line', 'pad', 'ref'),
    ].sort())
  })

  it('colours that item alone in each revision that has it', () => {
    const same = ['R1 unchanged', 'R1-line unchanged', 'R1-pad unchanged', 'R1-ref modified', ...whole('R2', 'modified', 'line', 'pad', 'ref'),
      'R3 unchanged', 'R3-line unchanged', 'R3-pad unchanged', 'R3-ref modified', ...whole('R4', 'unchanged', 'pad'), 'R4-ref removed']
    expect(parts(OLDER)).toEqual([...same, 'R4-line removed', ...whole('R5', 'removed', 'line', 'pad', 'ref')].sort())
    expect(parts(NEWER)).toEqual(same.sort())
  })

  it('is found where the item is on the board, a hidden text where its part is', () => {
    const { layers } = paint(COMPOSITE)
    const boxOf = (item) => BBox.combine(layers.changed_item_bboxes(item))
    const [text, moved] = [find(COMPOSITE, 'R1-ref'), boxOf(find(COMPOSITE, 'R1-ref'))]
    // (0, -3) of a part at (20, 10) turned 90° is (17, 10) of the board
    expect([moved.center.x, moved.center.y].map(Math.round)).toEqual([17, 10])
    expect(moved.x2).toBeLessThan(19)
    // the part's own box still holds the text and the pad
    const around = boxOf(text.parent)
    expect([around.x <= moved.x, around.x2 >= 20.5]).toEqual([true, true])
    const hidden = find(COMPOSITE, 'R3-ref')
    expect(boxOf(hidden).valid).toBe(true)
    expect(layers.changed_item_bboxes(hidden)).toEqual(layers.changed_item_bboxes(hidden.parent))
  })

  it('that is gone is drawn, found and lit where the older revision had it', () => {
    const { painter, layers } = paint(COMPOSITE)
    const old = layers.by_name('F.SilkS').items.find((item) => item.uuid === 'R4-line')
    // from (-1, 1) to (1, 1) of a part at (80, 10) turned 90°
    const ends = [[81, 11], [81, 9]]
    expect(shapes(layers.by_name('F.SilkS')).filter((line) => isColour(line.color, 'removed'))
      .map((line) => line.points.map(({ x, y }) => [+x.toFixed(3), +y.toFixed(3)]))).toEqual(expect.arrayContaining([ends]))
    const box = BBox.combine(layers.changed_item_bboxes(find(COMPOSITE, 'R4-line')))
    expect([find(COMPOSITE, 'R4-line') === old, +box.center.x.toFixed(3), +box.center.y.toFixed(3)]).toEqual([true, 81, 10])
    painter.paint_diff_selection([{ item: old, status: 'removed' }])
    expect(points(layers.selection_fg)).toEqual(ends)
  })

  it('that is gone and had nothing to be seen is found where its part was', () => {
    const [before, after] = [0, 1].map(() => board(part('R1', 20, { hide: true })))
    const gone = { documents: [{ path: 'b.kicad_pcb', docType: 'pcb', changes: [change('removed', 'R1-ref', 'PCB_FIELD')] }] }
    const view = [after, build_diff_presentation(prepareComparisonDocuments(gone, undefined, 'prism').indexes[0], before, after)]
    const [box, ...others] = paint(view).layers.changed_item_bboxes(find(view, 'R1-ref'))
    expect([others.length, box.x <= 20 && box.x2 >= 20, box.y <= 10 && box.y2 >= 10]).toEqual([0, true, true])
  })

  it('selected, lights the item alone, in place, a hidden text its part', () => {
    const { painter, layers } = paint(COMPOSITE)
    const lit = (id) => {
      painter.paint_diff_selection([{ item: find(COMPOSITE, id), status: 'modified' }])
      return points(layers.selection_fg)
    }
    const text = lit('R1-ref')
    expect(text.length).toBeGreaterThan(0)
    expect(text.filter(([x, y]) => x < 15 || x > 19 || y < 7 || y > 13)).toEqual([])
    // the pad's corner and an end of the line, turned with the part
    expect(lit('R3-ref')).toEqual(expect.arrayContaining([[59.5, 10.5], [61, 11]]))
  })
})

describe('a changed zone', () => {
  const contours = ':In1.Cu:ZoneOutlines'
  const closed = (x) => [...outlineTo(x), outlineTo(x)[0]]

  it('is drawn by the contour of its outline in the status colour, over a lighter fill', () => {
    const { layers } = paint(COMPOSITE)
    const [contour, ...others] = shapes(layers.by_name(contours))
    expect(others).toEqual([])
    expect(points(layers.by_name(contours))).toEqual(closed(70))
    const fills = shapes(layers.by_name(':In1.Cu:Zones')).filter((fill) => isColour(fill.color, 'modified'))
    expect(fills.map((fill) => fill.points.length)).toEqual([3, 3])
    expect(isColour(contour.color, 'modified')).toBe(true)
    expect(fills.every((fill) => fill.color.a < contour.color.a / 2)).toBe(true)
  })

  it('without a fill, a rule area, is drawn and selected by its contour', () => {
    const { painter, layers } = paint(COMPOSITE)
    const layer = layers.by_name(':F.Cu:ZoneOutlines')
    expect([points(layer), isColour(shapes(layer)[0].color, 'added')]).toEqual([closed(30), true])
    painter.paint_diff_selection([{ item: find(COMPOSITE, 'rule'), status: 'added' }])
    expect(points(layers.selection_fg)).toEqual(closed(30))
  })

  it('keeps its contour at full strength at any opacity of the zones but none, and goes with its layer', () => {
    const { layers } = paint(COMPOSITE)
    const seen = (opacity) => {
      for (const layer of layers.zone_layers()) layer.opacity = opacity
      return [layers.by_name(contours).visible, layers.by_name(contours).opacity]
    }
    const [visible, full] = [layers.by_name(contours).visible, layers.by_name(contours).opacity]
    expect([visible, seen(0.2), seen(0)[0], seen(1)]).toEqual([true, [true, full], false, [true, full]])
    layers.by_name('In1.Cu').visible = false
    expect(layers.by_name(contours).visible).toBe(false)
  })

  it('has no contour on a board that is not compared', () => {
    expect(paint([AFTER]).layers.by_name(contours).items).toEqual([])
  })
})

it('the outline of the board is drawn in the colour of what became of it, and in its own while it is as it was', () => {
  const edge = (uuid, x) => `(gr_line (start ${x} 0) (end ${x} 50) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts") (uuid "${uuid}"))`
  const [before, after] = [board(edge('same', 0), edge('moved', 20), edge('old', 30)), board(edge('same', 0), edge('moved', 25), edge('new', 40))]
  const diff = { documents: [{ path: 'b.kicad_pcb', docType: 'pcb', changes: [
    change('modified', 'moved', 'PCB_SHAPE'), change('removed', 'old', 'PCB_SHAPE'), change('added', 'new', 'PCB_SHAPE')] }] }
  const view = [after, build_diff_presentation(prepareComparisonDocuments(diff, undefined, 'prism').indexes[0], before, after)]
  const layer = paint(view).layers.by_name('Edge.Cuts')
  const colours = Object.fromEntries(shapes(layer).map((line) => [line.points[0].x,
    ['modified', 'removed', 'added'].find((status) => isColour(line.color, status)) ?? line.color.to_css() === layer.color.to_css()]))
  expect(colours).toEqual({ 0: true, 25: 'modified', 30: 'removed', 40: 'added' })
})

it('a designator is drawn on the silkscreen it is on', () => {
  const layer = paint([AFTER]).layers.by_name(':F.SilkS:fp_ref')
  expect(layer.items.map((part) => part.uuid)).toEqual(['R1', 'R2', 'R3', 'R4'])
  expect(shapes(layer).length).toBeGreaterThan(0)
})

it('a changed pin of a schematic symbol colours the symbol', () => {
  const sheet = new KicadSch('s.kicad_sch', new SchematicParser().parse('(kicad_sch (version 20250610) (generator "eeschema") (paper "A4")'
    + ' (lib_symbols (symbol "D:R" (symbol "R_1_1" (pin passive line (at -5 0 0) (length 3) (name "~") (number "1")))))'
    + ' (symbol (lib_id "D:R") (at 50 50 0) (unit 1) (uuid "s1") (pin "1" (uuid "s1-pin"))))'))
  const diff = { documents: [{ path: 's.kicad_sch', docType: 'sch', changes: [change('modified', 's1-pin', 'SCH_PIN')] }] }
  const [index] = prepareComparisonDocuments(diff, undefined, 'prism').indexes
  const symbol = [...sheet.symbols.values()][0]
  for (const view of [build_diff_presentation(index, sheet, sheet), build_diff_side_presentation(index, sheet, 'comparison')]) {
    expect(view.statusByItem.get(symbol)).toBe('modified')
  }
})
