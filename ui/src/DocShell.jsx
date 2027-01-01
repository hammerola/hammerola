// The page of a build with no model: the document, and the bar floating at the
// bottom — the model's page's bar, drawn by the same code (`toolBar` in
// viewlist.jsx), its list of views here with the build's documents only.
// BuildPage.jsx mounts it under the header (Header.jsx) instead of
// HammerolaViewer when the build's meta.json says `"kind": "documents"`
// (src/render.py).
//
// The document is drawn by DocumentView.jsx, which the model's page uses too,
// through its `DocumentLayers`: a KiCad design opened on the page stays
// mounted, hidden, while another document is on screen, and comes back without
// fetching its files again. The page holds which document is open — a row of
// a KiCad design's menu (KicadView.jsx) opens the other member through the
// same door a row does (`onPick`) — what the bar's Fit and Frame can do with it
// (`tools`), and whether the window is narrow, which takes the bar down to the
// list, Comment, Fit, Split and Settings as on the model's page.
//
// The document on screen is `?d=<id>` in the address, as a model's view is
// `?v=<id>`; the default document — the first one not listed `hidden` — needs
// none, so a plain link opens on it. A hidden document has no row and opens
// by its `?d=`. Its id is its path with `/` spelled `__`
// (`render.document_id`). Choosing a document is a step of the browser's
// history, as a choice in the model page's menu of views is: Back returns to
// the document chosen before, and a copied link lands on what was showing. The
// address is read and written through address.js. A markdown link naming
// an address of this page is a step too, followed as Back is (`onPop`); one
// naming a view and no document opens nothing, this page having no views
// (`docLinks` in DocumentView.jsx).
//
// COMMENTS, as over a document on the model's page and by the same code
// (comments.jsx, feedview.js): a reader with the token arms Comment over a
// document that takes one (`COMMENTABLE` in DocumentView.jsx), takes a place
// on it into the composer and sends the draft; the header's Comments opens
// the rail of the project's queue, whose row opens its document at its place
// (`pick`), and a mark on the drawing opens its row. The reader is the token
// BuildPage holds (`props.token`), which the header's Save and Remove change.
//
// The header reads this page through `headerParts()`: the comments' button,
// the toast, and the revision picker's rows as links (`revisions.href`) to
// their revision's address on the document on screen (`d=`), so a switch is a
// page load, which mounts the page the revision needs. No row carries a Share
// icon: this page has no Share window.
//
// A BUILD WITH A SCHEMATIC OR A BOARD COMPARES: its rows carry the ticks, and
// Compare is a page load of `/project/<pid>/<a>/compare/<b>/` on the schematic
// or the board on screen, else on the first one. That address is build `<a>`'s
// page in the comparison (`PAGE.cmp` in hub.js): its schematics and boards are
// drawn as they differ from `<b>`'s (KicadCompare.jsx) and take no comment,
// its other documents are `<a>`'s as ever. The way out is a page load too
// (`leaveCompare`).
//
// `DocPage` is the drawing and takes everything as props, so a test reads the
// tree it returns without mounting anything (ui/tests/docshell.test.js).

import React from 'react';

import { READ_ONLY } from './access.js';
import { format, fresh, isNarrow, navigate, parse, respell, subscribe, unsubscribe, watchNarrow } from './address.js';
import {
  armable, armHint, closeComment, commenting, commentingHere, commentRail, composerCard, composerView, docComment, docDraft,
  docFace, docFrame, firstPen, modeOff, railView, readFeed, sendDraft, typeInto,
} from './comments.jsx';
import { COMMENTABLE, DocumentLayers, docUrl } from './DocumentView.jsx';
import { comparable } from './KicadCompare.jsx';
import { dropStaleFocus, feedView } from './feedview.js';
import { filesOn, primitivesOn } from './features.js';
import { buildKey, buildPath, compareBase, PAGE, pageVariant } from './hub.js';
import { BOM_TYPE } from './kicadbom.js';
import { CLIP_TYPE } from './clip.js';
import { btn, TOAST_MS, toastStyle } from './panelstyle.js';
import { compareDoors } from './revisionview.js';
import { FIRST_PEN } from './sketch.js';
import { css, FONTS, NARROW, PAGE_BG, PAGE_FG, SANS } from './style.jsx';
import { BAR_LAYER, DOC_LAYER, documentRows, quietBtn, savePng, toolBar } from './viewlist.jsx';
import { escapeTaken } from './viewport/holdkey.js';

