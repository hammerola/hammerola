// What differs between two revisions of a KiCad board or schematic
// (kicaddiff.js): the changes handed to the viewer and the rows the reader goes
// through, off the texts of small files written here.

import { describe, expect, it } from 'vitest'

import { emptied, kicadDiff } from '../src/kicaddiff.js'

// -- a board -------------------------------------------------------------------

const PCB = 'hw/amp.kicad_pcb'
const board = (...items) => `(kicad_pcb (version 20241229) (generator "pcbnew") (paper "A4") ${items.join('\n')})`

const pad = (number, turn, net) => `(pad "${number}" smd rect (at ${number === '1' ? -0.5 : 0.5} 0 ${turn}) (size 0.5 0.6)
  (layers "F.Cu" "F.Mask") ${net ? `(net "${net}")` : ''} (uuid "pad-${number}"))`
const part = ({
  // where the designator stands on the part, and whether it is hidden
  refAt = '0 -1', hide = 'no',
  uuid = 'r1', ref = 'R1', value = '10k', lib = 'Resistor_SMD:R_0402', at = '10 20', layer = 'F.Cu',
  nets = ['GND', '+5V'], more = '',
  // KiCad writes the turn of a footprint into the texts and the pads of it too.
  turn = at.split(' ')[2] || 0,
} = {}) => `(footprint "${lib}" (layer "${layer}") (uuid "${uuid}") (at ${at})
  (property "Reference" "${ref}" (at ${refAt} ${turn}) (layer "F.SilkS") (hide ${hide}) (uuid "${uuid}-ref"))
  (property "Value" "${value}" (at 0 1 ${turn}) (layer "F.Fab") (uuid "${uuid}-val"))
  (path "/abc") (sheetname "/") (sheetfile "amp.kicad_sch") (attr smd)
  (fp_line (start -1 -1) (end 1 -1) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "${uuid}-line"))
  ${pad('1', turn, nets[0])} ${pad('2', turn, nets[1])} ${more})`
const track = (uuid, net = 'GND', x = 1) => `(segment (start 0 0) (end ${x} 0) (width 0.2) (layer "F.Cu") (net "${net}") (uuid "${uuid}"))`
const via = (uuid, net = 'GND') => `(via (at 3 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "${net}") (uuid "${uuid}"))`
const zone = ({ uuid = 'z1', net = 'GND', corner = 9, fill = '1 1', clearance = '0.2' } = {}) => `(zone (net "${net}") (layer "F.Cu")
  (uuid "${uuid}") (hatch edge 0.5) (connect_pads (clearance ${clearance})) (fill yes (thermal_gap 0.5))
  (polygon (pts (xy 0 0) (xy ${corner} 0) (xy 9 9))) (filled_polygon (layer "F.Cu") (pts (xy ${fill}))))`
const text = (uuid, said, at = '5 5') => `(gr_text "${said}" (at ${at} 0) (layer "F.SilkS") (uuid "${uuid}"))`
const edge = (uuid, x = 50) => `(gr_line (start 0 0) (end ${x} 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts") (uuid "${uuid}"))`

const pcb = (before, after) => kicadDiff('pcb', PCB, before && { [PCB]: before }, after && { [PCB]: after })
/** The rows of a comparison, `title: name status — detail` each. */
const rows = ({ sections }) => sections.flatMap(({ title, rows: own }) => own.map(
  ({ name, status, detail }) => `${title}: ${name} ${status}${detail ? ` — ${detail}` : ''}`))
/** The changes the viewer is handed, by file, each by the uuid at the end of its id. */
const kinds = ({ documents }) => documents.map(({ path, changes }) => [path,
  changes.map(({ id, kind }) => `${id.split('/').at(-1)} ${kind}`)])

/** What the comparison says of a board whose one part is another in `after`. */
const partRow = (after, before = {}) => rows(pcb(board(part(before)), board(part(after))))

