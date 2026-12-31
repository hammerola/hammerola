/**
 * Comments, as both pages hold them: the model's page (HammerolaViewer.jsx)
 * and the page of a build with no model (DocShell.jsx).
 *
 * The queue is the project's (SPEC 7A.3), read and written under the token.
 * Here are fetching it (`readFeed`), closing an item (`closeComment`), the
 * composer's draft on a document (`docDraft`) and sending a draft
 * (`sendDraft`), what a document drawn by DocumentView.jsx is handed for
 * comments (`docComment`), the drawing made over a view (the draft's
 * `drawing`, DrawLayer.jsx, with its strip), and the composer, the header's
 * comments button and the rail: their values (`composerView`, `railView`) and their markup
 * (`composerCard`, `commentsButton`, `commentRail`), plain functions so that
 * what they return is read as part of the tree that draws it — the page's, or
 * the header's for the button (Header.jsx). The rail's rows are `feedView` in
 * feedview.js.
 *
 * THE PAGE. What writes is handed the page's component as `page`: its
 * `state` (`composer`, `sending`, and on the model's page `view` and
 * `proposalStands`), `set(patch)` — the page's write, which drops a place
 * asked of a document when the patch moves the document on screen
 * (`dropStaleFocus` in feedview.js) — `setState`, `toast(said)` and
 * `loadFeed(quiet)`.
 */
import React from 'react';

import { CLIP_TYPE } from './clip.js';
import { COMMENTABLE } from './DocumentView.jsx';
import DrawLayer, { exportDrawing, groundsOf } from './DrawLayer.jsx';
import { docPlace } from './feedview.js';
import { askHub, HUB_UNREACHABLE, hubBody, hubTrouble, PAGE, VARIANT_SEGMENT } from './hub.js';
import { DRAFT_MARK } from './KicadView.jsx';
import { touchScreen } from './longpress.js';
import { btn, FAINT_CLICK, FILL, HEAD_SANS, IDLE, LOCKED, META_MONO_ONE_LINE, ON_ACCENT, ROW, RULE, DIM_CLICK } from './panelstyle.js';
// A comment's attachments, made small enough to send. Imported
// only for `sendDraft`: a frame grab itself stays lossless, because Frame
// writes its answer to the reader's disk.
import {
  shrink, SHOT_MAX_SIDE, SHOT_QUALITY, PHOTO_MAX_SIDE, PHOTO_QUALITY,
} from './shrink.js';
import { clear, DRAW_TOOLS, drawnBox, FIRST_PEN, inkOf, INKS, undo } from './sketch.js';
import { css, MONO, SANS } from './style.jsx';
import { FLOAT_BAR, quietBtn, stripLayer } from './viewlist.jsx';

// The same number as the hub's ceiling on comment text —
// `comment_max_text_chars` in src/settings.py — repeated here because the page
// cannot be told the hub's value: `templates/build.html` and meta.json are
// written at publish time (src/render.py) with no per-hub values, while the
// setting is read per request.
//
// If the hub's value is raised, the form is merely stricter; if lowered, the
// textarea accepts text the hub refuses with a 422 and the photo-format toast.
// At any setting it stops a runaway paste before it becomes a multipart upload.
const MAX_COMMENT_CHARS = 4000;

/**
 * The project's comment queue, fetched into the page (`feed`).
 *
 * Per project, not per build (SPEC 7A.3): the route takes a pid and returns
 * the whole queue oldest first, so it is not refetched on a build swap; each
 * row finds its place in the build on screen through `anchorFor`.
 *
 * Never throws: a failure leaves the rail holding what it had and says so,
 * like every other fetch here.
 *
 * `quiet` is for the refetch after a write: `toast()` replaces the toast on
 * screen, so a failing refetch would paint "Could not load the comments" over
 * "Sent to the agent", and the reader might send again. A duplicate in the
 * agent's queue costs more than a rail one entry stale.
 */
export async function readFeed(page, token, quiet = false) {
  const { response, error } = await askHub(
    `/api/v1/comments?project=${encodeURIComponent(PAGE.pid)}`, token);
  if (error) {
    console.error('feed', error);
    if (!quiet) page.toast(HUB_UNREACHABLE);
    return;
  }
  const said = hubTrouble(response, 200, 'Could not load the comments');
  if (said) { if (!quiet) page.toast(said); return; }
  const { body, error: unread } = await hubBody(response);
  if (unread) {
    console.error('feed', unread);
    if (!quiet) page.toast('Could not load the comments');
    return;
  }
  page.set({ feed: (body && body.comments) || [] });
}

/**
 * Close an item in the queue.
 *
 * `POST /api/v1/comments/<id>/resolve` takes the same token the page
 * holds. Body-less on purpose: the route reads an optional `note`, which is
 * the agent's word about what it did, not the reader's.
 *
 * The queue is refetched, not patched: the hub stamps `resolved` and may add
 * a note.
 */
export async function closeComment(page, token, id) {
  if (!id || !token) return;
  const { response, error } = await askHub(
    `/api/v1/comments/${encodeURIComponent(id)}/resolve`, token,
    { method: 'POST' });
  if (error) {
    console.error('resolve', error);
    page.toast(HUB_UNREACHABLE);
    return;
  }
  const said = hubTrouble(response, 200, 'Could not mark it processed');
  if (said) { page.toast(said); return; }
  page.toast('Marked processed');
  await page.loadFeed(true);
}

/**
 * The composer's draft for a place taken on document `doc` with the Comment
 * tool — `place`, in the comment's own fields (SPEC 7A.1): `frame`, and
 * `sheet`, `area` and the `items` in it on a KiCad design (KicadView.jsx),
 * `area` and `layer` on the Gerbers (GerberView.jsx), the part's designator,
 * `point` and `normal` on the board's 3D model (BoardView3D.jsx), `quote` on
 * markdown (DocumentView.jsx), `moment`, the point as `area` and the part's
 * path as `part` on an assembly clip (ClipView.jsx) — headed with where that is
 * (`docPlace`), which takes `part`: the place's own is kept as `docPart`. Over
 * a draft already standing (`composer`) it replaces where that one hangs and
 * keeps what the reader wrote and attached.
 */
