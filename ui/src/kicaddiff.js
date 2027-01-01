// What differs between two revisions of one KiCad document, a board or a
// schematic with all its sheets: read from the texts of its files alone
// (sexpr.js), for the comparison KicadCompare.jsx draws. One pass over the
// items answers twice: the changes the viewer colours (`documents`, its `diff`)
// and the rows the reader goes through (`sections`, `summary`).
//
// AN ITEM is a top-level list of a file: a footprint, a track, a via, a zone,
// a symbol, a wire, a label, a drawing. It is matched with the other revision
// by its `uuid` (`tstamp` in old files), then, where that is gone, by its
// content, so an item drawn again exactly as it was is unchanged; then one
// whose row has a single such item in each revision — a part placed anew under
// its designator, a text put elsewhere — is that one changed.
//
// ITS CONTENT is what it draws and connects, as `facets`, a flat map of texts;
// two items are the same where every facet is. Not in it:
//   * what KiCad works out by itself: a zone's fill, the layers a pad or a via
//     is joined to zones on, the outlines of a text in a font of the system's;
//   * what names an item to KiCad and nothing to a reader: uuids, a symbol's
//     `instances`, a footprint's `path`, `sheetname` and `sheetfile`, the
//     number of a power symbol, the pin's name and type a pad repeats;
//   * the spelling: numbers, the net numbers of old files, a flag written out
//     at its default, which one version of KiCad writes and another leaves out;
//   * where a hidden text stands, and the texts of a library (`descr`, `tags`).
// A child of a footprint or a symbol is read relative to it, so one that only
// moved or turned says nothing else. A symbol is drawn from the sheet's own copy
// of its library (`lib_symbols`), so a change there is the symbol's.
//
// Groups and tuning patterns are lists of other items' uuids: those items are
// compared, they are not. Neither are the board's setup, the page and its
// title block: the document has no place to show them at.
//
// A ROW is everything that happened under one name — a designator, a net, a
// zone, a text, the wires of a sheet — in an engineer's words, which each
// facet has (`words`). It is added or removed where the other revision has
// nothing of that name, else changed.
//
// A PART WHOSE OWN TEXTS AND LINES ALONE CHANGED is not among the parts: a
// designator nudged off a via would drown the parts that moved. It has a row in
// a section of its own (`TEXTS`), and on a board its changes are those texts'
// and lines', not the footprint's. A part that changed otherwise too is one
// change, and its row says nothing of its texts.

import { compareNatural } from './kicadbom.js';
import { sheetName } from './kicadpages.js';
import { property } from './kicadsheets.js';
import { children, head, parseSexpr, valueOf } from './sexpr.js';

// -- the spelling ------------------------------------------------------------

const NUMBER = /^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?$/i;
/** KiCad's own resolution, a nanometre in the file's millimetres. */
const tidy = (number) => Math.round(number * 1e6) / 1e6 + 0;

/** Was the atom written in quotes, and so a text even where it reads as a number? */
const quoted = (node) => node.end - node.start !== node.atom.length;

/** Lists that say nothing of an item, wherever they stand in it. */
const MUTE = new Set(['uuid', 'tstamp', 'tedit', 'filled_polygon', 'fill_segments', 'filled_areas_thickness',
  'zone_layer_connections', 'render_cache', 'instances', 'fields_autoplaced', 'pinfunction', 'pintype', 'net', 'net_name']);
/** What a list says where the file leaves it out: `no`, or what is here. */
const DEFAULTS = {
  in_bom: 'yes', on_board: 'yes', in_pos_files: 'yes', color: '0 0 0 0', width: '0', type: 'default',
};
const atDefault = (node) => node.list.length > 1
  && node.list.slice(1).map((one) => one.atom).join(' ') === (DEFAULTS[head(node)] || 'no');

/** A node as one text, the same for two nodes that mean the same: one that holds
 *  lists in the order they are named in, but the points of an outline, and ''
 *  for one that says nothing. */
function spell(node) {
  if (!node.list) return JSON.stringify(!quoted(node) && NUMBER.test(node.atom) ? String(tidy(Number(node.atom))) : node.atom);
  const name = head(node);
  if (MUTE.has(name) || atDefault(node)) return '';
  const atoms = node.list.slice(1).filter((one) => !one.list).map(spell);
  const lists = node.list.filter((one) => one.list).map(spell).filter(Boolean);
  if (name !== 'pts') lists.sort();
  return node.list.length > 1 && !atoms.length && !lists.length ? '' : `(${[name, ...atoms, ...lists].join(' ')})`;
}