describe('two revisions of a board', () => {
  it('matches an item by its uuid and tells the viewer and the reader what became of it', () => {
    const diff = pcb(
      board(part(), part({ uuid: 'c1', ref: 'C1', value: '100n' }), track('t1'), via('v1', '+5V')),
      board(part({ at: '13 24' }), part({ uuid: 'u1', ref: 'U1', value: 'NE555' }), track('t1', 'GND', 2), track('t2')))
    expect(rows(diff)).toEqual([
      'PARTS: C1 removed — 100n', 'PARTS: R1 changed — moved 5.00 mm', 'PARTS: U1 added — NE555',
      'NETS: +5V removed — −1 via', 'NETS: GND changed — +1 track, 1 changed'])
    expect(diff.summary).toBe('3 parts · +1 track, 1 changed · −1 via')
    expect(kinds(diff)).toEqual([[PCB, [
      'r1 modified', 't1 modified', 't2 added', 'c1 removed', 'v1 removed', 'u1 added']]])
    expect(diff.documents[0].docType).toBe('pcb')
    // What the viewer tells a part by, and routing.
    expect(diff.documents[0].changes.map(({ typeName, refdes }) => [typeName, refdes])).toEqual([
      ['FOOTPRINT', 'R1'], ['PCB_TRACK', undefined], ['PCB_TRACK', undefined], ['FOOTPRINT', 'C1'],
      ['PCB_VIA', undefined], ['FOOTPRINT', 'U1']])
    // A row asks the viewer for every change under its name.
    const [, nets] = diff.sections
    expect(nets.rows.find((row) => row.name === 'GND').ids).toEqual([`${PCB}/t1`, `${PCB}/t2`])
  })

  it('finds an item drawn again under another uuid: the same is unchanged, one alone under its name is changed', () => {
    const before = board(part(), track('t1'), text('a', 'rev A'))
    expect(pcb(before, board(part({ uuid: 'new' }), track('t9'), text('b', 'rev A'))).sections).toEqual([])
    const diff = pcb(before, board(part({ uuid: 'new', value: '22k' }), track('t1'), text('b', 'rev A', '5 7')))
    expect(rows(diff)).toEqual(['PARTS: R1 changed — 10k → 22k', 'DRAWINGS: rev A changed — moved 2.00 mm'])
    // To the viewer the two are one gone and one come, both under the row.
    expect(kinds(diff)).toEqual([[PCB, ['r1 removed', 'new added', 'a removed', 'b added']]])
    expect(diff.sections[0].rows[0].ids).toEqual([`${PCB}/r1`, `${PCB}/new`])
  })

  it('says nothing of what KiCad writes by itself, nor of another spelling of the same', () => {
    const before = board(part(), zone(), track('t1'))
    const identical = { documents: [{ path: PCB, docType: 'pcb', changes: [] }], sections: [],
                        summary: 'identical — the same parts, tracks, zones and drawings' }
    expect(pcb(before, before)).toEqual(identical)
    const resaved = before.replace('(path "/abc") (sheetname "/") (sheetfile "amp.kicad_sch")',
      '(path "/other") (sheetname "/Amp/") (sheetfile "other.kicad_sch")')
      .replace('"r1-line"', '"another"').replace('(xy 1 1)', '(xy 2 2)')
      .replace('(at 10 20)', '(at 10.0 20.000000 0)').replace('(end 1 0)', '(end 1.0000000004 0)')
      .replace('(attr smd)', '(attr smd) (locked no) (descr "another library text")')
    expect(resaved).not.toBe(before)
    expect(pcb(before, resaved)).toEqual(identical)
    // A double lying exactly on a track, which a save sweeps up.
    expect(pcb(board(part(), zone(), track('t1'), track('t0')), before)).toEqual(identical)
  })

  it('says nothing of what a zone fill and a font of the system leave in an item', () => {
    const joined = (layers) => `(via (at 3 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (zone_layer_connections ${layers}) (net "GND") (uuid "v1"))`
    expect(rows(pcb(board(joined('"In1.Cu"')), board(joined('"In1.Cu" "In2.Cu"'))))).toEqual([])
    const drawn = (x) => text('s1', 'REV 2', `${x} 5`).replace(' (uuid', ` (render_cache "REV 2" 0 (polygon (pts (xy ${x} 5)))) (uuid`)
    expect(rows(pcb(board(drawn(5)), board(drawn(9))))).toEqual(['DRAWINGS: REV 2 changed — moved 4.00 mm'])
  })

  it('takes an id of zeros for none', () => {
    const [one, two] = [3, 9].map((corner) => zone({ uuid: '0', corner }))
    const diff = pcb(board(one, two), board(two))
    expect(rows(diff)).toEqual(['ZONES: GND changed — −1 zone'])
  })

  it('reads an old file, its nets by number, as the same board written by name', () => {
    const old = (numbers) => board(...['GND', '+5V'].map((net, at) => `(net ${numbers[at]} "${net}")`),
      `(module "Resistor_SMD:R_0402" (layer F.Cu) (tstamp r1) (at 10 20)
        (fp_text reference R1 (at 0 -1) (layer F.SilkS)) (fp_text value 10k (at 0 1) (layer F.Fab))
        (pad 1 smd rect (at -0.5 0) (size 0.5 0.6) (layers F.Cu F.Mask) (net ${numbers[0]} "GND")))`,
      `(segment (start 0 0) (end 1 0) (width 0.2) (layer F.Cu) (net ${numbers[1]}) (tstamp t1))`)
    expect(pcb(old([1, 2]), old([7, 4])).sections).toEqual([])
    expect(rows(pcb(old([1, 2]), board(part({ uuid: 'r1' }), track('t1'))))).toContain('NETS: GND changed — 1 track changed')
  })

  it('says what changed on a part in an engineer\'s words', () => {
    expect(partRow({ value: '4k7', nets: ['GND', '+3V3'] })).toEqual(['PARTS: R1 changed — 10k → 4k7, pad 2 +5V → +3V3'])
    expect(partRow({ nets: ['', 'unconnected-(R1-Pad2)'] })).toEqual(['PARTS: R1 changed — pad 1 GND → —, pad 2 +5V → —'])
    expect(partRow({ at: '10.001 20 90' })).toEqual(['PARTS: R1 changed — moved under 0.01 mm, rotated 90°'])
    expect(partRow({ layer: 'B.Cu', at: '10 20 180' })).toEqual(['PARTS: R1 changed — flipped to the back'])
    // Another footprint is one thing to say, not its pads and lines as well.
    expect(partRow({ lib: 'Resistor_SMD:R_0603', more: '(fp_circle (center 0 0) (end 1 0) (layer "F.Fab"))' }))
      .toEqual(['PARTS: R1 changed — R_0402 → R_0603'])
    expect(partRow({ more: '(attr dnp) (property "MPN" "RC0402" (at 0 0) (hide yes))' }))
      .toEqual(['PARTS: R1 changed — not fitted, MPN RC0402 added'])
    // A part under another designator keeps its uuid, and its row the new name.
    expect(partRow({ ref: 'R2' })[0]).toMatch(/^PARTS: R2 changed — was R1/)
  })

  it('keeps a part whose own texts and lines alone changed out of the parts, each of them a change of its own', () => {
    const circle = '(fp_circle (center 0 0) (end 1 0) (layer "F.Fab") (uuid "circle"))'
    const others = (over = {}) => [part({ uuid: 'c1', ref: 'C1', ...over }), part({ uuid: 'c2', ref: 'C2', refAt: '0 3' })]
    const diff = pcb(board(part(), ...others(), part({ uuid: 'c3', ref: 'C3' })),
      board(part({ refAt: '0 2', more: circle }), ...others({ hide: 'yes' }), part({ uuid: 'c3', ref: 'C3', at: '10 21', refAt: '0 5' })))
    expect(rows(diff)).toEqual(['PARTS: C3 changed — moved 1.00 mm',
      'TEXTS OF PARTS: C1 changed — designator text hidden', 'TEXTS OF PARTS: R1 changed — drawing, designator text'])
    expect(diff.summary).toBe('1 part · texts of 2 parts')
    // the text and the line themselves; of the part that moved, the footprint
    expect(new Set(kinds(diff)[0][1])).toEqual(new Set(['r1-ref modified', 'circle added', 'c1-ref removed', 'c3 modified']))
    expect(diff.sections[1].rows[1].ids).toEqual([`${PCB}/r1-ref`, `${PCB}/circle`])
  })

  it('says nothing of a designator that only followed its part', () => {
    expect(partRow({ at: '30 40 90' })).toEqual(['PARTS: R1 changed — moved 28.28 mm, rotated 90°'])
    expect(partRow({ layer: 'B.Cu' })).toEqual(['PARTS: R1 changed — flipped to the back'])
  })

  it('lights the footprint for a text in a file too old to give its texts uuids', () => {
    const old = (at) => board(part().replaceAll(/\(uuid "r1-[a-z]*"\)/g, '').replace('(at 0 -1 0)', `(at ${at} 0)`))
    const diff = pcb(old('0 -1'), old('0 4'))
    expect(rows(diff)).toEqual(['TEXTS OF PARTS: R1 changed — designator text'])
    expect(kinds(diff)).toEqual([[PCB, ['r1 modified']]])
  })

  it('says a few changes of one kind one by one and more as their number', () => {
    const fields = (count, value) => Array.from({ length: count },
      (_, at) => `(property "F${at + 1}" "${value}" (at 0 0) (hide yes))`).join(' ')
    expect(partRow({ more: fields(2, 'b') }, { more: fields(2, 'a') })).toEqual(['PARTS: R1 changed — F1 a → b, F2 a → b'])
    expect(partRow({ more: fields(9, 'b') }, { more: fields(9, 'a') })).toEqual(['PARTS: R1 changed — 9 fields'])
  })

  it('has a zone under its net and its layer, and the outline over the drawings', () => {
    const diff = pcb(board(zone(), edge('e1'), text('a', 'PROG')),
      board(zone({ corner: 12, clearance: '0.3' }), zone({ uuid: 'z2', net: '+5V' }), edge('e1', 60), text('b', 'USB')))
    expect(rows(diff)).toEqual([
      'ZONES: +5V added — F.Cu', 'ZONES: GND changed — outline, settings',
      'DRAWINGS: Board outline changed — 1 line changed', 'DRAWINGS: PROG removed — F.SilkS', 'DRAWINGS: USB added — F.SilkS'])
    expect(diff.summary).toBe('2 zones · 3 drawings')
  })

  it('orders the rows as an engineer counts: R2 before R10', () => {
    const all = ['R10', 'R2', 'C1'].map((ref) => part({ uuid: ref, ref }))
    expect(pcb(board(), board(...all)).sections[0].rows.map((row) => row.name)).toEqual(['C1', 'R2', 'R10'])
  })
})