export function docDraft(doc, place, composer) {
  return {
    ...place, doc: doc.file, part: docPlace(place, doc), docPart: place.part || null,
    partId: null, key: null, p: null, n: null, meas: null,
    text: composer ? composer.text : '', photo: composer ? composer.photo : null,
    drawing: composer ? composer.drawing : null,
  };
}

/** Is the Comment mode on: its tool in hand, or a draft standing that was begun
 *  in it. The tool is down while a draft stands, so that a click on the view under
 *  it stays the view's; the draft says it is to be taken up again (`again`), and
 *  closing it does that (`draftClosed`). */
export const commenting = (s) => s.tool === 'comment' || (!s.tool && !!s.composer && !!s.composer.again);

/** Is the mode on over what is on screen, the document `docOpen` or the model: a
 *  draft standing on another view leaves the bar's Comment to be pressed here. */
export const commentingHere = (s, docOpen) => s.tool === 'comment'
  || (commenting(s) && composerHere(s.composer, docOpen));

/** The state with the mode off; a draft standing stays. */
export const modeOff = (s) => ({ tool: null, composer: s.composer && { ...s.composer, again: false } });

/** The state with the draft sent or dropped: in the mode, ready for the next. */
const draftClosed = (s) => ({ composer: null, tool: commenting(s) ? 'comment' : s.tool });

/**
 * `draft` hung on what is drawn. On a flat view (`areaOf` of the still) that is
 * the area round every stroke, and round the area taken by hand before the first
 * (`from`, on the same sheet); with every stroke taken back it is that area again.
 * Elsewhere, and where the drawing is over another document or a build that has
 * left, it hangs where it did. `drawn` says the area is the strokes'.
 */
function hungOnDrawing(draft, doc) {
  const { still, items, from } = draft.drawing;
  if (!still.areaOf || draft.drawing.doc !== draft.doc) return draft;
  if (!items.length) return from ? { ...draft, ...from, drawn: false } : draft;
  const box = drawnBox(items);
  const { left, top } = still.rect;
  const place = still.areaOf({ left: box.left - left, top: box.top - top,
    right: box.right - left, bottom: box.bottom - top });
  if (!place) return draft;
  if (from && from.sheet === place.sheet) {
    const [[x1, y1, w1, h1], [x2, y2, w2, h2]] = [from.area, place.area];
    const [x, y] = [Math.min(x1, x2), Math.min(y1, y2)];
    place.area = [x, y, Math.max(x1 + w1, x2 + w2) - x, Math.max(y1 + h1, y2 + h2) - y];
    if (place.items) place.items = [...new Set([...(from.items || []), ...place.items])];
  }
  return { ...docDraft(doc, place, draft), again: draft.again, drawn: true };
}

/** The pencil and the ink as Comment is pressed: on a touch screen the pencil is
 *  in hand at once, whose tap leaves a dot where a click would pin. */
export const firstPen = () => (touchScreen() ? { ...FIRST_PEN, tool: 'pen' } : FIRST_PEN);

/** Whether the bar's Comment works over document `doc`. Not over markdown on a
 *  narrow window: its place is a passage, taken as a mouse lets go of it. */
export const armable = (doc, narrow) => COMMENTABLE.has(doc.type) && !(narrow && doc.type === 'markdown');

/** How to take a comment's place on document `doc`, or with none on the model:
 *  what the toast says as Comment is pressed. */
export function armHint(doc) {
  if (touchScreen() && !(doc && doc.type === 'markdown')) {
    return doc && doc.type === CLIP_TYPE ? 'Draw with a finger' : 'Draw with a finger, two fingers move the view';
  }
  return doc ? COMMENTABLE.get(doc.type) : 'Click a spot on the model to pin the task';
}

/** Give the composer's textarea, the ref `box`, the keyboard as a draft opens —
 *  but not under a finger that draws with `pen`: the keyboard on the screen
 *  would cover the drawing. */
export function typeInto(box, pen) {
  if (box.current && !(touchScreen() && DRAW_TOOLS.includes(pen.tool))) box.current.focus();
}

/** The composer's width in pixels. Over a clip it is as narrow as its row of
 *  buttons lets it be, to stand beside the upright picture and its slider with
 *  the rail open. */
const composerWidth = (clip) => (clip ? 336 : 400);
/** The composer's distance from the stage's right edge. */
const COMPOSER_RIGHT = 16;

/** Is the draft about what is on screen: the document `docOpen`, or with none
 *  the model? */
const composerHere = (composer, docOpen) => !!composer && (composer.doc
  ? !!docOpen && COMMENTABLE.has(docOpen.type) && docOpen.file === composer.doc : !docOpen);

/** The draft's drawing if it was made on the view on screen — the document
 *  `docOpen`, or with none the model's view `view` — and the draft is shown
 *  over it, else null. A cleared one, which Undo brings back, is one too. */
const drawingOn = (composer, docOpen, view) => {
  const drawing = composerHere(composer, docOpen) && composer.drawing;
  if (!drawing) return null;
  return (docOpen ? drawing.doc === docOpen.file : !drawing.doc && drawing.view === view) ? drawing : null;
};

/** That drawing with strokes on it: the one on screen, over a still of the
 *  view. */
export const drawingHere = (composer, docOpen, view) => {
  const drawing = drawingOn(composer, docOpen, view);
  return drawing && drawing.items.length ? drawing : null;
};

/** The open document's frame: what its view told the page it can do
 *  (`tools`, `onTools` in DocumentView.jsx), else null. `draft`, the comment
 *  the frame is sent with, for a view whose frame shows its place
 *  (ClipView.jsx); none for a frame saved on its own. */
export function docFrame(tools, draft) {
  if (!tools) return Promise.resolve(null);
  return Promise.resolve().then(() => tools.frame(draft)).catch((error) => {
    console.warn('frame', error);
    return null;
  });
}

/** The element that frame fills on screen (`face` in DocumentView.jsx), else null. */
export const docFace = (tools) => (tools && tools.face ? tools.face() : null);