/** What a build with no model says it is, in meta.json's `kind`. The hub
 *  spells it `render.DOCUMENTS_KIND` (tests/test_documents.py compares). */
export const DOCUMENTS_KIND = 'documents';

/** The document a plain link opens: the first one with a row in the list,
 *  else the first one, where every document is hidden. */
export const defaultDocument = (documents) => documents.find((doc) => !doc.hidden) || documents[0];

/** The document `wanted` names, hidden or not, or the default one. */
export function pickDocument(documents, wanted) {
  return documents.find((doc) => doc.id === wanted) || defaultDocument(documents);
}

// The box under the header (BuildPage.jsx), filled whole.
const SHELL = `position:absolute;inset:0;display:flex;flex-direction:column;background:${PAGE_BG};color:${PAGE_FG};font-family:${SANS};font-size:13px`;
// The document's stage and the comment rail beside it, which covers the stage
// on a narrow window (`railView` in comments.jsx).
const BODY = 'flex:1;display:flex;min-height:0;position:relative';
const STAGE = 'position:relative;flex:1;min-width:0';
// The bar's layer over the document's (`DOC_LAYER`, 16), as on the model's page.
const BAR = `${BAR_LAYER}18`;

/**
 * What this page's bar draws (`toolBar` in viewlist.jsx): the model's page's
 * bar, the same controls in the same places. Download and Copy link for the
 * open document's file (`docHref`, served under `base`) stand outside the bar
 * at the left of the strip (`DocFile` in viewlist.jsx), as they do over a
 * document there; a BOM, which has no file of its own (kicadbom.js), has
 * neither. Add primitive, about a model, is out of service, as it is over a
 * document there; so is Measure, but over a KiCad board, whose view hands
 * `tools.measure` (KicadView.jsx): there it flips the board's measure mode
 * (`onMeasure`) and is lit while the mode is on. Settings, whose every row is
 * about a model's canvas, is out of service, as it is over a document there.
 * Comment is in service over a
 * document that takes a comment (`COMMENTABLE`) and is not drawn as a comparison
 * (`compared`), lit while its mode is on
 * (`commentOn`) and flipped by `onComment`; Comment and Add primitive are hidden from
 * a reader without a token (`viewer`), as they are there, and Add primitive
 * on a hub without ENABLE_PRIMITIVES as well; Fit and Frame act on
 * the document, each when its view can do it (`tools`, `onTools` in
 * DocumentView.jsx), and are out of service when it cannot; so is Insets, in
 * service over a KiCad schematic or board whose view hands `tools.insets`
 * (KicadView.jsx) and lit while its mode is on. `split` and `onSplit` are
 * Split's, BuildPage's: lit while the second view is open, out of service with
 * no door. While the draft's drawing is on screen (`drawn`), Fit, Measure
 * and Insets are out of service. A narrow window keeps the list,
 * Comment, Fit, Split and Settings. AR, which only the model's page has, is not drawn
 * here. `onRename(doc)`, with the token, puts a pencil
 * before each row's name (`documentRows`). Pure.
 */
