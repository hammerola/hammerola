// The layer a comment's drawing is made on: over the page's stage, above the
// view and under the composer (`composerCard` in comments.jsx mounts it, on
// both pages).
//
// The first press holds the view still (`hold`), asks it for its frame and for
// the element the frame fills on screen (`face`). The frame is shown as a still
// where that element stands and the strokes over it, so what is sent is what was
// seen, whatever happens to the view underneath. The drawing is
// `{ view, doc, moment, size, still, items, past }` (sketch.js): `moment` the
// second of a clip it is over, `size` the layer's when it was begun, which it
// keeps under a resized window or a phone turned, shown smaller where the layer
// has no room for it (`fit`), and `still` the frame's
// `rect`, the `grounds` seen through it, `ready`, a promise of its picture, or of
// null if it did not come, and on a flat view `areaOf`, which turns a box on the
// frame into the comment's place (`areas` in DocumentView.jsx).
//
// A finger draws. Two move and zoom the view, as they do with no pencil in hand,
// while there is no drawing: what they do is passed to it as the wheel events of
// a touchpad, which every view zooms and pans by.

import React from 'react';

import {
  add, DRAW_TOOLS, inkOf, LINE_WIDTH, ovalOf, RIM_WIDTH, rimOf, strokePoints, TEXT_SIZE, undo,
} from './sketch.js';
import { css } from './style.jsx';
import { typingTarget } from './viewport/holdkey.js';
import { PINCH_DELTA_PER_E_FOLD } from './viewport/options.js';

/** The font of a text on the paper, on screen and in the picture sent. */
const FONT = `bold ${TEXT_SIZE}px system-ui, sans-serif`;

/** The path of a stroke that is not a text. */
function trace(context, item) {
  context.beginPath();
  if (item.kind === 'pen') {
    // A press without movement is a dot: a line of no length draws nothing.
    if (item.points.length === 1) context.arc(...item.points[0], 0.1, 0, 2 * Math.PI);
    else for (const point of item.points) context.lineTo(...point);
    return;
  }
  const [x0, y0] = item.from;
  const [x1, y1] = item.to;
  if (item.kind === 'line') {
    context.moveTo(x0, y0);
    context.lineTo(x1, y1);
  } else if (item.kind === 'rect') {
    context.rect(x0, y0, x1 - x0, y1 - y0);
  } else {
    const { x, y, rx, ry } = ovalOf(item);
    context.ellipse(x, y, rx, ry, 0, 0, 2 * Math.PI);
  }
}

/**
 * `drawing` painted into `context` at `scale` canvas pixels to the CSS one: the
 * page's ground, the still at its rectangle on its own grounds, the strokes, each
 * over its rim. Without `picture`, the still's, everything under the strokes is
 * left clear for the live view to show. One function for the screen and for the
 * picture sent.
 */
export function paintDrawing(context, { size, still, items }, picture, scale) {
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.clearRect(0, 0, ...size);
  if (picture) {
    context.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--page-bg').trim();
    context.fillRect(0, 0, ...size);
    const { left, top, width, height } = still.rect;
    for (const ground of still.grounds) {
      context.fillStyle = ground;
      context.fillRect(left, top, width, height);
    }
    context.drawImage(picture, left, top, width, height);
  }
  context.lineCap = 'round';
  context.lineJoin = 'round';
  context.font = FONT;
  context.textBaseline = 'top';
  for (const item of items) {
    context.strokeStyle = rimOf(item.ink);
    if (item.kind === 'text') {
      context.lineWidth = 2 * RIM_WIDTH;
      context.strokeText(item.text, ...item.at);
      context.fillStyle = item.ink;
      context.fillText(item.text, ...item.at);
      continue;
    }
    trace(context, item);
    context.lineWidth = LINE_WIDTH + 2 * RIM_WIDTH;
    context.stroke();
    context.strokeStyle = item.ink;
    context.lineWidth = LINE_WIDTH;
    context.stroke();
  }
}