/**
 * What a comment on `build` (its meta.json) is posted under, after the
 * project: its commit, and on the draft of a variant other than the default
 * that variant's slot, `v/<variant>/dev` — a bare `dev` is the default
 * variant's. The slot of a variant is reached only by its address, so the
 * address says which (`PAGE.variant`).
 */
export const commentTarget = (build) => (
  build.commit === 'dev' && PAGE.variant
    ? `${VARIANT_SEGMENT}/${encodeURIComponent(PAGE.variant)}/dev` : build.commit);

/**
 * The composer's draft, sent: the one Send of both pages. `build` is the
 * build on screen (its meta.json), `token` the reader's, `frame(draft)` the
 * frame on screen to send with the draft — a blob, or null — `face(draft)` the
 * element that frame fills on screen, or nothing, and `camera()` the model's
 * camera, which a draft on the model carries.
 */
export async function sendDraft(page, { build, token, frame, face, camera }) {
  const c = page.state.composer;
  if (!c || !build) return;
  // One comment at a time — the composer's one refusal.
  //
  // This spans the frame grab, its upload, the POST and the refetch, and the
  // composer keeps its text until the write clears it, so a reader may press
  // Send again. The hub cannot tell posts apart (no idempotency key, no
  // deduplication in src/comments.py), so each press would add a row to the
  // agent's queue.
  //
  // A refusal, not a queue: a second press is the same draft. Lowered in the
  // `finally` below, on error paths too, so a refused comment can be resent.
  if (page.state.sending) return;
  // Refused here rather than only by the hub, since step 0 put the write
  // behind the token. Not a security check — the hub's is — but the difference
  // between "you are not signed in" and a 403 arriving after the photo has
  // been uploaded and the frame grabbed. The composer cannot normally be open
  // without a token, because clearing one closes it; what this covers is the
  // token going away between opening the composer and pressing Send.
  if (!token) { page.toast('Add the token to comment'); return; }
  const text = (c.text || '').trim();
  if (!text) { page.toast('Write something first'); return; }

  // RAISED BEFORE THE FIRST AWAIT and after the refusals above, which return
  // without sending anything: a flag raised on a press that did nothing would
  // take the button out of service for a request that was never made.
  page.setState({ sending: true });
  try {
    // The hub's comment schema is closed — src/comments.py keeps `text`, `view`,
    // `part`, `key`, `published`, `point`, `normal`, `frame`, `camera` and a
    // document's place (`doc`, `sheet`, `area`, `items`, `layer`, `quote`,
    // `moment`) and DROPS everything else without saying so — so the
    // measurement rides in the text, where the agent will actually read it,
    // rather than in a field discarded on the way in.
    const extra = [];
    if (c.meas) extra.push(`measured: ${c.meas}`);
    // Where the hub holds a proposal, a pointer to it. The document is not
    // copied into the comment: the hub keeps one proposal per project and the
    // client prints it to the agent (`hammerola proposal`), so a copy would
    // be redundant and go stale.
    //
    // From what the page knows, not a second request: `proposalStands` is the
    // load's answer kept current by the model page's writes.
    if (page.state.proposalStands) {
      extra.push('a proposal stands on this project '
                 + '— `hammerola proposal` reads it');
    }

    const body = extra.length ? `${text}\n\n${extra.join('\n')}` : text;
    const form = new FormData();
    // A draft on a document (`docDraft`) hangs on its place there and on no
    // view or camera of the model; the place's fields its kind does not
    // have are undefined, and left out.
    form.append('comment', JSON.stringify(c.doc ? {
      text: body,
      doc: c.doc,
      frame: c.frame,
      sheet: c.sheet,
      area: c.area,
      items: c.items,
      layer: c.layer,
      quote: c.quote,
      moment: c.moment,
      part: c.docPart || undefined,
      point: c.point,
      normal: c.normal,
      published: build.published || null,
      view: null,
      camera: null,
    } : {
      text: body,
      view: page.state.view,
      part: c.partId || null,
      // The anchor that outlives this build: `part` is a path in this
      // revision's tree, which a rebuild may renumber; the catalogue key is
      // the part's identity, used to put the pin back on a later build.
      key: c.key || null,
      // WHICH BUILD THE COORDINATE WAS TAKEN ON — not necessarily the build the
      // slot holds when this request lands, since `dev` can rebuild while the
      // reader is still typing, and only this page knows which one it is showing.
      published: build.published || null,
      point: c.p || null,
      // Which way the comment's arrow stands out of the face at that point.
      normal: c.n || null,
      // Both in the frame of the solid `part` names (the model page's `PLACE`
      // handler), so they are a place on it in every view of this build.
      frame: 'part',
      camera: camera(),
    }));
    // Whether the drawing is over the view this comment is about, on a clip over
    // the same moment: read with the view posted above, before anything is
    // waited for.
    const onItsView = c.drawing && (c.doc
      ? c.drawing.doc === c.doc && (!c.moment || c.drawing.moment === c.moment.at)
      : !c.drawing.doc && c.drawing.view === page.state.view);
    // The attachments, and the only place any is shrunk (shrink.js):
    // upload size, not encoding (7–90 ms) or the hub (5–45 ms), dominates the
    // wait on Send.
    //
    // The name is built from the blob's own type. The hub identifies uploads
    // by magic bytes and ignores the name (`sniff_image`, src/comments.py),
    // but `shot.png` on a re-encoded WebP would mislead whoever debugs it. A
    // blob with no type gets the bare stem.
    const named = (stem, blob) => {
      const kind = /^image\/([a-z0-9+.-]+)$/i.exec(blob.type || '');
      return kind ? `${stem}.${kind[1].toLowerCase()}` : stem;
    };
    if (c.photo) {
      const photo = await shrink(c.photo,
                                 { maxSide: PHOTO_MAX_SIDE, quality: PHOTO_QUALITY });
      form.append('photo', photo, named('photo', photo));
    }
    // One picture of the view: with a drawing, the frame it was made over with its
    // strokes; without one, or when it did not render, the bare frame. A drawing
    // over another view, another moment of a clip or a build that has left does
    // not show the place the comment names, so the bare frame goes with it.
    const drawn = c.drawing && c.drawing.items.length && await exportDrawing(c.drawing);
    if (drawn) {
      const drawing = await shrink(drawn, { maxSide: SHOT_MAX_SIDE, quality: SHOT_QUALITY });
      form.append('drawing', drawing, named('drawing', drawing));
    }
    const grabbed = drawn && onItsView ? null : await frame(c);
    if (grabbed) {
      const under = face(c);
      const shot = await shrink(grabbed,
                                { maxSide: SHOT_MAX_SIDE, quality: SHOT_QUALITY, grounds: under ? groundsOf(under) : [] });
      form.append('shot', shot, named('shot', shot));
    }

    // The token `askHub` sends has been required by the hub since step 0, and
    // is checked there before the body is parsed at all — so it is what makes
    // this a comment rather than a 403, with the whole upload already spent.
    const { response, error } = await askHub(
      `/api/v1/comments/${PAGE.pid}/${commentTarget(build)}`, token,
      { method: 'POST', body: form });
    if (error) {
      console.error('comment', error);
      page.toast(HUB_UNREACHABLE);
      return;
    }
    // FIXED SENTENCES RATHER THAN THE HUB'S OWN MESSAGE: nothing on these pages
    // should be in the habit of putting a response body on the screen. The
    // longest list here, because this is the request that can be refused for
    // reasons the reader can act on; 403 is not among them here, since
    // `hubTrouble` answers it itself: with the hub's own sentence for an account
    // whose role is `read`, and as a refused token for any other 403.
    const said = hubTrouble(response, 201, {
      404: 'This build is no longer available',
      413: 'Too large — try a smaller photo',
      422: 'The hub refused this comment. Is the photo a JPEG, PNG or WebP?',
      429: 'Too many comments from here. Try again in a few minutes.',
    }[response.status] || 'Could not send the comment');
    if (said) { page.toast(said); return; }

    // The queue is refetched rather than guessed at, so the rail shows the
    // record the hub stored, with the id, stamp and status the agent sees.
    // Not on a narrow window, where the rail would cover the view.
    page.set({ ...draftClosed(page.state), ...(!page.state.narrow && { rail: true }) });
    page.toast('Sent to the agent — a rebuild will follow');
    await page.loadFeed(true);
  } finally {
    // Every exit, including the throw `compSend` catches: a flag left up would
    // disable Send for good.
    //
    // This puts it after the silent refetch, so the flag outlives the composer
    // by one GET; a new composer opened in that window starts with Send spent.
    // Accepted: the window is short, and one lowering point is required.
    page.setState({ sending: false });
  }
}