export function docBar({
  meta, doc, base, onPick, viewsOpen, onToggle, narrow, viewer, readOnly, tools, commentOn, onComment, onMeasure,
  onRename, split, onSplit, drawn, compared,
}) {
  const measure = (tools && tools.measure) || null;
  return {
    viewMenu: true, viewLabel: doc.name, viewsOpen: !!viewsOpen, viewsToggle: onToggle,
    viewTabs: [], docRows: documentRows(meta.documents, doc.id, onPick, onRename),
    docHref: doc.type === BOM_TYPE ? null : docUrl(base, doc),
    showTools: !narrow,
    tMeasure: measure ? onMeasure : undefined,
    measureBtnStyle: btn(Boolean(measure && measure.on), false, !measure || drawn),
    tInsets: tools && tools.insets ? tools.insets.toggle : undefined,
    insetsBtnStyle: btn(Boolean(tools && tools.insets && tools.insets.on), false, !(tools && tools.insets) || drawn),
    tComment: readOnly ? undefined : onComment,
    commentBtnStyle: btn(!!commentOn, viewer, !readOnly && (compared || !armable(doc, narrow)), readOnly),
    commentTitle: readOnly ? READ_ONLY : 'Comment',
    proposalBtnStyle: btn(false, viewer || !primitivesOn(), true),
    settingsBtnStyle: btn(false, false, true),
    tSplit: onSplit ? () => onSplit() : undefined,
    splitBtnStyle: btn(!!split, false, !onSplit),
    splitTitle: split ? 'two views side by side — click for one' : 'open a second view beside this one',
    fitView: tools && tools.fit ? () => tools.fit() : undefined,
    fitBtnStyle: quietBtn(drawn || !(tools && tools.fit)),
    // No toast for it: a frame that is not there saves nothing.
    grabFrame: tools ? () => tools.frame().then((blob) => blob && savePng(blob, meta))
      .catch((error) => console.warn('frame', error)) : undefined,
    frameBtnStyle: quietBtn(!tools),
    renderBtnStyle: btn(false, false, true),
  };
}

/**
 * The whole page, from what the shell holds. Pure. `onPick(id)` opens a
 * document: what a row of the list does, and a row of a KiCad design's menu
 * (KicadView.jsx); `viewsOpen` says the list is open, `onToggle` opens or
 * shuts it and `onClose` shuts it, from a click anywhere else on the page.
 * `tools` is what the open document's view told the bar it can do through
 * `onTools`; `narrow`, `viewer`, `readOnly`, `commentOn` and `onComment` are `docBar`'s.
 * `comments` are the values
 * of the comments (`DocShell.comments`): what the open document is handed for
 * them (`docComment`), the composer's, the rail's and its button's, and the
 * ref the composer's textarea is focused through (`box`); with none the page
 * draws no comments. `toast` is what the toast says, or null.
 * `onRename(subject)`, with the token, is what the pencil on a document's row
 * asks to rename (`{kind, id, name}`, rename.jsx). `split` and `onSplit` are
 * `docBar`'s. `compare` is the comparison the page is in, or null
 * (`DocumentLayers` in DocumentView.jsx).
 */
export function DocPage({
  meta, active, base, onPick, viewsOpen, onToggle, onClose, narrow, viewer, readOnly, tools, onTools,
  commentOn, onComment, onMeasure, comments, toast, onRename, split, onSplit, compare,
}) {
  const doc = pickDocument(meta.documents, active);
  const renameDoc = onRename && ((one) => onRename({ kind: 'document', id: one.id, name: one.name }));
  const bar = docBar({ meta, doc, base, onPick, viewsOpen, onToggle, narrow, viewer, readOnly, tools, commentOn, onComment, onMeasure,
    onRename: renameDoc, split, onSplit, drawn: !!(comments && comments.drawLayer && comments.drawLayer.drawing),
    compared: !!compare && comparable(doc) });
  return (
    <div onClick={onClose} style={{ ...css(SHELL), ...FONTS }}>
      <div style={css(BODY)}>
        <div style={css(STAGE)}>
          <DocumentLayers build={buildKey(meta)} doc={doc} layer={DOC_LAYER} documents={meta.documents} base={base}
                          compare={compare}
                          onOpen={onPick} onTools={onTools}
                          comment={comments ? comments.docComment : undefined} />
          {/* Over the document, under the bar, as on the model's page. */}
          {comments && composerCard(comments, comments.box)}
          <div style={css(BAR)}>
            {toolBar(bar)}
          </div>
          <div style={css(toastStyle(!!toast, doc.type === CLIP_TYPE, comments ? comments.stripRoom : 0))}>{toast}</div>
        </div>
        {comments && commentRail(comments)}
      </div>
    </div>
  );
}

/** The page, holding which document is open, and the comments. `meta` is
 *  required: BuildPage.jsx has read it to choose this page. BuildPage's doors
 *  (`onHeader`, `shutHeader`, `onRename`) are HammerolaViewer's too. */