const spellAll = (nodes) => nodes.map(spell).sort().join('');
/** The lists of `node` that none of `names` names, spelled. */
const rest = (node, ...names) => spellAll(node.list.slice(1).filter((one) => one.list && !names.includes(head(one))));

const numbers = (node) => (node ? node.list.slice(1).map((one) => Number(one.atom)) : []);
const first = (node, name) => children(node, name)[0];
/** The item's id, '' for none: an old file gives some items one of zeros alone. */
const idOf = (node) => {
  const id = valueOf(first(node, 'uuid') || first(node, 'tstamp'));
  return /^[0-]*$/.test(id) ? '' : id;
};
const turnOf = (angle) => tidy((((angle || 0) % 360) + 360) % 360);
const point = (x, y) => `${tidy(x)} ${tidy(y)}`;

// -- the words ---------------------------------------------------------------

const NONE = '—';
const to = (before, after) => `${before || NONE} → ${after || NONE}`;
const plural = (count, noun) => `${count} ${noun}${count === 1 ? '' : 's'}`;
/** A library's item without its library: `Resistor_SMD:R_0402` → `R_0402`. */
const bare = (name) => name.slice(name.indexOf(':') + 1);

/** How far the items went that did, the farthest of several. */
function moved(ways) {
  const far = ways.map(([before, after]) => {
    const [[x1, y1], [x2, y2]] = [before, after].map((at) => at.split(' ').map(Number));
    return Math.hypot(x2 - x1, y2 - y1);
  });
  const most = Math.max(...far);
  if (most < 0.005) return 'moved under 0.01 mm';
  return `moved ${Math.min(...far) < most - 0.005 ? 'up to ' : ''}${most.toFixed(2)} mm`;
}

function rotated(before, after) {
  const by = turnOf(Number(after) - Number(before));
  return `rotated ${Math.min(by, 360 - by)}°`;
}

/** The longest field shown with its values: a part number, not a description. */
const FIELD_MAX = 24;
const LISTED_MAX = 3;

function fieldWords(name, before, after) {
  const short = Math.max(before.length, after.length) <= FIELD_MAX;
  if (!after) return `${name} removed`;
  if (!before) return short ? `${name} ${after} added` : `${name} added`;
  return short ? `${name} ${to(before, after)}` : `${name} changed`;
}

/** A flag's words, as it came on and as it went. */
const FLAGS = {
  dnp: ['not fitted', 'fitted'],
  locked: ['locked', 'unlocked'],
  exclude_from_bom: ['out of the BOM', 'in the BOM'],
  exclude_from_pos_files: ['out of the placement file', 'in the placement file'],
  exclude_from_sim: ['out of the simulation', 'in the simulation'],
  off_board: ['not on the board', 'on the board'],
};

/** A few changes one by one, more as their number. */
const listed = (changes, say, many) => (changes.length <= LISTED_MAX ? changes.map((change) => say(...change))
  : [`${changes.length} ${many}`]);

/** What to say of a facet that differs, in the order it is said; of a family of
 *  them (`pad:5`), of all its changes `[name, before, after]` at once. */
const WORDS = {
  value: to,
  name: (before) => `was ${before || NONE}`,
  library: (before, after) => to(bare(before), bare(after)),
  footprint: (before, after) => to(bare(before), bare(after)),
  unit: (before, after) => `unit ${to(before, after)}`,
  sheet: (before, after) => `sheet ${to(sheetName(before), sheetName(after))}`,
  side: (_, after) => `flipped to the ${after}`,
  turn: rotated,
  mirror: () => 'mirrored',
  size: () => 'resized',
  net: to,
  layer: to,
  outline: () => 'outline',
  rules: () => 'rules',
  keepouts: () => 'keep-outs',
  pad: (changes) => listed(changes, (pad, before, after) => `pad ${pad} ${to(before, after)}`, 'pads on other nets'),
  pin: (changes) => listed(changes, (pin, _, after) => `pin ${pin} ${after ? 'added' : 'removed'}`, 'pins'),
  pads: () => 'pads',
  model: () => '3D model',
  drawing: () => 'drawing',
  flag: (changes) => changes.map(([flag, , after]) => FLAGS[flag][after ? 0 : 1]),
  field: (changes) => listed(changes, (name, before, after) => fieldWords(name, before || '', after || ''), 'fields'),
  text: (changes) => [...new Set(changes.map(([name, before, after]) => `${name === 'Reference' ? 'designator text' : 'field texts'}${
    !before ? ' shown' : !after ? ' hidden' : ''}`))],
  style: () => 'style',
  settings: () => 'settings',
};
const FAMILIES = new Set(['pad', 'pin', 'flag', 'field', 'text']);