/**
 * What a document drawn by DocumentView.jsx is handed for the page's
 * comments (its `comment`, on a type in `COMMENTABLE`): whether the Comment
 * tool is armed on it (`on`), the marks of the open comments on documents and
 * of the draft, each with its place in the comment's own fields and lit
 * (`active`) when it is the draft or the rail has it open, and the doors back:
 * a place taken (`onArea`, the page's `docArea`), a mark clicked (`onMarker`,
 * which lights its row and opens the rail; the draft's names no comment), the
 * place a row asked for shown (`onFocused`), and by a document's file the ids
 * of the comments on it that it, open, found no place for (`onLost`).
 */
export function docComment(s, { on, docArea, set, setState }) {
  return {
    on,
    marks: [
      ...s.feed.filter((r) => r.status !== 'resolved' && r.doc),
      ...(s.composer && s.composer.doc ? [{ ...s.composer, part: s.composer.docPart, id: DRAFT_MARK }] : []),
    ].map(({ id, doc, sheet, area, part, point, normal, quote, moment }) => ({
      id, doc, sheet: sheet || null, area: area || null, part: part || null, point: point || null,
      normal: normal || null, quote: quote || null, moment: moment || null,
      active: id === DRAFT_MARK || id === s.activePin,
    })),
    onArea: docArea,
    onMarker: (id) => {
      if (id !== DRAFT_MARK) set({ activePin: id, rail: true });
    },
    focus: s.docFocus || null,
    onFocused: () => setState({ docFocus: null }),
    onLost: (file, ids) => setState((now) => ({ docLost: { ...now.docLost, [file]: ids } })),
  };
}

/**
 * The values of the strip and the drawing layer (DrawLayer.jsx). `model` is
 * the model as a surface, `{ frame, face, place }`, or null on a page with
 * none; `compared` says its scene is a comparison's; `here` that the composer
 * is shown over this view; `focusText` gives its textarea the keyboard, which it
 * has after each act of drawing as after a click, so that what is typed is the
 * comment and never a key of the view under the drawing, and does nothing on a
 * touch screen (`typeInto`).
 */