describe('a document one of the two does not have', () => {
  const whole = board(part(), track('t1'), edge('e1'))

  it('has everything in it added, or removed', () => {
    const come = kicadDiff('pcb', PCB, {}, { [PCB]: whole })
    expect(rows(come)).toEqual(['PARTS: R1 added — 10k', 'NETS: GND added — +1 track', 'DRAWINGS: Board outline added — +1 line'])
    const gone = kicadDiff('pcb', PCB, { [PCB]: whole }, {})
    expect(new Set(gone.sections.flatMap((one) => one.rows.map((row) => row.status)))).toEqual(new Set(['removed']))
  })

  it('is drawn from the other\'s text with nothing on it but the outline a board is fitted by', () => {
    const empty = emptied(whole)
    expect(empty).toContain('(generator "pcbnew") (paper "A4")')
    expect(empty).toContain('"e1"')
    expect(rows(pcb(empty, whole))).toEqual(['PARTS: R1 added — 10k', 'NETS: GND added — +1 track'])
  })
})

// -- a schematic ---------------------------------------------------------------

const SCH = 'hw/amp.kicad_sch'
const INPUT = 'hw/input.kicad_sch'
const library = (x = 1) => `(lib_symbols (symbol "Device:R" (in_bom yes) (on_board yes)
  (property "Description" "a resistor" (at 0 0 0)) (symbol "R_0_1" (rectangle (start -1 -2) (end ${x} 2)))))`