/** The facets two items do not share. */
function differing(before, after) {
  const names = new Set([...Object.keys(before), ...Object.keys(after)]);
  const mute = new Set();
  // Another footprint or symbol is drawn otherwise all over.
  if (before.library !== after.library) ['pads', 'drawing', 'model', 'keepouts'].forEach((name) => mute.add(name));
  // A footprint on the other side of the board is its own mirror image.
  if (before.side !== after.side) ['turn', 'pads', 'drawing', 'model', 'text:'].forEach((name) => mute.add(name));
  // How far apart two places on two sheets are is no distance.
  if (before.sheet !== after.sheet) mute.add('at');
  // Its keep-outs are written where they lie on the board, not on it.
  if (before.at !== after.at || before.turn !== after.turn) mute.add('keepouts');
  // A symbol's texts do not turn with it: KiCad puts them round it anew.
  if (before.mirror !== undefined && (before.turn !== after.turn || before.mirror !== after.mirror)) mute.add('text:');
  return [...names].filter((name) => before[name] !== after[name]
    && !mute.has(name.slice(0, name.indexOf(':') + 1) || name));
}

/** What to say of the facets `before` and `after` do not share, but where they
 *  stand and, of a part that is more than its texts (`isPart`), those. */
function wordsOf(before, after, isPart) {
  const said = differing(before, after).map((name) => {
    const cut = name.indexOf(':');
    return cut < 0 ? [name] : [name.slice(0, cut), name.slice(cut + 1), before[name], after[name]];
  }).filter(([facet]) => !isPart || facet !== 'text');
  return Object.keys(WORDS).flatMap((facet) => {
    const changes = said.filter(([name]) => name === facet);
    if (!changes.length) return [];
    if (!FAMILIES.has(facet)) return [WORDS[facet](before[facet], after[facet])];
    return WORDS[facet](changes.map(([, ...change]) => change).sort((a, b) => compareNatural(a[0], b[0])));
  });
}

/** What to say of `pairs`, the items of one row in both revisions. */
function wordsFor(pairs, isPart) {
  const ways = pairs.filter(([one, other]) => differing(one.facets, other.facets).includes('at'))
    .map(([one, other]) => [one.facets.at, other.facets.at]);
  return [...(ways.length ? [moved(ways)] : []),
    ...new Set(pairs.flatMap(([one, other]) => wordsOf(one.facets, other.facets, isPart)))];
}

// -- the items ---------------------------------------------------------------

/** The section of the parts, and that of those whose texts alone changed. */
const PARTS = 'PARTS';
const TEXTS = 'TEXTS OF PARTS';

/** `[x y turn]` of `node` at home at `x0`,`y0`, turned `turn0`. */
function placed(node, x0 = 0, y0 = 0, turn0 = 0) {
  const [x = 0, y = 0, turn = 0] = numbers(first(node, 'at'));
  return [tidy(x - x0), tidy(y - y0), turnOf(turn - turn0)].join(' ');
}

/** A text says it is hidden by itself or, in older files, in its `effects`. */
const isHidden = (node) => [node, ...children(node, 'effects')].some((one) => one.list.some((each) => each.atom === 'hide')
  || children(one, 'hide').some((each) => valueOf(each) !== 'no'));

/** Fields read on their own, a part's and a sheet's, and the one the generator
 *  of KiCad's library signs. */
const NOT_FIELDS = ['Reference', 'Value', 'Sheetname', 'Sheet name', 'KiLib_Generator'];

/** What a part's fields say (`field:`) and how each stands on it (`text:`). A
 *  hidden one stands nowhere. */
function fields(node, place) {
  const facets = {};
  for (const one of children(node, 'property')) {
    const name = valueOf(one);
    const value = one.list[2] ? one.list[2].atom : '';
    if (!NOT_FIELDS.includes(name) && value) facets[`field:${name}`] = value;
    if (!isHidden(one)) facets[`text:${name}`] = `${place(one)} ${rest(one, 'at')}`;
  }
  return facets;
}

const flagged = (names) => Object.fromEntries(names.map((name) => [`flag:${name}`, 'yes']));

/** The net a pad, a track or a zone is on, by its name; '' for none. An old file
 *  numbers its nets and names them once. */
function netOf(node, nets) {
  const net = first(node, 'net');
  if (!net) return '';
  const own = net.list[2] || (quoted(net.list[1]) ? net.list[1] : null);
  const name = own ? own.atom : nets.get(net.list[1].atom) || '';
  // KiCad's own name for a pad nothing is joined to.
  return name.startsWith('unconnected-(') ? '' : name;
}