function drawView(s, { viewer, docOpen, tools, model, compared, here, set, setState, focusText, toast }) {
  // What can be drawn on: a view with a frame, markdown having none.
  const surface = docOpen
    ? (COMMENTABLE.has(docOpen.type) && tools && tools.face ? { ...tools, doc: docOpen.file, view: null } : null)
    : model && { ...model, doc: null, view: s.view };
  const usable = !viewer && !!surface && !s.picture && !compared;
  const stripOn = usable && (s.tool === 'comment' || here);
  const standing = usable ? drawingOn(s.composer, docOpen, s.view) : null;
  const shown = usable ? drawingHere(s.composer, docOpen, s.view) : null;
  // A comment has one drawing, over one view: while its strokes stand, there is
  // none to begin over another.
  const drawing = s.composer && s.composer.drawing && s.composer.drawing.items.length ? s.composer.drawing : null;
  const elsewhere = !!drawing && !shown;
  // Over no view at all since the build it was made over left (`leaveBuild` in
  // HammerolaViewer.jsx): with no view to go back to, Clear takes it off here.
  const orphan = elsewhere && !drawing.doc && !drawing.view;
  const inHand = stripOn && DRAW_TOOLS.includes(s.pen.tool) && !elsewhere;
  const change = (fn) => setState((now) => {
    const before = now.composer && now.composer.drawing;
    if (!before) return null;
    const next = fn(before);
    const draft = hungOnDrawing({ ...now.composer, drawing: next }, docOpen);
    return { composer: next.past.length ? draft : { ...draft, drawing: null } };
  }, focusText);
  // The first stroke. With no composer over this view, a view that is not flat is
  // asked what the stroke lies on as a click would ask it, and the draft that
  // makes gets the drawing; where it finds nothing, the draft is tied to nothing.
  const start = ({ drawing: first, points }) => {
    const before = s.composer;
    if (!here && surface.place) surface.place({ points });
    setState((now) => {
      const loose = () => (docOpen ? docDraft(docOpen, {}, before) : {
        part: 'model', partId: null, key: null, p: null, n: null, meas: null,
        text: before ? before.text : '', photo: before ? before.photo : null,
      });
      const draft = here || now.composer !== before ? now.composer : loose();
      if (!draft) return null;
      const from = draft.area && !draft.drawn ? { area: draft.area, sheet: draft.sheet, items: draft.items } : null;
      return { composer: hungOnDrawing({ ...draft, again: commenting(s), drawing: { ...first, from } }, docOpen) };
    }, focusText);
    // The tool goes down as it does with any draft, through the write the
    // viewport hears.
    set({ tool: null });
  };
  return {
    stripOn,
    // What the toast is lifted by to stand over it (`toastStyle`).
    stripRoom: !stripOn ? 0 : s.narrow ? 98 : touchScreen() ? 56 : 46,
    stripClip: !!docOpen && docOpen.type === CLIP_TYPE,
    pen: elsewhere ? { ...s.pen, tool: 'point' } : s.pen,
    pointOff: !!shown,
    pensOff: elsewhere && (orphan ? 'This comment has a drawing over the previous build: Clear it to draw again'
      : 'This comment already has a drawing, on another view'),
    undoOff: !standing,
    clearOff: !standing && !orphan,
    focusText,
    pickTool: (tool) => {
      setState({ pen: { ...s.pen, tool } });
      if (tool === 'point') set({ tool: 'comment' });
    },
    pickInk: (ink) => setState({ pen: { ...s.pen, ink } }),
    penUndo: () => change(undo),
    penClear: () => change(clear),
    drawLayer: usable && (shown || inHand) ? {
      z: docOpen ? 16 : 5,
      pen: s.pen,
      drawing: shown,
      undoable: !!standing,
      surface,
      focusText,
      onStart: start,
      onChange: change,
      onFail: (still) => {
        toast('Could not take the frame');
        setState((now) => (now.composer && now.composer.drawing && now.composer.drawing.still === still
          ? { composer: { ...now.composer, drawing: null } } : null));
      },
    } : null,
  };
}

/**
 * The composer's values, which `composerCard` draws, with those of the drawing
 * (`drawView`). `docOpen` is the document on screen, or null over the model;
 * `tools` what its view can do (`onTools` in DocumentView.jsx); `box` the ref of
 * its textarea; `sendComment` the page's Send.
 */
export function composerView(s, {
  viewer, docOpen, tools, model = null, compared = false, box, stop, set, setState, toast, sendComment,
}) {
  // The composer's Send, reached by the button and by Enter in the textarea.
  const send = () => sendComment().catch((error) => {
    console.error('comment', error);
    toast('Could not send the comment');
  });
  const here = !viewer && composerHere(s.composer, docOpen);
  const focusText = () => { if (box.current && !touchScreen()) box.current.focus(); };
  const clip = !!docOpen && docOpen.type === CLIP_TYPE;
  const slim = !!s.narrow || touchScreen();
  return {
    ...drawView(s, { viewer, docOpen, tools, model, compared, here, set, setState, focusText, toast }),
    // Shown over what the draft is about — the model, or the document it was
    // drawn on (`docDraft`), known by its file among the documents that take a
    // comment, since a schematic's BOM is under the schematic's file
    // (kicadbom.js) — and hidden, not unmounted, over anything else:
    // the draft comes back with it, sentence and all. Over a document it
    // stands above the bar's strip, which the bar's layer (18) keeps over it.
    // On a narrow window and on a touch screen it is one row in the place of the
    // page's bar, over it, and stands in a column with the drawing's strip, which
    // is where it stood without a draft and goes up as the text grows.
    composerRow: slim,
    stripCells: s.narrow ? 6 : 12,
    composerColumn: `position:absolute;left:8px;right:8px;bottom:${here ? 8 : clip ? 142 : 58}px;z-index:${here ? 19 : 16};display:flex;flex-direction:column;align-items:center;gap:${clip ? 88 : 4}px;pointer-events:none`,
    composerStyle: slim
      ? 'pointer-events:auto;box-sizing:border-box;width:100%;min-height:46px;align-items:flex-end;padding:3px;background:var(--card-bg);border:1px solid var(--line);border-radius:10px;box-shadow:0 4px 16px var(--shadow-soft);display:'
        + (here ? 'flex' : 'none')
      : `position:absolute;right:${COMPOSER_RIGHT}px;bottom:${docOpen ? 72 : 16}px;width:${composerWidth(clip)}px;background:var(--card-bg);border:1px solid var(--line);border-radius:10px;box-shadow:0 12px 40px var(--shadow);z-index:16;display:`
      + (here ? 'block' : 'none'),
    nextLabel: String(s.feed.length + 1),
    composerPart: s.composer ? s.composer.part : '',
    composerText: s.composer ? s.composer.text : '',
    compType: (e) => setState({ composer: { ...s.composer, text: e.target.value } }),
    // The frame rides along wherever `sendDraft` can take one: the model's
    // always, a document's only when its view can draw a frame (`tools`);
    // a markdown page has none.
    compFrameChipStyle: 'display:' + (s.composer && s.composer.doc && !tools ? 'none' : 'flex')
      + `;align-items:center;gap:5px;padding:4px 8px;background:var(--sunken-bg);border-radius:5px;font:400 10.5px ${MONO};color:var(--text-soft)`,
    compFrameText: s.composer && s.composer.drawing && s.composer.drawing.items.length
      ? 'frame with your drawing — attached automatically' : 'camera frame — attached automatically',
    compMeasChipStyle: 'display:' + (s.composer && s.composer.meas ? 'flex' : 'none') + `;align-items:center;gap:5px;padding:4px 8px;background:var(--warn-bg);border-radius:5px;font:500 10.5px ${MONO};color:var(--warn)`,
    compMeasText: (s.composer && s.composer.meas) || '',
    compMeasRemove: stop(() => setState({ composer: { ...s.composer, meas: null } })),
    compPhotoName: s.composer && s.composer.photo ? s.composer.photo.name : '',
    compPhoto: (e) => {
      const file = e.target.files && e.target.files[0];
      setState({ composer: { ...s.composer, photo: file || null } });
    },
    // A drawing of the rail shown large, which `composerCard` draws.
    shownDrawing: viewer ? null : s.shownDrawing,
    closeDrawing: () => setState({ shownDrawing: null }),
    compCancel: stop(() => set(draftClosed(s))),
    compSend: send,
    // Enter sends, Shift+Enter falls through to the textarea's own newline.
    compKey: (e) => {
      if (e.key !== 'Enter' || e.shiftKey) return;
      e.preventDefault();
      send();
    },
    // The press must be visible — the other half of the refusal in
    // `sendDraft`, as with `bannerSwitchStyle`. The send spans a frame grab,
    // an upload and two requests, and the composer keeps its draft until the
    // write clears it, so the label says what is happening and the washed
    // accent says the button is spent.
    compSendLabel: s.sending ? 'Sending…' : 'Send',
    compSendStyle: `padding:6px 14px;background:${s.sending ? 'var(--accent-muted)' : 'var(--accent)'};`
      + `color:var(--text-on-accent);border-radius:6px;font:600 12px ${SANS};`
      + `cursor:${s.sending ? 'default' : 'pointer'}`,
  };
}