const sheet = (...items) => `(kicad_sch (version 20250114) (generator "eeschema") (uuid "page") (paper "A4") ${items.join('\n')})`
const symbol = ({ refAt = [2, 0], uuid = 's1', ref = 'R1', value = '10k', at = '50 50 0', footprint = 'Resistor_SMD:R_0402', lib = 'Device:R', more = '' } = {}) => {
  // The texts of a symbol are written where they stand on the sheet.
  const beside = (dx, dy) => `(at ${Number(at.split(' ')[0]) + dx} ${Number(at.split(' ')[1]) + dy} 0)`
  return `(symbol (lib_id "${lib}") (at ${at}) (unit 1) (uuid "${uuid}") ${more}
    (property "Reference" "${ref}" ${beside(...refAt)}) (property "Value" "${value}" ${beside(2, 2)})
    (property "Footprint" "${footprint}" ${beside(0, 0)} (hide yes))
    (pin "1" (uuid "${uuid}-1")) (instances (project "amp" (path "/page" (reference "${ref}") (unit 1)))))`
}
const wire = (uuid, x = 10) => `(wire (pts (xy 0 0) (xy ${x} 0)) (stroke (width 0) (type default)) (uuid "${uuid}"))`
const label = (uuid, name, at = '5 0 0') => `(label "${name}" (at ${at}) (effects (font (size 1.27 1.27))) (uuid "${uuid}"))`
const child = (uuid, name, file) => `(sheet (at 80 80) (size 20 10) (uuid "${uuid}")
  (property "Sheetname" "${name}" (at 80 79 0)) (property "Sheetfile" "${file}" (at 80 91 0)))`

