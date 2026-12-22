// The touchpad on a picture the browser draws itself: an SVG document, an
// image, the picture of a DXF (DocumentView.jsx), an image in the Files window
// (files.jsx). A pinch zooms it about the pointer by the arithmetic of the
// Gerbers and the KiCad views (`wheelMove` in gerber.js); a two-finger swipe is
// the browser's own scroll of the box the picture is in.

import { wheelMove } from './gerber.js';

/** The free space before and after a picture `size` long that starts at `start`
 *  in a box `room` long, one axis of it, so that the scroll reaches this place
 *  and all of the picture. One that starts before the box is scrolled to there
 *  by whole pixels, which is what a scroll keeps, and the space before it is
 *  the rest of a pixel. */
const spaces = (start, size, room) => [
  start > 0 ? start : start - Math.floor(start), Math.max(0, room - start - size)];

/**
 * A pinch over `box`, or Control and the wheel, zooms `picture`, which `box`
 * scrolls; an SVG document's root is both. The picture is laid out anew at each
 * size, so an SVG stays sharp and the scroll reaches all of it.
 *
 * It zooms out to the size it opened at, or, opened larger than the box, until
 * the box holds it whole, and stands there where its own styles put it. The
 * size it opened at is what those make it, so it is measured with them back in
 * place, and a picture zoomed out to it follows the window as before.
 */
export function pinchZoom(picture, box) {
  const { width, minWidth, height, minHeight, margin, padding, backgroundClip, translate } = picture.style;
  const own = { width, minWidth, height, minHeight, margin, padding, backgroundClip, translate };
  // The space after the picture is its padding: Firefox does not scroll over
  // the margin of an SVG document's root.
  let east = 0;
  let south = 0;
  box.addEventListener('wheel', (event) => {
    if (!event.ctrlKey) return;
    // Else the browser zooms the whole page.
    event.preventDefault();
    const before = picture.getBoundingClientRect();
    const wide = before.width - east;
    const high = before.height - south;
    east = 0;
    south = 0;
    Object.assign(picture.style, own);
    const opened = picture.getBoundingClientRect();
    // An SVG with no `viewBox` would grow its box and not the drawing in it.
    if (picture.localName === 'svg' && !picture.hasAttribute('viewBox')) {
      picture.setAttribute('viewBox', `0 0 ${opened.width} ${opened.height}`);
    }
    const least = 1 - Math.max((box.scrollWidth - box.clientWidth) / opened.width,
      (box.scrollHeight - box.clientHeight) / opened.height);
    const scale = Math.max(least, (wide / opened.width) * wheelMove(event).factor);
    const across = opened.width * scale;
    const down = opened.height * scale;
    if (scale !== 1) {
      // The least size as well: the picture's own `max-width` yields to it.
      Object.assign(picture.style, {
        width: `${across}px`, minWidth: `${across}px`, height: `${down}px`, minHeight: `${down}px`,
      });
    }
    if (scale === least) return;
    // Where the picture starts in the box for the point under the pointer to
    // stay there.
    const corner = box === picture ? { left: 0, top: 0 } : box.getBoundingClientRect();
    const left = event.clientX - corner.left - ((event.clientX - before.left) * across) / wide;
    const top = event.clientY - corner.top - ((event.clientY - before.top) * down) / high;
    let west;
    let north;
    [west, east] = spaces(left, across, box.clientWidth);
    [north, south] = spaces(top, down, box.clientHeight);
    Object.assign(picture.style, {
      margin: `${north}px 0 0 ${west}px`, padding: `0 ${east}px ${south}px 0`, backgroundClip: 'content-box', translate: 'none',
    });
    const after = picture.getBoundingClientRect();
    // Whole pixels but for the error of the sums (`spaces`), which a browser
    // may cut down to a pixel less.
    box.scrollBy(Math.round(after.left - corner.left - left), Math.round(after.top - corner.top - top));
  }, { passive: false });
}

/** The `ref` of a box whose one child is a picture to pinch. One function for
 *  every box: React calls a new `ref` again on each render. */
export const pinchBox = (box) => {
  if (box) pinchZoom(box.firstElementChild, box);
};