/**
 * The rail's values, and those of the header's button that opens it: `open`
 * is whether the rail is open, `threads` and `openCount` the rows and the
 * count `feedView` answered.
 */
export function railView({ open, viewer, narrow, threads, openCount, stop, setState }) {
  return {
    // On a narrow window this is a row of the header's menu, which the header
    // shuts behind it (Header.jsx).
    railToggle: stop(() => setState({ rail: !open })),
    railBtnStyle: btn(false) + ';border:1px solid var(--line);background:var(--card-bg)' + (viewer ? ';display:none' : ''),
    // The two states differ by tone, not ink contrast. White on `--accent` is
    // 4.27:1 in both themes and cannot rise without moving the accent, and a
    // grey that looks faint on a light page stands out on a dark one. The
    // signal that carries across both themes at 17px is the disc turning blue;
    // each state gets an ink its own fill can be read with.
    //
    // So the resting pill is an ordinary chip: `--text-soft` on `--chip-bg`,
    // 6.51:1 in light, 8.36:1 in dark. (`--line-strong` under white is
    // 1.68:1 in light and 9.89:1 in dark, backwards in one theme.)
    railCountStyle: 'min-width:17px;height:17px;padding:0 5px;border-radius:9px;'
      + (openCount ? ON_ACCENT
                   : 'background:var(--chip-bg);color:var(--text-soft)')
      + `;display:flex;align-items:center;justify-content:center;font:600 10px ${MONO}`,
    openCount,
    // A COLUMN BESIDE THE PAGE'S STAGE, OR A SHEET OVER IT. 300px taken out of
    // the width is a third of a phone's screen, and what is left is the thing
    // the page exists to show — so on narrow the rail stops being a column and
    // covers it instead, the way the model page's tree already does. It is the
    // same panel either way: it opens and closes by the same button and holds
    // the same threads.
    railStyle: (narrow ? 'position:absolute;inset:0;z-index:20' : 'width:300px;flex:none')
      + ';background:var(--header-bg);border-left:1px solid var(--line);display:'
      + (open && !viewer ? 'flex' : 'none') + ';flex-direction:column;min-height:0',
    threads,
  };
}

/** The comments' icon: on the header's button, and on the row of the header's
 *  menu that stands for it on a narrow window (headmenu.jsx). */
export const COMMENT_ICON = (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M2 2.5h12v8.5H8.5L5.5 14v-3H2z" /></svg>
);

/** The header's button that opens the rail: the icon and the count of open
 *  comments, with the word in its tooltip. The menu's row on a narrow window
 *  spells the word out. */
export function commentsButton(v) {
  return (
    <div onClick={v.railToggle} title="Comments" style={css(v.railBtnStyle)}>
      {COMMENT_ICON}
      <span style={css(v.railCountStyle)}>{v.openCount}</span>
    </div>
  );
}

const icon = (shapes) => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4">{shapes}</svg>
);
const CAMERA = <><rect x="1.5" y="4" width="13" height="9.5" rx="1.5" /><circle cx="8" cy="8.7" r="2.6" /></>;
const PEN_TOOLS = [
  ['point', 'Point', icon(<path d="M3.5 2l9 6-4 .8-2 4.2z" />)],
  ['pen', 'Pencil', icon(<path d="M2.5 13.5l.8-3.2 8-8 2.4 2.4-8 8zM9.8 3.8l2.4 2.4" />)],
  ['line', 'Line', icon(<path d="M3 13L13 3" />)],
  ['rect', 'Rectangle', icon(<rect x="2" y="3.5" width="12" height="9" />)],
  ['oval', 'Oval', icon(<ellipse cx="8" cy="8" rx="6.2" ry="4.6" />)],
  ['text', 'Text', icon(<path d="M3 4.5v-2h10v2M8 2.5v11M6 13.5h4" />)],
];

/** The bar of the drawing's strip, from `drawView`'s values: one row, or with
 *  `fingers` cells a finger hits, `stripCells` in a row. */