const sch = (before, after) => kicadDiff('sch', SCH, before, after)

describe('two revisions of a schematic', () => {
  it('lists the parts of every sheet, then each sheet\'s wires, labels and texts', () => {
    const diff = sch(
      { [SCH]: sheet(library(), symbol(), wire('w1'), label('l1', 'MCLK')), [INPUT]: sheet(library(), wire('w5')) },
      { [SCH]: sheet(library(), symbol({ at: '60 50 90' }), wire('w1', 12), wire('w2', 7), label('l1', 'BCLK'),
        '(text "note" (at 1 1 0) (uuid "n1"))'),
      [INPUT]: sheet(library(), symbol({ uuid: 's2', ref: 'R2', value: '1k' })) })
    expect(rows(diff)).toEqual([
      'PARTS: R1 changed — moved 10.00 mm, rotated 90°', 'PARTS: R2 added — 1k',
      'SHEET amp: Wires changed — +1 wire, 1 changed', 'SHEET amp: note added',
      'SHEET amp: BCLK changed — was MCLK', 'SHEET input: Wires removed — −1 wire'])
    expect(diff.summary).toBe('2 parts · +1 −1 wires, 1 changed · 1 label changed')
    // A file of the schematic each, with its own changes.
    expect(kinds(diff)).toEqual([
      [SCH, ['s1 modified', 'w1 modified', 'w2 added', 'l1 modified', 'n1 added']], [INPUT, ['w5 removed', 's2 added']]])
  })

  it('has what went to another sheet gone from its file and come to the other, under an id each', () => {
    // A sheet merged into another keeps the uuids of what was on it.
    const diff = sch(
      { [SCH]: sheet(library()), [INPUT]: sheet(library(), symbol(), wire('w1')) },
      { [SCH]: sheet(library(), symbol({ at: '90 50 0' }), wire('w1')), [INPUT]: sheet(library()) })
    expect(rows(diff)).toEqual(['PARTS: R1 changed — sheet input → amp', 'SHEET amp: Wires added — +1 wire',
      'SHEET input: Wires removed — −1 wire'])
    expect(kinds(diff)).toEqual([[SCH, ['s1 added', 'w1 added']], [INPUT, ['s1 removed', 'w1 removed']]])
    expect(diff.sections.map((one) => one.rows[0].ids)).toEqual([
      [`${INPUT}/s1`, `${SCH}/s1`], [`${SCH}/w1`], [`${INPUT}/w1`]])
  })

  it('takes a symbol whose library drawing changed for changed, and not one whose library only says more', () => {
    const before = { [SCH]: sheet(library(), symbol()) }
    expect(rows(sch(before, { [SCH]: sheet(library(3), symbol()) }))).toEqual(['PARTS: R1 changed — drawing'])
    expect(sch(before, { [SCH]: sheet(library().replace('a resistor', 'resistor, IEC'), symbol()) }))
      .toEqual({ documents: [{ path: SCH, docType: 'sch', changes: [] }], sections: [],
                 summary: 'identical — the same parts, wires, labels and texts' })
  })

  it('keeps a symbol whose fields alone were put elsewhere out of the parts, the change the symbol\'s', () => {
    const two = (over) => ({ [SCH]: sheet(library(), symbol(over), symbol({ uuid: 's2', ref: 'R2', ...over, at: over.at || '50 50 0' })) })
    expect(sch(two({}), two({ at: '70 50 0' })).sections.map((one) => one.title)).toEqual(['PARTS'])
    const diff = sch(two({}), { [SCH]: sheet(library(), symbol({ refAt: [2, 9] }), symbol({ uuid: 's2', ref: 'R2', value: '1k', refAt: [0, 7] })) })
    expect(rows(diff)).toEqual(['PARTS: R2 changed — 10k → 1k', 'TEXTS OF PARTS: R1 changed — designator text'])
    expect(diff.summary).toBe('1 part · texts of 1 part')
    expect(new Set(kinds(diff)[0][1])).toEqual(new Set(['s1 modified', 's2 modified']))
  })

  it('says nothing of where a hidden field stands, however the file hides it', () => {
    const hiding = (how, x) => ({ [SCH]: sheet(library(), symbol().replace('(at 50 50 0) (hide yes)', `(at ${x} 50 0) ${how}`)) })
    for (const how of ['(hide yes)', '(effects (font (size 1 1)) (hide yes))', '(effects (font (size 1 1)) hide)']) {
      expect(rows(sch(hiding(how, 50), hiding(how, 70)))).toEqual([])
    }
    expect(rows(sch(hiding('(effects (hide no))', 50), hiding('(effects (hide no))', 70)))).toEqual(['TEXTS OF PARTS: R1 changed — field texts'])
  })

  it('reads a symbol by what it is: its footprint by name, a power symbol under its net on its sheet', () => {
    const power = (uuid, ref, value) => symbol({ uuid, ref, value, lib: 'power:GND', footprint: '' })
    const diff = sch({ [SCH]: sheet(library(), symbol(), power('p1', '#PWR01', 'GND')) },
      { [SCH]: sheet(library(), symbol({ footprint: 'Resistor_SMD:R_0603', more: '(dnp yes)' }),
        power('p1', '#PWR07', 'GND'), power('p2', '#PWR08', '+5V')) })
    expect(rows(diff)).toEqual([
      'PARTS: R1 changed — R_0402 → R_0603, not fitted', 'SHEET amp: +5V added — power symbol'])
  })

  it('names a sheet added on the sheet that holds it, and what is on it as added', () => {
    const diff = sch({ [SCH]: sheet() }, { [SCH]: sheet(child('c1', 'Input', 'input.kicad_sch')), [INPUT]: sheet(wire('w1')) })
    expect(rows(diff)).toEqual(['SHEET amp: Input added — sheet', 'SHEET input: Wires added — +1 wire'])
    expect(diff.summary).toBe('+1 wire · +1 sheet')
  })
})