/** The lines and the texts of a footprint's own. */
const drawnOn = (node) => node.list.filter((one) => one.list && head(one).startsWith('fp_'));

const oldText = (node, kind) => children(node, 'fp_text').find((one) => valueOf(one) === kind);
/** The texts and the lines to be seen on a footprint, as items of their own. */
function innerItems(node, file, place) {
  const item = (type, one) => ({
    id: idOf(one), file, type, counted: true,
    facets: { drawing: `${head(one)} ${one.list.slice(1).filter((each) => !each.list).map(spell)} ${
      first(one, 'at') ? place(one) : ''} ${rest(one, 'at')}` },
  });
  return [...children(node, 'property').map((one) => ['PCB_FIELD', one]),
    ...drawnOn(node).map((one) => [head(one) === 'fp_text' ? 'PCB_TEXT' : 'PCB_SHAPE', one])]
    .filter(([, one]) => !isHidden(one)).map((own) => item(...own));
}

/** A footprint's designator or value: a field, in old files a text. */
function named(node, name) {
  const old = oldText(node, name.toLowerCase());
  return property(node, name) || (old && old.list[2] ? old.list[2].atom : '');
}

function footprint(node, { nets, sheet: file }) {
  const [x = 0, y = 0, turn = 0] = numbers(first(node, 'at'));
  const place = (one) => placed(one, 0, 0, turn);
  const pads = new Map();
  for (const pad of children(node, 'pad')) {
    const number = valueOf(pad);
    pads.set(number, new Set([...(pads.get(number) || []), netOf(pad, nets)]));
  }
  const attributes = children(node, 'attr').flatMap((one) => one.list.slice(1).map((each) => each.atom));
  const ref = named(node, 'Reference');
  const value = named(node, 'Value');
  return {
    section: PARTS, label: ref || bare(valueOf(node)), noun: 'part', about: value, refdes: ref,
    inner: () => innerItems(node, file, place),
    facets: {
      name: ref, value, library: valueOf(node), at: point(x, y), turn: turnOf(turn),
      side: valueOf(first(node, 'layer')) === 'B.Cu' ? 'back' : 'front',
      ...Object.fromEntries([...pads].map(([number, on]) => [`pad:${number}`, [...on].sort().join(', ')])),
      pads: children(node, 'pad').map((one) => `${one.list.slice(1, 4).map(spell)} ${place(one)} ${rest(one, 'at')}`).sort().join(''),
      model: spellAll(children(node, 'model')),
      drawing: innerItems(node, file, place).filter((one) => one.type !== 'PCB_FIELD')
        .map((one) => one.facets.drawing).sort().join(''),
      keepouts: spellAll(children(node, 'zone')),
      ...flagged(Object.keys(FLAGS).filter((flag) => attributes.includes(flag) || valueOf(first(node, flag)) === 'yes')),
      ...fields(node, place),
      settings: attributes.filter((one) => !Object.hasOwn(FLAGS, one)).join(' ') + rest(node, 'at', 'layer', 'property',
        'pad', 'model', 'zone', 'attr', 'locked', 'path', 'sheetname', 'sheetfile', 'descr', 'tags', 'group', 'units',
        'embedded_files', ...drawnOn(node).map(head)),
    },
  };
}

/** Where a track or a wire runs, whichever end it was drawn from. */
const ends = (node) => ['start', 'end'].map((name) => spellAll(children(node, name))).sort().join('');
const course = (node) => [...(first(node, 'pts') || { list: [] }).list.slice(1).map(spell)].sort().join('');

const routed = (noun) => (node, { nets }) => {
  const net = netOf(node, nets);
  return {
    section: 'NETS', label: net || 'No net', noun, counted: true,
    facets: { net, course: ends(node), settings: rest(node, 'start', 'end') },
  };
};

/** The layer a board's outline is drawn on. */
const EDGE = 'Edge.Cuts';
const layersOf = (node) => ['layer', 'layers'].flatMap((name) => children(node, name))
  .flatMap((one) => one.list.slice(1).map((each) => each.atom)).join(', ');

