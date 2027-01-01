// Two revisions of one schematic or board laid over each other: an
// `<ecad-viewer>` of its own over the document's whole layer, and over its left
// the card of the comparison (comparecard.jsx) with the rows of what differs.
// DocumentView.jsx draws it in place of the document while the page is in a
// comparison (`DocumentLayers`), on both pages.
//
// Nothing of it is computed on the hub. Each build's meta.json names the
// document's files there (`kicad`); they are fetched from both builds, compared
// here (kicaddiff.js), and the answer with the two sets of texts is handed to
// the viewer, which draws the older revision, the newer one or both with the
// changes coloured (`prepareComparison`). A build that does not list the
// document is a revision without it, an empty one to the viewer (`emptied`):
// everything in the other one is added, or removed.
//
// A CLICK ON A ROW takes the camera to everything the row names and lights it
// (`selectDocumentDiff`), a second click puts it out. The drawing is fitted
// beside the card and the Layers panel, not under them (`setViewportInsets`),
// and on a narrow window below the card, which stands across the top there.
//
// EACH VIEW IS A SCENE OF ITS OWN TO THE VIEWER, and so is what is lit in it.
// With a board's comes a camera fitted to the whole board and zones at full
// strength, and with any of them nothing lit: after a switch the camera is put
// back where it stood, the zones are dimmed (`PcbPanel.dim`) and the row is lit
// again without moving (`previewDocumentDiff`).
//
// The bar's Fit and Frame work on the drawing. Measure, Insets and Comment are
// out of service: the first two are not handed over (`onTools`), the last is
// shut by the page, a place on a comparison being no place in one build.

import React from 'react';

import { isNarrow, watchNarrow } from './address.js';
import { compareCard, compareNote, compareRow, COMPARE_SUMMARY } from './comparecard.jsx';
import { buildPath, KICAD_DIFF_COLOURS, loadMeta, PAGE, shortId } from './hub.js';
import { emptied, kicadDiff } from './kicaddiff.js';
import {
  designFiles, designKey, designSources, drawingOf, fetchFiles, fitDrawing, frameDrawing, loadEcadViewer, PCB, SCH, SHELL,
  VIEWER, viewOf,
} from './KicadView.jsx';
import { loadBar, meter, painted } from './loadbar.jsx';
import { ELLIPSIS, GROUP_HEAD, SIDE_CARDS } from './panelstyle.js';
import PcbPanel from './PcbPanel.jsx';
import { css, MONO, NARROW, SANS } from './style.jsx';

/** Can two revisions of `doc` be laid over each other? */
export const comparable = (doc) => [SCH, PCB].includes(viewOf(doc));

/** What the viewer calls each of the card's tabs. */
const PRESENTATIONS = { both: 'composite', a: 'reference', b: 'comparison' };

/** What the drawing of a view `width` wide is not fitted under: the card
 *  (`SIDE_CARDS`) at the left, a board's Layers panel (`LAYER_PANEL`) at the
 *  right, and 12px beside each. Nothing where they leave it less than they are
 *  worth, in a narrow half of a split page: there they stand over it. */
function roomFor(view, width) {
  const room = { left: 312, right: view === PCB ? 224 : 12 };
  return width - room.left - room.right < 240 ? null : room;
}

/** Where the card stands on a narrow window, the drawing under it. */
const ACROSS_TOP = 'position:absolute;left:0;right:0;top:0;max-height:45%;display:flex;flex-direction:column;z-index:10';

const TITLE = `${GROUP_HEAD};padding:8px 6px 3px`;
const LINE = 'display:flex;align-items:baseline;gap:7px';
const square = (status) => `flex:none;width:8px;height:8px;border-radius:2px;background:${KICAD_DIFF_COLOURS[status]}`;
// The detail stands after the name, or, where it does not fit there, under it.
const SAID = 'flex:1;min-width:0;display:flex;flex-wrap:wrap;align-items:baseline;gap:0 7px';
const NAME = `max-width:100%;${ELLIPSIS};font:400 11.5px ${MONO};color:var(--text)`;
const MUTED = `font:400 10.5px/1.45 ${SANS};color:var(--text-muted)`;

/** The rows of what differs, a heading over each section. `chosen` is the key
 *  of the lit one, `pick(row)` what a click does, `tall` makes them high enough
 *  for a finger. A changed row has no word at its right: its detail says what
 *  changed. */