export default class DocShell extends React.Component {
  constructor(props) {
    super(props);
    // The document address `at` (`parse` in address.js) names, its `?d=` or
    // the default one where it has none: what is open.
    this.addressDoc = (at) => pickDocument(this.props.meta.documents, at.doc).id;
    this.state = {
      active: this.addressDoc(parse()), viewsOpen: false, tools: null,
      // Read at once and kept current (`componentDidMount`), as the model's
      // page keeps its own.
      narrow: isNarrow(NARROW),
      // The comments, in the model page's fields (comments.jsx): the
      // project's queue (`feed`), the comment the rail has lit, the draft, a
      // Send on the wire, the rail open, the Comment tool armed, the place a
      // row asked of a document and by a document's file the comments it
      // found no place for (`docFocus`, `docLost`, feedview.js); and what the
      // toast says.
      feed: [], activePin: null, composer: null, sending: false, rail: false, tool: null,
      docFocus: null, docLost: {}, toast: null, shownDrawing: null, pen: FIRST_PEN,
      // The commits ticked in the revision picker, those on screen compared.
      cmp: PAGE.cmp ? [PAGE.slot, PAGE.cmp] : [],
    };
    // The comparison the address names, for the life of the page.
    this.compare = PAGE.cmp ? {
      pair: [PAGE.slot, PAGE.cmp],
      exit: (event) => {
        event.stopPropagation();
        this.leaveCompare();
      },
    } : null;
    // The composer's textarea, focused when the composer opens.
    this.compBox = React.createRef();
    this.tt = undefined;
    this.onTools = (tools) => this.setState({ tools });
    this.unwatchNarrow = null;
    this.onNarrow = (narrow) => this.setState({ narrow });
    // Back and Forward through the documents picked (`pick`): the entry's
    // document, read as the constructor reads it.
    this.onPop = (at) => this.set({ active: this.addressDoc(at) });
    this.onKey = (event) => this.key(event);
    this.onComment = () => this.toggleComment();
    this.onMeasure = () => this.toggleMeasure();
  }

  componentDidMount() {
    this.unwatchNarrow = watchNarrow(NARROW, this.onNarrow);
    subscribe(this.onPop);
    // In the capture phase: a KiCad design, mounted before this shell, listens
    // on the window too and puts its selection out on an Escape nobody took
    // (KicadView.jsx).
    window.addEventListener('keydown', this.onKey, true);
    // The queue takes the token, so a reader without one asks for nothing.
    if (this.props.token) this.loadFeed();
  }

  /** The token the header saved or removed, followed: the queue asked for
   *  under a new one; with none, what only a reader holding it has goes — the
   *  queue, the draft and the armed tool. And the header told the page
   *  changed, which it reads (`headerParts`). */
  componentDidUpdate(prev) {
    if (prev.token !== this.props.token) {
      if (this.props.token) this.loadFeed();
      else this.setState({ feed: [], composer: null, tool: null });
    }
    this.props.onHeader();
  }

  componentWillUnmount() {
    if (this.unwatchNarrow) this.unwatchNarrow();
    unsubscribe(this.onPop);
    window.removeEventListener('keydown', this.onKey, true);
    clearTimeout(this.tt);
  }

  /** No token, no edits: no composer, no Comment, no pencils. */
  viewer() {
    return !this.props.token;
  }

  /** The document on screen. */
  docOnScreen() {
    return pickDocument(this.props.meta.documents, this.state.active);
  }

  /** The two ticked revisions compared, a page load, on the schematic or the
   *  board on screen, else on the first one. */
  startCompare() {
    const doc = this.docOnScreen();
    const shown = comparable(doc) ? doc : defaultDocument(this.props.meta.documents.filter(comparable));
    window.location.href = format(fresh(compareBase(PAGE.pid, ...this.state.cmp), { doc: shown.id }));
  }