function stripBar(v, fingers) {
  const dark = document.documentElement.dataset.theme === 'dark';
  const cell = fingers ? ';padding:0;justify-content:center' : '';
  const rule = fingers ? null : <div style={css(RULE)} />;
  const mark = (name) => `width:${fingers ? 20 : 14}px;height:${fingers ? 20 : 14}px;flex:none;border-radius:50%;border:1px solid var(--line-strong);background:${inkOf(name, dark)}`
    + (v.pen.ink === name ? ';box-shadow:0 0 0 2px var(--accent)' : '');
  return (
    <div onClick={v.focusText}
         style={css(FLOAT_BAR + (fingers ? `;display:grid;grid-template-columns:repeat(${v.stripCells},minmax(0,46px));grid-auto-rows:42px;align-items:stretch;gap:0;max-width:100%;touch-action:manipulation` : ''))}>
      {PEN_TOOLS.map(([tool, title, shape]) => (
        <React.Fragment key={tool}>
          {tool !== 'point' && v.pensOff
            ? <div title={v.pensOff} style={css(btn(false, false, false, true) + cell)}>{shape}</div>
            : <div title={title} onClick={() => v.pickTool(tool)}
                   style={css(btn(v.pen.tool === tool, false, tool === 'point' && v.pointOff) + cell)}>{shape}</div>}
          {tool === 'point' ? rule : null}
        </React.Fragment>
      ))}
      {rule}
      {INKS.map(({ name }) => (
        <div key={name} title={name} onClick={() => v.pickInk(name)}
             style={css(fingers ? 'display:flex;align-items:center;justify-content:center;cursor:pointer' : `${mark(name)};cursor:pointer;margin:0 3px`)}>
          {fingers ? <span style={css(mark(name))} /> : null}
        </div>
      ))}
      {rule}
      <div title="Undo" onClick={v.penUndo} style={css(quietBtn(v.undoOff) + cell)}>
        {icon(<path d="M5.5 3L2.5 6l3 3M2.5 6h7a4 4 0 010 8H7" />)}
      </div>
      <div onClick={v.penClear} style={css(quietBtn(v.clearOff) + cell)}>Clear</div>
    </div>
  );
}

/** The drawing's strip beside the composer's card, one bar above the page's (over
 *  a clip, above its time strip too). Its z-index is under an open card of the
 *  bar (17 and up), which opens upwards over the strip. It stands centred until
 *  the composer, open or not, would cover its end, and then clear of it; a stage
 *  too narrow for both leaves the strip its own width, `STRIP_ROOM`. */
const STRIP_ROOM = 555;
export function drawStrip(v) {
  const beside = COMPOSER_RIGHT + composerWidth(v.stripClip) + 12;
  return (
    <div data-draw-strip style={css(stripLayer(16, v.stripClip ? 142 : 58))}>
      <div style={css('flex:1')} />
      {stripBar(v, false)}
      <div style={css(`flex:1;min-width:min(${beside}px,calc(100% - ${STRIP_ROOM}px))`)} />
    </div>
  );
}

/** The file of the composer's photo of the print, picked under its label. */
const photoInput = (v) => (
  <input type="file" accept="image/jpeg,image/png,image/webp" onChange={v.compPhoto} style={{ display: 'none' }} />
);

/** The measurement the draft carries, with its cross. */
const measured = (v, tail) => (
  <span style={css(v.compMeasChipStyle + tail)}>&#8596; {v.compMeasText} <span onClick={v.compMeasRemove} style={css(DIM_CLICK)}>&#10005;</span></span>
);

const HINT_CLASS = 'hmr-comment-text';
// On one line, or a long part's name would make the empty field taller.
const ONE_LINE_HINT = `.${HINT_CLASS}::placeholder{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}`;

/** The composer in one row (`composerRow` of `composerView`): the text between the
 *  cross and the photo's button and Send. The text is 16px high: iOS Safari zooms
 *  the whole page to a field with a smaller one. */
function rowCard(v, box) {
  const cell = ';flex:none;width:38px;height:38px;padding:0;box-sizing:border-box;justify-content:center';
  return (
    <div onClick={(e) => e.stopPropagation()} style={css(v.composerStyle)}>
      <style>{ONE_LINE_HINT}</style>
      <span title="Cancel" onClick={v.compCancel} style={css(btn(false) + cell)}>&#10005;</span>
      {measured(v, ';flex:none;align-self:center')}
      <textarea
        ref={box}
        className={HINT_CLASS}
        rows={1}
        value={v.composerText}
        onChange={v.compType}
        onKeyDown={v.compKey}
        maxLength={MAX_COMMENT_CHARS}
        enterKeyHint="send"
        placeholder={v.composerPart ? `Task · ${v.composerPart}` : 'Task for the agent'}
        style={css(`flex:1;min-width:0;box-sizing:border-box;border:none;outline:none;resize:none;padding:8px 4px;font:400 16px/22px ${SANS};color:var(--text);field-sizing:content;max-height:140px;background:transparent`)}
      />
      <label title={v.compPhotoName ? `photo: ${v.compPhotoName}` : 'Photo of the print'} style={css(btn(!!v.compPhotoName) + cell)}>
        {icon(CAMERA)}
        {photoInput(v)}
      </label>
      <span onClick={v.compSend} style={css(`${v.compSendStyle};flex:none;height:38px;padding:0 14px;box-sizing:border-box;display:flex;align-items:center`)}>{v.compSendLabel}</span>
    </div>
  );
}