function zone(node, { nets }) {
  const net = netOf(node, nets);
  const name = valueOf(first(node, 'name')) || '';
  const layer = layersOf(node);
  const rules = ['keepout', 'placement'].flatMap((one) => children(node, one));
  // The `yes` of a zone's `fill` says it is filled, which is KiCad's own doing.
  const fill = children(node, 'fill').flatMap((one) => one.list.slice(1).filter((each) => each.list));
  return {
    section: 'ZONES', label: name || net || (rules.length ? 'Keep-out' : 'No net'), noun: 'zone', about: layer,
    facets: {
      name, net, layer, outline: children(node, 'polygon').map(spell).join(''), rules: spellAll(rules),
      settings: rest(node, 'name', 'layer', 'layers', 'polygon', 'keepout', 'placement', 'fill') + spellAll(fill),
    },
  };
}

const oneLine = (text) => text.replace(/\s+/g, ' ').trim();

/** A text on the board or on a sheet, under what it says. */
const written = (section) => (node, file) => {
  const text = valueOf(node) || '';
  const layer = layersOf(node);
  return {
    section: section(file), label: oneLine(text) || 'Empty text', noun: 'text', about: layer, order: 1,
    facets: {
      value: text, at: point(...numbers(first(node, 'at') || first(node, 'start')).concat(0, 0)), layer,
      turn: turnOf(numbers(first(node, 'at'))[2]), style: rest(node, 'at', 'start', 'layer'),
    },
  };
};

/** The lines of a drawing, counted under the layer they are on. */
const lines = (label, noun = 'shape') => (node) => {
  const layer = layersOf(node);
  const edge = layer === EDGE;
  return {
    section: 'DRAWINGS', label: edge ? 'Board outline' : label(layer), noun: edge ? 'line' : noun, counted: true,
    order: edge ? 0 : 2, facets: { drawing: spell(node) },
  };
};

/** Parts of a symbol's library entry that it is drawn and wired by. */
const DRAWN_BY = ['symbol', 'pin_names', 'pin_numbers', 'power', 'extends'];

function symbol(node, { sheet, library }) {
  const [x = 0, y = 0, turn = 0] = numbers(first(node, 'at'));
  const mirror = valueOf(first(node, 'mirror')) || '';
  const ref = property(node, 'Reference');
  const value = property(node, 'Value');
  const own = valueOf(first(node, 'lib_id')) || '';
  const flags = ['dnp', 'exclude_from_sim', 'locked'].filter((name) => valueOf(first(node, name)) === 'yes');
  if (valueOf(first(node, 'in_bom')) === 'no') flags.push('exclude_from_bom');
  if (valueOf(first(node, 'in_pos_files')) === 'no') flags.push('exclude_from_pos_files');
  if (valueOf(first(node, 'on_board')) === 'no') flags.push('off_board');
  // A power symbol and a power flag (`#PWR`, `#FLG`) are no parts: they name a
  // net on their sheet, as a label does, under a number of KiCad's own.
  const power = ref.startsWith('#');
  const texts = fields(node, (one) => placed(one, x, y));
  if (power) delete texts['text:Reference'];
  delete texts['field:Footprint'];
  return {
    ...(power ? { section: sheet, label: value, noun: 'power symbol', order: 2, about: 'power symbol' }
      : { section: PARTS, label: ref || bare(own), noun: 'symbol', about: value, refdes: ref }),
    facets: {
      name: power ? '' : ref, value, library: own, footprint: property(node, 'Footprint'),
      unit: valueOf(first(node, 'unit')) || '1', sheet, at: point(x, y),
      // Mirrored about one axis is mirrored about the other and turned half round.
      turn: turnOf(turn + (mirror === 'x' ? 180 : 0)), mirror: mirror && 'yes',
      drawing: library.get(valueOf(first(node, 'lib_name')) || own) || '', ...texts, ...flagged(flags),
      settings: spellAll(children(node, 'pin').filter((one) => first(one, 'alternate'))),
    },
  };
}

function subsheet(node, { sheet }) {
  const [x = 0, y = 0] = numbers(first(node, 'at'));
  const name = property(node, 'Sheetname') || property(node, 'Sheet name');
  const texts = fields(node, (one) => placed(one, x, y));
  return {
    section: sheet, label: name, noun: 'sheet', about: 'sheet', order: 1,
    facets: {
      name, at: point(x, y), size: spellAll(children(node, 'size')),
      ...Object.fromEntries(children(node, 'pin').map((one) => [`pin:${valueOf(one)}`, 'yes'])), ...texts,
      style: rest(node, 'at', 'size', 'property', 'pin'),
      drawing: children(node, 'pin').map((one) => `${valueOf(one)} ${placed(one, x, y)} ${rest(one, 'at')}`).sort().join(''),
    },
  };
}