  /** Out of the comparison, a page load of the document on screen in the
   *  variant's `latest`, where that is one of the two — read off builds.json,
   *  which takes the token — else in the second of them. */
  leaveCompare() {
    const { meta, builds } = this.props;
    const latest = builds && this.compare.pair.includes(builds.latest);
    window.location.href = format(fresh(buildPath(PAGE.pid, latest ? 'latest' : PAGE.cmp, pageVariant(PAGE, meta)),
      { doc: this.docOnScreen().id }));
  }

  /** The page's write: a patch that moves the open document (`active`) drops
   *  a place asked of a document before (`dropStaleFocus` in feedview.js). */
  set(patch) {
    this.setState(dropStaleFocus(patch, 'active'));
  }

  /** `said` on the toast, for as long as the model's page shows one. */
  toast(said) {
    clearTimeout(this.tt);
    this.setState({ toast: said });
    this.tt = setTimeout(() => this.setState({ toast: null }), TOAST_MS);
  }

  /** Document `id` on screen, a step of history; the list shuts. The
   *  address names no `?d=` for the default document, and no place in the
   *  document left: the hash goes. */
  pick(id) {
    if (id !== this.state.active) {
      const fallback = defaultDocument(this.props.meta.documents);
      const next = respell(parse(), { doc: fallback && fallback.id === id ? null : id });
      navigate({ ...next, hash: '' }, { push: true });
    }
    this.set({ active: id, viewsOpen: false });
  }

  /** The project's comment queue, fetched (`readFeed` in comments.jsx). */
  loadFeed(quiet = false) {
    return readFeed(this, this.props.token, quiet);
  }

  /** A fresh draft in the composer, which takes the keyboard (`typeInto`); the
   *  tool goes down until it closes (`commenting`), as on the model's page. */
  openComposer(composer) {
    this.setState({ composer: { ...composer, again: commenting(this.state) }, tool: null },
      () => typeInto(this.compBox, this.state.pen));
  }

  /** A place taken on document `doc` with the Comment tool: the composer's
   *  draft hangs there (`docDraft` in comments.jsx). */
  docArea(doc, place) {
    if (this.viewer()) return;
    this.openComposer(docDraft(doc, place, this.state.composer));
  }

  /** The composer's draft, sent (`sendDraft` in comments.jsx) with the frame
   *  of the document on screen, which the draft is on. */
  sendComment() {
    return sendDraft(this, {
      build: this.props.meta,
      token: this.props.token,
      frame: (draft) => docFrame(this.state.tools, draft),
      face: () => docFace(this.state.tools),
      camera: () => null,
    });
  }

  /** Close an item in the queue (`closeComment` in comments.jsx). */
  resolveComment(id) {
    return closeComment(this, this.props.token, id);
  }

  /** The bar's Comment: its mode on, saying how to take a place on the
   *  document on screen (`armHint`), or off; the list shuts, and the header's
   *  menus with the click reaching the page (`onClose`). */
  toggleComment() {
    const arming = !commentingHere(this.state, this.docOnScreen());
    this.setState({ ...(arming ? { tool: 'comment', pen: firstPen() } : modeOff(this.state)), viewsOpen: false });
    if (arming) this.toast(armHint(this.docOnScreen()));
  }

  /** The bar's Measure over a KiCad board: its measure mode flipped
   *  (`tools.measure`, KicadView.jsx). Coming on, it ends the Comment
   *  mode — one click mode on the board at a time — shuts the list and says
   *  how to measure (`hint`). */
  toggleMeasure() {
    const measure = this.state.tools && this.state.tools.measure;
    if (!measure) return;
    if (!measure.on) {
      this.setState({ ...modeOff(this.state), viewsOpen: false });
      this.toast(measure.hint);
    }
    measure.toggle();
  }

  /** Escape puts the Comment tool down. It is taken where the tool was armed
   *  on the document on screen, as the model's page takes an Escape that
   *  closed something, so the design under it keeps its selection. */
  key(event) {
    if (event.key !== 'Escape' || this.state.tool === null || escapeTaken()) return;
    if (COMMENTABLE.has(this.docOnScreen().type)) event.preventDefault();
    this.setState({ tool: null });
  }