export function diffRows({ summary, sections }, chosen, pick, tall = false) {
  return [
    <div key="summary" style={css(COMPARE_SUMMARY)}>{summary}</div>,
    ...sections.map(({ title, rows }) => (
      <div key={title}>
        <div style={css(TITLE)}>{title}</div>
        {rows.map((row) => (
          <div key={row.key} onClick={() => pick(row)} style={css(`${compareRow(row.key === chosen)};padding:${tall ? 8 : 2}px 6px;${LINE}`)}>
            <span style={css(square(row.status))} />
            <span style={css(SAID)}>
              <span title={row.name} style={css(NAME)}>{row.name}</span>
              {row.detail && <span style={css(`${MUTED};overflow-wrap:anywhere`)}>{row.detail}</span>}
            </span>
            {row.status !== 'changed' && <span style={css(`${MUTED};flex:none`)}>{row.status}</span>}
          </div>
        ))}
      </div>
    )),
  ];
}

/** Is any of `[x, y, w, h]` in the camera's box? */
const meets = ([x, y, w, h], view) => x < view.x2 && x + w > view.x && y < view.y2 && y + h > view.y;

/** What the colours of the drawing mean between revisions `a` and `b`. */
const legend = (a, b) => [
  [KICAD_DIFF_COLOURS.added, `added — only in ${b}`],
  [KICAD_DIFF_COLOURS.removed, `removed — only in ${a}`],
  [KICAD_DIFF_COLOURS.changed, 'changed — in both, not the same'],
  [KICAD_DIFF_COLOURS.unchanged, 'unchanged — ghosted'],
];

/** The comparison of document `doc` between the two commits of `pair`, in
 *  either order: added is what the later build has and the earlier one has
 *  not. `exit` is the page's way out of it, `onTools` and `onReady`
 *  DocumentView's. */
export default class KicadCompare extends React.Component {
  static defaultProps = { onTools: () => {}, onReady: () => {} };

  constructor(props) {
    super(props);
    // `pair` is the two commits, the older one first once the builds have said;
    // `diff`, kicaddiff.js's answer, once the files are in; `ready`, that it is
    // drawn; `total`, the bytes to fetch, known once the builds have said.
    this.state = {
      pair: props.pair,
      received: 0, total: 0, got: false, ready: false, error: '', diff: null, shown: 'both', lit: null,
      narrow: isNarrow(NARROW),
    };
    this.element = null;
    this.panel = null;
    this.card = null;
    this.session = null;
    this.setElement = (element) => { this.element = element; };
    this.setPanel = (panel) => { this.panel = panel; };
    this.setCard = (card) => { this.card = card; };
    // The views switched to, one after another.
    this.turned = Promise.resolve();
    this.show = (shown) => this.setState({ shown }, () => this.turn());
    this.pick = (row) => this.light(row);
    this.fail = (error) => {
      if (this._gone) return;
      this.setState({ error: error.message || String(error) });
      this.props.onReady();
    };
  }

  componentDidMount() {
    this.unwatchNarrow = watchNarrow(NARROW, (narrow) => this.setState({ narrow }));
    this.props.onTools(null);
    this.load().catch(this.fail);
  }

  componentWillUnmount() {
    this._gone = true;
    this.unwatchNarrow();
    this.props.onTools(null);
    if (this.session) this.session.dispose();
  }

  /** The document in the build of commit `rev`: where the build is served
   *  from, when it was built, its size there and the files it is drawn with,
   *  none of a build that does not list it. */
  async side(rev) {
    const { doc } = this.props;
    const base = buildPath(PAGE.pid, rev);
    const meta = await loadMeta(undefined, base);
    const member = meta.documents.find((one) => one.id === doc.id && one.type === doc.type);
    return { rev, built: meta.built, base, member, files: member ? designFiles({ [viewOf(doc)]: member }) : [] };
  }