/** The backgrounds seen through `face`, the farthest first, its own last: the
 *  canvases of the model, the 3D board and the Gerbers are clear. */
export function groundsOf(face) {
  const grounds = [];
  for (let element = face; element; element = element.parentElement || element.getRootNode().host) {
    grounds.unshift(getComputedStyle(element).backgroundColor);
  }
  return grounds;
}

/** A frame's blob as a canvas, the bitmap closed (rule 5 of shrink.js). */
async function pictureOf(blob) {
  const bitmap = await createImageBitmap(blob);
  try {
    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    canvas.getContext('2d').drawImage(bitmap, 0, 0);
    return canvas;
  } finally {
    bitmap.close();
  }
}

/** The drawing as a PNG at the screen's pixel ratio, or null: a drawing that
 *  does not render costs the picture, not the comment. */
export async function exportDrawing(drawing) {
  try {
    const picture = await drawing.still.ready;
    if (!picture) return null;
    const ratio = window.devicePixelRatio || 1;
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = drawing.size.map((side) => Math.round(side * ratio));
    paintDrawing(canvas.getContext('2d'), drawing, picture, ratio);
    return await new Promise((resolve) => { canvas.toBlob(resolve, 'image/png'); });
  } catch (error) {
    console.warn('drawing', error);
    return null;
  }
}

/** The element under the client point, through open shadow roots. */
function deepestAt(x, y) {
  let element = document.elementFromPoint(x, y);
  while (element && element.shadowRoot) {
    const inner = element.shadowRoot.elementFromPoint(x, y);
    if (!inner || inner === element) break;
    element = inner;
  }
  return element;
}

/**
 * Props: `z`, the layer's z-index; `pen`, `{ tool, ink }`; `drawing`, the
 * draft's drawing made on this view, or null; `undoable`, whether there is a
 * step of it to take back, as there is of a cleared one, whose `drawing` is
 * null; `surface`, the view under the layer, `{ view, doc, hold, frame, face, areas, moment }`;
 * `onStart({ drawing, points })`, the first stroke, with its points in client
 * pixels; `onChange(fn)`, the drawing replaced with `fn` of it; `onFail(still)`, the frame of `still` did not come; `focusText`, the
 * keyboard given back to the composer where neither of the first two does it.
 */
export default class DrawLayer extends React.Component {
  constructor(props) {
    super(props);
    // `begun`: the drawing of a first stroke not yet released; `live`: the
    // stroke under the pointer; `typing`: `{ at, ink, value }` of the text
    // being written; `loaded`: the still's picture, once it has come.
    this.state = { begun: null, live: null, typing: null, loaded: null };
    this.layer = React.createRef();
    this.sheet = React.createRef();
    // What holds the sheet and the text being written, shrunk as one.
    this.desk = React.createRef();
    // The pointer drawing `live`, and both as they stand ahead of a render.
    this.pointer = null;
    this.live = null;
    // The fingers on the layer: by pointer id, the client point of each.
    this.fingers = new Map();
    this.typing = null;
    this.begun = null;
    // Whether the drawing has changed since a text was typed in the composer:
    // whose the undo chord is while the composer has the keyboard.
    this.drew = false;
    this.onKey = (event) => this.key(event);
    this.onInput = () => { if (!this.typing) this.drew = false; };
    this.onWheel = (event) => this.wheel(event);
  }

  componentDidMount() {
    window.addEventListener('keydown', this.onKey, true);
    window.addEventListener('input', this.onInput, true);
    // Not React's `onWheel`, which is passive and cannot keep the page from zooming.
    this.layer.current.addEventListener('wheel', this.onWheel, { passive: false });
    this.sized = new ResizeObserver(() => this.paint());
    this.sized.observe(this.layer.current);
    this.watch();
    this.paint();
  }

  componentDidUpdate(prev) {
    if (prev.drawing !== this.props.drawing) this.drew = true;
    this.watch();
    this.paint();
  }

  componentWillUnmount() {
    this.gone = true;
    this.sized.disconnect();
    window.removeEventListener('keydown', this.onKey, true);
    window.removeEventListener('input', this.onInput, true);
    this.layer.current.removeEventListener('wheel', this.onWheel);
  }