const label = (noun) => (node, { sheet }) => {
  const [x = 0, y = 0, turn = 0] = numbers(first(node, 'at'));
  const name = valueOf(node) || '';
  return {
    section: sheet, label: oneLine(name) || noun, noun, about: noun, order: 2,
    facets: {
      name, at: point(x, y), turn: turnOf(turn), style: rest(node, 'at', 'property'),
      ...fields(node, (one) => placed(one, x, y)),
    },
  };
};

/** What a sheet is wired with, counted in one row of the sheet each. */
const wiring = (name, noun) => (node, { sheet }) => ({
  section: sheet, label: name, noun, counted: true, order: 0,
  facets: { course: course(node), settings: rest(node, 'pts') },
});

const sketched = (node, { sheet }) => ({
  section: sheet, label: 'Drawing', noun: 'shape', counted: true, order: 4, facets: { drawing: spell(node) },
});

const inDrawings = () => 'DRAWINGS';
const inSheet = ({ sheet }) => sheet;
const onLayer = lines((layer) => `Drawing on ${layer}`);

/** What each top-level list of a file is: KiCad's name of the type, by which
 *  the viewer tells what is routing, and how it is read. */
const ITEMS = {
  pcb: {
    footprint: ['FOOTPRINT', footprint], module: ['FOOTPRINT', footprint],
    segment: ['PCB_TRACK', routed('track')], arc: ['PCB_ARC', routed('track')], via: ['PCB_VIA', routed('via')],
    zone: ['ZONE', zone],
    gr_text: ['PCB_TEXT', written(inDrawings)], gr_text_box: ['PCB_TEXTBOX', written(inDrawings)],
    dimension: ['PCB_DIMENSION', lines(() => 'Dimensions', 'dimension')],
    image: ['PCB_REFERENCE_IMAGE', lines(() => 'Images', 'image')],
    other: ['PCB_SHAPE', onLayer],
  },
  sch: {
    symbol: ['SCH_SYMBOL', symbol], sheet: ['SCH_SHEET', subsheet],
    wire: ['SCH_LINE', wiring('Wires', 'wire')], bus: ['SCH_LINE', wiring('Buses', 'bus line')],
    bus_entry: ['SCH_BUS_WIRE_ENTRY', wiring('Buses', 'bus entry point')],
    junction: ['SCH_JUNCTION', wiring('Junctions', 'junction')],
    no_connect: ['SCH_NO_CONNECT', wiring('No-connects', 'mark')],
    label: ['SCH_LABEL', label('label')], global_label: ['SCH_GLOBALLABEL', label('global label')],
    hierarchical_label: ['SCH_HIERLABEL', label('hierarchical label')],
    netclass_flag: ['SCH_DIRECTIVE_LABEL', label('net class flag')],
    directive_label: ['SCH_DIRECTIVE_LABEL', label('net class flag')],
    text: ['SCH_TEXT', written(inSheet)], text_box: ['SCH_TEXTBOX', written(inSheet)],
    other: ['SCH_SHAPE', sketched],
  },
};
/** Lists with a uuid of their own that draw nothing (see the head). */
const NO_ITEM = new Set(['group', 'generated']);

/** The items of one file, each `{ id, file, type, label, … , facets }`. */
function itemsOf(path, text, docType) {
  const root = parseSexpr(text);
  const nets = new Map(children(root, 'net').map((one) => [one.list[1].atom, one.list[2] ? one.list[2].atom : '']));
  const library = new Map(children(root, 'lib_symbols').flatMap((one) => children(one, 'symbol'))
    .map((one) => [valueOf(one), spellAll(DRAWN_BY.flatMap((name) => children(one, name)))]));
  const context = { nets, library, sheet: path };
  const kinds = ITEMS[docType];
  return root.list.slice(1).filter((node) => node.list).flatMap((node) => {
    const id = idOf(node);
    const name = head(node);
    if (NO_ITEM.has(name) || !(Object.hasOwn(kinds, name) || id || name.startsWith('gr_'))) return [];
    const [type, read] = Object.hasOwn(kinds, name) ? kinds[name] : kinds.other;
    return [{ id, file: path, type, order: 0, ...read(node, context) }];
  });
}

// -- the two revisions -------------------------------------------------------