  async load() {
    const { doc } = this.props;
    const view = viewOf(doc);
    const sides = await Promise.all(this.props.pair.map((rev) => this.side(rev)));
    if (this._gone) return;
    if (!sides.some(({ member }) => member)) throw new Error('Neither revision has this document.');
    if (Date.parse(sides[1].built) < Date.parse(sides[0].built)) sides.reverse();
    const pair = sides.map(({ rev }) => rev);
    this.setState({ pair, total: sides.reduce((sum, { member }) => sum + (member ? member.bytes : 0), 0) });
    const count = meter((received) => {
      if (!this._gone) this.setState({ received });
    });
    const [texts] = await Promise.all([
      Promise.all(sides.map(({ base, files }) => fetchFiles(base, files, count))), loadEcadViewer()]);
    if (this._gone) return;
    this.setState({ got: true });
    this.props.onReady();
    // The full bar is painted before the files are read and compared.
    await painted();
    if (this._gone) return;
    // The project file says how the drawing is drawn, and nothing of what is on it.
    const drawn = texts.map((byPath, at) => Object.fromEntries(Object.entries(byPath)
      .filter(([file]) => file !== sides[at].member.kicad.project)));
    const diff = kicadDiff(view === PCB ? 'pcb' : 'sch', doc.file, ...drawn);
    const [reference, comparison] = sides.map(({ base, member }, at) => ({
      revisionKey: `${base}${designKey(doc)}`,
      sources: member ? designSources({ [view]: member }, texts[at])[view]
        : [{ filename: doc.file, content: emptied(texts[1 - at][doc.file]) }],
    }));
    const session = await this.element.prepareComparison({
      comparisonKey: `${pair.join('/')}/${doc.id}`, diffFormat: 'prism', diff: { documents: diff.documents },
      ...(view === PCB ? { documentPath: doc.file } : {}), reference, comparison,
    });
    if (this._gone) {
      session.dispose();
      return;
    }
    this.session = session;
    this.setState({ diff, ready: true }, () => {
      this.fit();
      this.turn();
    });
    this.props.onTools({ fit: () => this.fit(), frame: () => frameDrawing(this.element) });
  }

  /** The room the drawing is fitted into, as large as the view and, on a narrow
   *  window, the card over it are now. */
  makeRoom() {
    this.element.setViewportInsets(this.state.narrow
      ? { top: this.card.offsetHeight + 12, right: 12, bottom: 12, left: 12 }
      : roomFor(viewOf(this.props.doc), this.element.clientWidth));
  }

  /** The bar's Fit. */
  fit() {
    this.makeRoom();
    fitDrawing(this.element);
  }

  /** The tab on, drawn after the ones asked for before it. */
  turn() {
    if (this.session) this.turned = this.turned.then(() => this.present()).catch(this.fail);
  }

  async present() {
    if (this._gone) return;
    const { center: { x, y }, zoom } = drawingOf(this.element).viewer.viewport.camera;
    await this.session.setPresentation(PRESENTATIONS[this.state.shown]);
    if (this._gone) return;
    const { viewer } = drawingOf(this.element);
    viewer.viewport.camera.center.set(x, y);
    viewer.viewport.camera.zoom = zoom;
    viewer.draw();
    const { lit } = this.state;
    if (lit) {
      const change = { kind: 'changes', ids: lit.ids };
      const box = this.element.previewDocumentDiff(change);
      // A part that stands elsewhere in this revision is gone to; else the view
      // keeps its place, and the two revisions can be told apart by eye.
      if (box && !meets(box, viewer.viewport.camera.bbox)) this.element.selectDocumentDiff(change);
    }
    this.dim();
  }

  /** `row` lit and gone to, or put out where it was lit. */
  light(row) {
    const lit = this.state.lit && this.state.lit.key === row.key ? null : row;
    this.setState({ lit });
    this.makeRoom();
    if (lit) this.element.selectDocumentDiff({ kind: 'changes', ids: lit.ids });
    else this.element.clearDocumentDiffSelection();
    this.dim();
  }

  /** A board's zones, in the scene just put on. */
  dim() {
    if (this.panel) this.panel.dim();
  }

  /** The card's body: the rows, or why there are none yet. */
  body() {
    const { error, ready, diff, lit, narrow } = this.state;
    if (error) return compareNote('The comparison did not finish', error);
    if (!ready) return compareNote('Comparing…', 'The files of both revisions are read and compared in this browser.');
    return diffRows(diff, lit && lit.key, this.pick, narrow);
  }

  render() {
    const { doc, exit } = this.props;
    const { pair, received, total, got, ready, error, shown, narrow } = this.state;
    const [a, b] = pair.map(shortId);
    return (
      <div style={css(SHELL)}>
        <ecad-viewer ref={this.setElement} source-mode="host" show-header="false" hide-chrome="true"
                     show-selection-panel="false" data-view={viewOf(doc)}
                     style={css(`${VIEWER};visibility:${ready ? 'visible' : 'hidden'}`)} />
        {/* On a narrow window the card leaves it no room, and it stays for the
            zones it dims. */}
        {ready && viewOf(doc) === PCB && <PcbPanel ref={this.setPanel} element={this.element} active={!narrow} right />}
        {!ready && !error && loadBar(received, total, got)}
        <div ref={this.setCard} style={css(narrow ? ACROSS_TOP : SIDE_CARDS)}>
          {compareCard({ a, b, exit, shown, onShow: this.show, children: this.body(), legend: legend(a, b), across: narrow })}
        </div>
      </div>
    );
  }
}