  /** The drawing on the layer: the draft's, or one being begun. */
  drawing() {
    return this.props.drawing || this.begun;
  }

  /** The still's picture asked after, once per still. */
  watch() {
    const drawing = this.drawing();
    if (!drawing || drawing.still === this.watched) return;
    const { still } = drawing;
    this.watched = still;
    still.ready.then((picture) => {
      if (!this.gone) this.setState({ loaded: { still, picture } });
    });
  }

  /** The scale the drawing is shown at: whole on the layer, never enlarged. */
  fit() {
    const drawing = this.drawing();
    if (!drawing) return 1;
    const { clientWidth, clientHeight } = this.layer.current;
    return Math.min(1, clientWidth / drawing.size[0], clientHeight / drawing.size[1]) || 1;
  }

  paint() {
    this.desk.current.style.transform = `scale(${this.fit()})`;
    const canvas = this.sheet.current;
    const context = canvas && canvas.getContext('2d');
    if (!context) return;
    const drawing = this.drawing();
    const size = drawing ? drawing.size : [this.layer.current.clientWidth, this.layer.current.clientHeight];
    const ratio = window.devicePixelRatio || 1;
    [canvas.width, canvas.height] = size.map((side) => Math.round(side * ratio));
    [canvas.style.width, canvas.style.height] = size.map((side) => `${side}px`);
    if (!drawing) return;
    const { loaded } = this.state;
    const items = this.live ? [...drawing.items, this.live] : drawing.items;
    paintDrawing(context, { ...drawing, items }, loaded && loaded.still === drawing.still ? loaded.picture : null,
      ratio);
  }

  /** A drawing to draw on: the one standing, or a new one with the view held
   *  and its frame asked for. */
  begin() {
    if (this.drawing()) return;
    const { surface, onFail } = this.props;
    if (surface.hold) surface.hold();
    const layer = this.layer.current;
    const at = layer.getBoundingClientRect();
    const face = surface.face();
    const box = face.getBoundingClientRect();
    const ready = Promise.resolve()
      .then(() => surface.frame())
      .then((blob) => (blob ? pictureOf(blob) : null))
      .catch((error) => {
        console.warn('frame', error);
        return null;
      });
    const still = {
      rect: { left: box.left - at.left, top: box.top - at.top, width: box.width, height: box.height },
      grounds: groundsOf(face),
      ready,
      areaOf: surface.areas && surface.areas(),
    };
    this.begun = { view: surface.view, doc: surface.doc, moment: surface.moment && surface.moment().at,
      size: [layer.clientWidth, layer.clientHeight], still, items: [], past: [] };
    this.setState({ begun: this.begun });
    ready.then((picture) => {
      if (picture) return;
      if (this.drawing() && this.drawing().still === still) this.drop();
      onFail(still);
    });
  }

  /** The drawing being begun let go, and the stroke on it. */
  drop() {
    this.begun = null;
    this.live = null;
    this.pointer = null;
    this.setState({ begun: null, live: null });
  }

  /** `item` put on the drawing; a first one hands the drawing to the page. */
  finish(item) {
    const { drawing, onStart, onChange } = this.props;
    if (drawing) {
      onChange((now) => add(now, item));
      return;
    }
    if (!this.begun) return;
    const first = add(this.begun, item);
    const at = this.layer.current.getBoundingClientRect();
    const points = strokePoints(item).map(([x, y]) => [x + at.left, y + at.top]);
    this.drop();
    onStart({ drawing: first, points });
  }

  /** The event's point on the drawing, clamped to it: a layer grown since the
   *  drawing was begun is wider than what is painted and sent. */
  point(event) {
    const at = this.layer.current.getBoundingClientRect();
    const [width, height] = this.drawing().size;
    const scale = this.fit();
    const clamp = (value, side) => Math.min(side, Math.max(0, value / scale));
    return [clamp(event.clientX - at.left, width), clamp(event.clientY - at.top, height)];
  }