/** `items` by what `keyOf` says of each, the falsy left out. */
function grouped(items, keyOf) {
  const groups = new Map();
  for (const item of items) {
    const key = keyOf(item);
    if (!key) continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}

const contentKey = (item) => JSON.stringify([item.file, item.type, Object.entries(item.facets).sort()]);
const rowKey = (item) => `${item.section}\n${item.label}`;

/** What became of the items of both sides, `[before, after]` each, one of them
 *  missing where the item was added or removed; an unchanged one is left out. */
function changesOf(before, after) {
  const pairs = [];
  const gone = new Set(before);
  const come = new Set(after);
  const unchanged = new Set();
  const pair = (one, other) => {
    gone.delete(one);
    come.delete(other);
    if (differing(one.facets, other.facets).length) pairs.push([one, other]);
    else unchanged.add(contentKey(other));
  };
  const byId = grouped(after, (item) => item.id && `${item.file} ${item.type} ${item.id}`);
  for (const item of before) {
    const [other] = byId.get(`${item.file} ${item.type} ${item.id}`) || [];
    if (other && come.has(other)) pair(item, other);
  }
  const byContent = grouped(come, contentKey);
  for (const item of gone) {
    const other = (byContent.get(contentKey(item)) || []).pop();
    if (other) pair(item, other);
  }
  const alone = (items) => new Map([...grouped(items, (item) => !item.counted && `${item.type} ${rowKey(item)}`)]
    .filter(([, same]) => same.length === 1).map(([key, [item]]) => [key, item]));
  const anew = alone(after);
  for (const [key, item] of alone(before)) if (gone.has(item) && come.has(anew.get(key))) pair(item, anew.get(key));
  // Less the doubles lying exactly on an item that stays, as KiCad sweeps up on a save.
  const only = (items) => [...items].filter((item) => !unchanged.has(contentKey(item)));
  return [...pairs, ...only(gone).map((item) => [item, null]), ...only(come).map((item) => [null, item])];
}

/** `+12 −3 tracks, 2 changed`, of one noun's counts. */
function counted(noun, [added, removed, changed]) {
  const signed = [added && `+${added}`, removed && `−${removed}`].filter(Boolean);
  const nouns = `${noun}${added + removed + (signed.length ? 0 : changed) === 1 ? '' : 's'}`;
  if (!signed.length) return `${changed} ${nouns} changed`;
  return `${signed.join(' ')} ${nouns}${changed ? `, ${changed} changed` : ''}`;
}

const tally = (changes) => [
  changes.filter(([one]) => !one).length, changes.filter(([, other]) => !other).length,
  changes.filter(([one, other]) => one && other).length];

/** What a row says beside its name: of an only one come or gone (`lone`), what it is. */
function detailOf(changes, lone, isPart) {
  const nouns = grouped(changes, ([one, other]) => (other || one).noun);
  return [...nouns].sort(([a], [b]) => compareNatural(a, b)).flatMap(([noun, own]) => {
    const [item] = own[0].filter(Boolean);
    if (item.counted) return [counted(noun, tally(own))];
    if (lone) return [item.about];
    const [added, removed] = tally(own);
    return [...wordsFor(own.filter(([one, other]) => one && other), isPart),
      ...(added + removed ? [counted(noun, [added, removed, 0])] : [])];
  }).filter(Boolean).join(', ');
}

/** The changes of a pair as the viewer takes them, each `{ file, change }` with
 *  the file its item is in: an item in both revisions under one uuid is
 *  modified, under two, or on another sheet, it is one gone and one come. A
 *  change goes by its file and the item's uuid, which the viewer reads off the
 *  end of it: one uuid can be gone from a sheet and come to another. */
function viewerChanges([one, other]) {
  const change = (item, kind) => ({
    file: item.file,
    change: {
      id: `${item.file}/${item.id}`, typeName: item.type, kind, properties: [],
      ...(item.refdes ? { refdes: item.refdes } : {}), children: [],
    },
  });
  const stays = one && other && one.id === other.id && one.file === other.file;
  return [one && !stays && [one, 'removed'], other && [other, stays ? 'modified' : 'added']]
    .filter((own) => own && own[0].id).map((own) => change(...own));
}

/** Did nothing change on the part but its own texts and, on a board, lines? */
const onlyTexts = ([one, other]) => one && other && differing(one.facets, other.facets)
  .every((name) => name.startsWith('text:') || (one.inner && name === 'drawing'));

/** The changes of a pair whose texts alone changed: of each text and line by
 *  itself on a board, unless the file is too old to give them uuids. */
function textChanges(pair) {
  const [one, other] = pair;
  const own = one.inner ? changesOf(one.inner(), other.inner()).flatMap(viewerChanges) : [];
  return own.length ? own : viewerChanges(pair);
}

/** The line over the rows: how many parts, and what else there is of each. */
function summarise(docType, sections, changes) {
  const rows = (title) => (sections.find((one) => one.title === title) || { rows: [] }).rows.length;
  const of = (...nouns) => changes.filter(([one, other]) => nouns.includes((other || one).noun));
  const lot = (noun, own) => (own.length ? counted(noun, tally(own)) : '');
  const parts = rows(PARTS) && plural(rows(PARTS), 'part');
  const texts = rows(TEXTS) && `texts of ${plural(rows(TEXTS), 'part')}`;
  const said = docType === 'pcb'
    ? [parts, lot('track', of('track')), lot('via', of('via')), rows('ZONES') && plural(rows('ZONES'), 'zone'),
      rows('DRAWINGS') && plural(rows('DRAWINGS'), 'drawing'), texts]
    : [parts, lot('wire', of('wire')), lot('label', of('label', 'global label', 'hierarchical label')), lot('sheet', of('sheet')), texts];
  return said.filter(Boolean).join(' · ');
}

const IDENTICAL = {
  pcb: 'identical — the same parts, tracks, zones and drawings',
  sch: 'identical — the same parts, wires, labels and texts',
};

/** What a file says of the whole document and not of a thing in it. */
const PREAMBLE = new Set(['version', 'generator', 'generator_version', 'uuid', 'general', 'paper', 'layers', 'setup']);

/** The text of a board or a sheet with nothing on it, by `text`, one with
 *  something: what a revision without the document is drawn from. A board
 *  keeps its outline, by which the viewer fits it. */
export function emptied(text) {
  const root = parseSexpr(text);
  return `(${[head(root), ...root.list.filter((one) => one.list
    && (PREAMBLE.has(head(one)) || (head(one).startsWith('gr_') && layersOf(one) === EDGE)))
    .map((one) => text.slice(one.start, one.end))].join(' ')})`;
}

/**
 * The comparison of document `path` — a board (`docType` `pcb`) or a
 * schematic (`sch`) — from the texts of its files by path in the older
 * revision (`before`) and the newer one (`after`), none where a revision does
 * not have it. The answer:
 *   `documents`  the viewer's `diff`, `{ path, docType, changes }` per file
 *                something changed in, or the document's own with no changes;
 *   `sections`   the rows, `{ title, rows }`: the parts first, then a board's
 *                nets, zones and drawings or each sheet, then the parts whose
 *                texts alone changed, a row
 *                `{ key, name, status, detail, ids }` with the ids of its
 *                changes as the viewer is asked to show them;
 *   `summary`    the line over them, a sentence where nothing differs.
 */
export function kicadDiff(docType, path, before, after) {
  const files = [...new Set([path, ...Object.keys(after), ...Object.keys(before)])];
  const read = (texts) => files.filter((file) => file in texts).flatMap((file) => itemsOf(file, texts[file], docType));
  const [old, now] = [read(before), read(after)];
  const changes = changesOf(old, now);
  const names = [old, now].map((items) => new Set(items.map(rowKey)));
  const order = docType === 'pcb' ? [PARTS, 'NETS', 'ZONES', 'DRAWINGS', TEXTS] : [PARTS, ...files, TEXTS];
  const rows = [...grouped(changes, ([one, other]) => rowKey(other || one))].map(([key, same]) => {
    const [{ section, label: name, order: at }] = same.map(([one, other]) => other || one);
    const textual = section === PARTS && same.every(onlyTexts);
    const paired = same.some(([one, other]) => one && other);
    const status = !paired && !names[0].has(key) ? 'added' : !paired && !names[1].has(key) ? 'removed' : 'changed';
    return {
      section: textual ? TEXTS : section, at, marks: same.flatMap(textual ? textChanges : viewerChanges),
      row: { key, name, status, detail: detailOf(same, same.length === 1 && status !== 'changed', section === PARTS && !textual) },
    };
  });
  const sections = order.map((title) => ({
    title: files.includes(title) ? `SHEET ${sheetName(title)}` : title,
    rows: rows.filter((one) => one.section === title)
      .sort((a, b) => a.at - b.at || compareNatural(a.row.name, b.row.name))
      .map(({ row, marks }) => ({ ...row, ids: marks.map(({ change }) => change.id) })),
  })).filter((section) => section.rows.length);
  const inFile = grouped(rows.flatMap((one) => one.marks), ({ file }) => file);
  const documents = files.filter((file) => inFile.has(file) || (!inFile.size && file === path))
    .map((file) => ({ path: file, docType, changes: (inFile.get(file) || []).map(({ change }) => change) }));
  return { documents, sections, summary: changes.length ? summarise(docType, sections, changes) : IDENTICAL[docType] };
}