/** The composer as a card in the corner of the stage. */
function cornerCard(v, box) {
  return (
    <div onClick={(e) => e.stopPropagation()} style={css(v.composerStyle)}>
      <div style={css('display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line-soft)')}>
        <span style={css(`flex:none;width:20px;height:20px;border-radius:10px 10px 10px 3px;background:var(--accent);color:var(--text-on-accent);display:flex;align-items:center;justify-content:center;font:600 10.5px ${MONO}`)}>{v.nextLabel}</span>
        <span style={css(`font:600 12px ${SANS};white-space:nowrap`)}>Task for the agent</span>
        {/* Only when there IS a part: the separator belongs to the name,
            and a draft that lost its attachment to a revision swap would
            otherwise show a lone middle dot. */}
        {v.composerPart
          ? <span style={css(META_MONO_ONE_LINE)} title={v.composerPart}>&middot; {v.composerPart}</span>
          : null}
        <span style={css(FILL)} />
        <span onClick={v.compCancel} style={css(FAINT_CLICK)}>&#10005;</span>
      </div>
      <textarea
        ref={box}
        value={v.composerText}
        onChange={v.compType}
        onKeyDown={v.compKey}
        maxLength={MAX_COMMENT_CHARS}
        placeholder="e.g. gap here is 2.4 — make it 3"
        style={css(`width:100%;box-sizing:border-box;border:none;outline:none;resize:none;padding:10px 12px;font:400 12.5px/1.5 ${SANS};color:var(--text);height:64px;background:transparent`)}
      />
      <div style={css('display:flex;align-items:center;gap:6px;padding:0 12px 10px;flex-wrap:wrap')}>
        <span style={css(v.compFrameChipStyle)}>
          <svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5">{CAMERA}</svg>
          {v.compFrameText}
        </span>
        {measured(v, '')}
        <label style={css(`padding:4px 8px;border:1px dashed var(--line-strong);border-radius:5px;font:400 10.5px ${MONO};color:var(--text-muted);cursor:pointer`)}>
          {v.compPhotoName ? `photo: ${v.compPhotoName}` : '+ photo of the print'}
          {photoInput(v)}
        </label>
        <span style={css(FILL)} />
        <span onClick={v.compSend} style={css(v.compSendStyle)}>{v.compSendLabel}</span>
      </div>
    </div>
  );
}

/** The composer, from `composerView`'s values; `box` is the ref its textarea
 *  is focused through. The frame rides along by itself, the photo does not.
 *  Beside it, over the same stage: the drawing layer and its strip, and a
 *  drawing of the rail shown large. */
export function composerCard(v, box) {
  return (
    <>
      {v.drawLayer ? <DrawLayer {...v.drawLayer} /> : null}
      {v.shownDrawing ? <DrawingView src={v.shownDrawing} onClose={v.closeDrawing} /> : null}
      {v.composerRow ? (
        <div style={css(v.composerColumn)}>
          {v.stripOn ? <div data-draw-strip style={css('pointer-events:auto;max-width:100%')}>{stripBar(v, true)}</div> : null}
          {rowCard(v, box)}
        </div>
      ) : (
        <>
          {v.stripOn ? drawStrip(v) : null}
          {cornerCard(v, box)}
        </>
      )}
    </>
  );
}

/** A comment's drawing large over the stage, under the toast. ✕, a click
 *  beside it or Escape closes it; the Escape is the picture's alone
 *  (`escapeTaken`). */
export function DrawingView({ src, onClose }) {
  React.useEffect(() => {
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      onClose();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [onClose]);
  return (
    <div data-escape onClick={(e) => { e.stopPropagation(); onClose(); }}
         style={css('position:absolute;inset:0;z-index:70;display:flex;align-items:center;justify-content:center;background:var(--shadow)')}>
      <img src={src} alt="drawing" onClick={(e) => e.stopPropagation()}
           style={css('max-width:92%;max-height:92%;background:var(--paper-bg);border:1px solid var(--line);box-shadow:0 12px 40px var(--shadow)')} />
      <span title="Close" style={css(`position:absolute;top:10px;right:14px;padding:4px 9px;border-radius:6px;background:var(--card-bg);${FAINT_CLICK}`)}>&#10005;</span>
    </div>
  );
}

/** The rail, from `railView`'s values: the whole project queue, so nothing in
 *  it has to explain what it is not showing. Each row says where it hangs on
 *  the build in view instead (`feedView`). */
export function commentRail(v) {
  return (
    <div style={css(v.railStyle)}>
      <div style={css('flex:none;display:flex;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line-soft)')}>
        <span style={css(HEAD_SANS)}>Comments</span>
        <span style={css(FILL)} />
        <span onClick={v.railToggle} style={css('color:var(--text-faint);cursor:pointer;font-size:14px')}>&#10005;</span>
      </div>
      <div style={css('flex:1;overflow:auto;padding:10px;display:flex;flex-direction:column;gap:10px')}>
        {v.threads.map((c) => (
          <div key={c.key} onClick={c.onOpen} style={css(c.style)}>
            <div style={css(ROW)}>
              <span style={css(c.pinStyle)}>{c.label}</span>
              {/* A long part name wraps and the time stays on one line: cut
                  by an ellipsis instead, two parts that differ only in their
                  ending (`…_ddbb77`, `…_888888`) would read the same. It
                  breaks at any character, so each line is filled: wrapped at
                  its hyphen, `WB-T507_…` left `WB-` alone on the first line. */}
              <span style={css(`flex:1;min-width:0;word-break:break-all;font:500 11.5px ${MONO};color:var(--text)`)}>{c.part}</span>
              <span style={css(`flex:none;white-space:nowrap;font:400 10.5px ${MONO};color:var(--text-muted)`)}>{c.time}</span>
            </div>
            <div style={css(`font:400 12px/1.5 ${SANS};color:var(--text);margin:7px 0 8px`)}>{c.text}</div>
            {c.drawing ? (
              <img src={c.drawing} alt="drawing" loading="lazy" onClick={c.onDrawing}
                   style={css('display:block;width:100%;max-height:120px;box-sizing:border-box;object-fit:contain;background:var(--paper-bg);border:1px solid var(--line);border-radius:5px;margin-bottom:8px')} />
            ) : null}
            <div style={css(c.saysStyle)}>{c.says}</div>
            <div style={css('display:flex;align-items:center;gap:10px;margin-top:8px')}>
              <span onClick={c.onResolve} title={c.resolveTitle || undefined}
                    style={css(`font:500 10.5px ${MONO};color:var(--text-muted);` + (c.resolved ? IDLE : 'cursor:pointer')
                      + (c.resolveLocked ? `;${LOCKED}` : ''))}>
                {c.resolved ? 'processed' : 'mark processed'}
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