  down(event) {
    const { tool, ink } = this.props.pen;
    if (event.pointerType === 'touch') {
      // The first finger down: none whose release was missed is still there.
      if (event.isPrimary) this.fingers.clear();
      this.fingers.set(event.pointerId, [event.clientX, event.clientY]);
      if (this.fingers.size > 1) {
        // A pinch, and the stroke its first finger began is not one.
        this.release();
        return;
      }
    }
    // A text takes its place on the click (`click`): the press alone moves the
    // keyboard to the layer, which blurs, and so puts, a text already open.
    if (event.button !== 0 || tool === 'text' || !DRAW_TOOLS.includes(tool)) return;
    event.preventDefault();
    this.layer.current.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    this.begin();
    const at = this.point(event);
    const color = inkOf(ink, document.documentElement.dataset.theme === 'dark');
    this.pointer = event.pointerId;
    this.live = tool === 'pen' ? { kind: tool, ink: color, points: [at] }
      : { kind: tool, ink: color, from: at, to: at };
    this.setState({ live: this.live });
  }

  move(event) {
    if (this.fingers.has(event.pointerId)) {
      const was = this.span();
      this.fingers.set(event.pointerId, [event.clientX, event.clientY]);
      if (was) this.pinch(was, this.span());
    }
    if (event.pointerId !== this.pointer) return;
    const at = this.point(event);
    this.live = this.live.kind === 'pen' ? { ...this.live, points: [...this.live.points, at] }
      : { ...this.live, to: at };
    this.setState({ live: this.live });
  }

  /** The stroke released: a press without movement is a dot of the pencil and
   *  nothing of a shape. */
  up(event) {
    this.fingers.delete(event.pointerId);
    if (event.pointerId !== this.pointer) return;
    const item = this.live;
    this.pointer = null;
    this.live = null;
    this.setState({ live: null });
    if (item.kind !== 'pen' && item.from[0] === item.to[0] && item.from[1] === item.to[1]) {
      this.drop();
      this.props.focusText();
    } else {
      this.finish(item);
    }
  }

  cancel(event) {
    this.fingers.delete(event.pointerId);
    if (event.pointerId !== this.pointer) return;
    this.release();
  }

  /** The stroke under the pointer let go, and the drawing it began. */
  release() {
    if (this.pointer === null) return;
    this.pointer = null;
    this.live = null;
    this.setState({ live: null });
    if (!this.props.drawing) this.drop();
  }

  /** The point between two fingers and how far apart they are, or null with one. */
  span() {
    if (this.fingers.size < 2) return null;
    const [[x0, y0], [x1, y1]] = this.fingers.values();
    return { x: (x0 + x1) / 2, y: (y0 + y1) / 2, apart: Math.hypot(x1 - x0, y1 - y0) };
  }

  /** Two fingers gone from the span `was` to `now`: the view zooms about the
   *  point between them by how far apart they went, and follows that point. */
  pinch(was, now) {
    // `buttons`, as fingers press: a view does not light what is under them.
    const wheel = (fields) => this.pass(Object.assign(new WheelEvent('wheel', {
      buttons: 1, clientX: was.x, clientY: was.y, bubbles: true, cancelable: true, composed: true, ...fields,
    }), { fingers: true }));
    if (was.apart && now.apart) {
      wheel({ ctrlKey: true, deltaY: -Math.log(now.apart / was.apart) * PINCH_DELTA_PER_E_FOLD });
    }
    wheel({ deltaX: was.x - now.x, deltaY: was.y - now.y });
  }

  click(event) {
    const { tool, ink } = this.props.pen;
    if (tool !== 'text' || event.target !== this.sheet.current && event.target !== this.layer.current) return;
    this.begin();
    this.typing = { at: this.point(event), ink: inkOf(ink, document.documentElement.dataset.theme === 'dark'),
      value: '' };
    this.setState({ typing: this.typing });
  }

  type(value) {
    this.typing = { ...this.typing, value };
    this.setState({ typing: this.typing });
  }

