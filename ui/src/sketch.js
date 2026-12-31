/**
 * A drawing over a view, as data: no DOM, no React. `{ items, past }` is an
 * immutable value, `past` holding the items as they stood before each change.
 * Items, in CSS pixels of the drawing layer (DrawLayer.jsx):
 * `{kind:'pen', ink, points}`, `{kind:'line'|'rect'|'oval', ink, from, to}`,
 * `{kind:'text', ink, at, text, width}`.
 */

export const LINE_WIDTH = 4;
/** The rim round every stroke, on each side of it, which keeps it readable on
 *  its own colour: red copper, a black part. */
export const RIM_WIDTH = 1.5;
export const TEXT_SIZE = 18;
/** The tools of the strip that draw; `point`, before them, pins as Comment does. */
export const DRAW_TOOLS = ['pen', 'line', 'rect', 'oval', 'text'];
/** The inks are the drawing's content, not the interface, so they are values
 *  here rather than roles of tokens.css (`excused` in tests/test_ui_source.py).
 *  Black is white on the dark theme. */
export const INKS = [
  { name: 'red', light: '#e5322d', dark: '#e5322d' },
  { name: 'green', light: '#1f9d3f', dark: '#1f9d3f' },
  { name: 'blue', light: '#1f6fe0', dark: '#1f6fe0' },
  { name: 'black', light: '#111111', dark: '#ffffff' },
];
/** How the pencil and the ink stand when Comment is pressed with a mouse
 *  (`firstPen` in comments.jsx). */
export const FIRST_PEN = { tool: 'point', ink: 'red' };

export const inkOf = (name, dark) => INKS.find((ink) => ink.name === name)[dark ? 'dark' : 'light'];
/** The colour of a stroke's rim. */
export const rimOf = (ink) => (ink === '#ffffff' ? '#111111' : '#ffffff');

export const add = (drawing, item) => (
  { ...drawing, items: [...drawing.items, item], past: [...drawing.past, drawing.items] });

export const undo = (drawing) => (drawing.past.length
  ? { ...drawing, items: drawing.past.at(-1), past: drawing.past.slice(0, -1) } : drawing);

export const clear = (drawing) => (drawing.items.length
  ? { ...drawing, items: [], past: [...drawing.past, drawing.items] } : drawing);

/** The oval of `item`, `{ x, y, rx, ry }`: round the rectangle dragged, through
 *  its corners, so that what was dragged over is inside it. */
export const ovalOf = ({ from, to }) => ({
  x: (from[0] + to[0]) / 2, y: (from[1] + to[1]) / 2,
  rx: Math.abs(to[0] - from[0]) * Math.SQRT1_2, ry: Math.abs(to[1] - from[1]) * Math.SQRT1_2,
});

/** How many steps a straight edge is walked in (`strokePoints`). */
const STEPS = 8;
const along = (from, to) => Array.from({ length: STEPS + 1 }, (_, i) => (
  [from[0] + ((to[0] - from[0]) * i) / STEPS, from[1] + ((to[1] - from[1]) * i) / STEPS]));

/** Points along a stroke, from its start: what the view is asked about to find
 *  where the comment hangs. */
export function strokePoints(item) {
  if (item.kind === 'pen') return item.points;
  if (item.kind === 'text') return [item.at];
  const { from, to } = item;
  if (item.kind === 'line') return along(from, to);
  if (item.kind === 'rect') {
    return [...along(from, [to[0], from[1]]), ...along([to[0], from[1]], to),
      ...along(to, [from[0], to[1]]), ...along([from[0], to[1]], from)];
  }
  const { x, y, rx, ry } = ovalOf(item);
  return Array.from({ length: STEPS * 2 }, (_, i) => {
    const turn = (Math.PI * i) / STEPS;
    return [x - rx * Math.cos(turn), y - ry * Math.sin(turn)];
  });
}

/** The bounding box of `points`, `{ left, top, right, bottom }`. */
export const boxOf = (points) => ({
  left: Math.min(...points.map((p) => p[0])),
  top: Math.min(...points.map((p) => p[1])),
  right: Math.max(...points.map((p) => p[0])),
  bottom: Math.max(...points.map((p) => p[1])),
});

/** The bounding box of everything drawn. */
export const drawnBox = (items) => boxOf(items.flatMap((item) => (item.kind === 'text'
  ? [item.at, [item.at[0] + item.width, item.at[1] + TEXT_SIZE]] : strokePoints(item))));