  /** The values of the comments (`DocPage`'s `comments`, the header's
   *  button reads its own from them, `headerParts`), built by the code
   *  the model's page builds its own with (comments.jsx, feedview.js). A
   *  row opens its document as a row of the list does (`pick`); this page has
   *  no model, so a row of a comment on one opens nothing. */
  comments() {
    const s = this.state;
    const stop = (fn) => (e) => { e.stopPropagation(); fn(e); };
    const set = (patch) => this.set(patch);
    const setState = (patch, done) => this.setState(patch, done);
    const { threads, openCount } = feedView(s, {
      meta: this.props.meta, catalogue: null, stop, node: () => null, set,
      resolveComment: (id) => this.resolveComment(id), readOnly: !!this.props.readOnly,
      openDoc: (id, patch) => {
        this.pick(id);
        this.set(patch);
      },
    });
    return {
      docComment: docComment(s, {
        on: s.tool === 'comment' && !this.viewer() && armable(this.docOnScreen(), s.narrow),
        docArea: (doc, place) => this.docArea(doc, place),
        set, setState,
      }),
      ...composerView(s, {
        viewer: this.viewer(), docOpen: this.docOnScreen(), tools: s.tools, box: this.compBox, stop, set, setState,
        compared: !!this.compare && comparable(this.docOnScreen()),
        toast: (said) => this.toast(said),
        sendComment: () => this.sendComment(),
      }),
      ...railView({ open: s.rail, viewer: this.viewer(), narrow: s.narrow, threads, openCount, stop, setState }),
      box: this.compBox,
    };
  }

  /** The page's menus a toggle of the header shuts (Header.jsx): the list of
   *  documents. */
  closeMenus() {
    if (this.state.viewsOpen) this.setState({ viewsOpen: false });
  }

  /** What the header says of this page and does through it (Header.jsx): the
   *  revision picker's rows as links, each but the build on screen's to the
   *  address of its revision of the variant on screen, on the document the
   *  address names (`d=`), with the ticks and Compare where the build has a
   *  schematic or a board; the comments' button; what the
   *  token opens here; the toast. */
  headerParts() {
    const variant = pageVariant(PAGE, this.props.meta);
    return {
      revisions: {
        href: (id) => {
          const at = parse();
          return format(fresh(buildPath(PAGE.pid, id, variant), { doc: at.doc }));
        },
        ...(this.props.meta.documents.some(comparable) ? compareDoors({
          cmp: this.state.cmp, info: this.props.builds,
          tick: (cmp) => this.setState({ cmp }), start: () => this.startCompare(),
        }) : {}),
      },
      comments: this.comments(),
      // The documents are open to every reader (`OPEN_SUFFIXES` and
      // `_listed_document` in src/app.py); the token opens the comments.
      tokenHint: 'Your personal token, from the account menu on the hub\'s front page (or sign in there) — the same string `hammerola login` asks for. It opens writing a comment' + (filesOn() ? ' and Files, the revision\'s files in git' : '') + '. Without one you can still read and download every document; the other files download with the token, or from a link they were included in. It is kept in this browser, for the whole site.',
      toast: (said) => this.toast(said),
    };
  }

  render() {
    const viewer = this.viewer();
    return <DocPage meta={this.props.meta} active={this.state.active}
                    base={PAGE.base} onPick={(id) => this.pick(id)}
                    narrow={this.state.narrow} viewer={viewer} readOnly={!!this.props.readOnly}
                    tools={this.state.tools} onTools={this.onTools} viewsOpen={this.state.viewsOpen}
                    onToggle={(e) => {
                      e.stopPropagation();
                      this.setState({ viewsOpen: !this.state.viewsOpen });
                      this.props.shutHeader();
                    }}
                    onClose={() => {
                      this.closeMenus();
                      this.props.shutHeader();
                    }}
                    split={this.props.split} onSplit={this.props.onSplit} compare={this.compare}
                    commentOn={commentingHere(this.state, this.docOnScreen())} onComment={this.onComment} onMeasure={this.onMeasure}
                    comments={this.comments()} toast={this.state.toast}
                    onRename={viewer ? undefined : (subject) => {
                      this.setState({ viewsOpen: false });
                      this.props.shutHeader();
                      this.props.onRename(subject);
                    }} />;
  }
}