  /** The text being written put on the drawing (`keep`), or dropped; an empty
   *  one puts nothing. */
  endText(keep) {
    const text = this.typing;
    if (!text) return;
    this.typing = null;
    this.setState({ typing: null });
    if (keep && text.value.trim()) {
      const words = text.value.trim();
      this.finish({ kind: 'text', ink: text.ink, at: text.at, text: words, width: this.widthOf(words) });
    } else if (!this.props.drawing) {
      this.drop();
    }
  }

  /** How wide `words` stand on the paper. */
  widthOf(words) {
    const context = this.sheet.current.getContext('2d');
    if (!context) return 0;
    context.font = FONT;
    return context.measureText(words).width;
  }

  /** Enter puts the text being written; its default is a line break in the
   *  composer, which has the keyboard by the time it comes. */
  enter(event) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    this.endText(true);
    this.props.focusText();
  }

  /** Escape drops a text being written (`escapeTaken`); Ctrl/Cmd+Z, matched by
   *  the physical key as the page's own undo is, takes a step of the drawing
   *  back, unless a text was typed since. Taken in the capture phase, before
   *  the page's own handler of either. */
  key(event) {
    const z = event.code ? event.code === 'KeyZ' : String(event.key || '').toLowerCase() === 'z';
    if (event.key === 'Escape' && this.typing) {
      this.endText(false);
      this.props.focusText();
    } else if ((event.ctrlKey || event.metaKey) && z && this.props.undoable && !this.typing
        && (this.drew || !typingTarget())) {
      this.props.onChange(undo);
    } else {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
  }

  wheel(event) {
    event.preventDefault();
    event.stopPropagation();
    this.pass(new WheelEvent(event.type, event));
  }

  /** With no drawing yet, a wheel goes to what is under the layer, so the view
   *  zooms and pans with the pencil in hand; over a drawing it does nothing. */
  pass(event) {
    if (this.drawing()) return;
    const layer = this.layer.current;
    layer.style.pointerEvents = 'none';
    const under = deepestAt(event.clientX, event.clientY);
    layer.style.pointerEvents = '';
    if (under) under.dispatchEvent(event);
  }

  render() {
    const { z, pen } = this.props;
    const { typing, loaded } = this.state;
    const drawing = this.drawing();
    // Under the still nothing of the view shows past its edges.
    const covered = drawing && loaded && loaded.still === drawing.still && loaded.picture;
    return (
      <div ref={this.layer} data-draw-layer tabIndex={-1}
           onPointerDown={(e) => this.down(e)} onPointerMove={(e) => this.move(e)} onPointerUp={(e) => this.up(e)}
           onPointerCancel={(e) => this.cancel(e)} onClick={(e) => this.click(e)}
           style={css(`position:absolute;inset:0;z-index:${z};overflow:hidden;touch-action:none;user-select:none;-webkit-user-select:none;-webkit-tap-highlight-color:transparent;outline:none;cursor:${pen.tool === 'text' ? 'text' : 'crosshair'}${covered ? ';background:var(--page-bg)' : ''}`)}>
        <div ref={this.desk} style={css('position:absolute;left:0;top:0;transform-origin:0 0')}>
          <canvas ref={this.sheet} style={{ position: 'absolute', left: 0, top: 0 }} />
          {typing && (
            <input autoFocus data-draw-text data-escape value={typing.value} onChange={(e) => this.type(e.target.value)}
                   onBlur={() => this.endText(true)}
                   onKeyDown={(e) => this.enter(e)}
                   style={{ ...css('position:absolute;margin:0;padding:0;border:none;outline:none;background:transparent;user-select:text;-webkit-user-select:text'),
                     left: typing.at[0], top: typing.at[1], font: FONT, lineHeight: 1, color: typing.ink, paintOrder: 'stroke fill',
                     WebkitTextStroke: `${2 * RIM_WIDTH}px ${rimOf(typing.ink)}` }} />
          )}
        </div>
      </div>
    );
  }
}
