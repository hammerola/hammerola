// The touchpad's pinch in Safari. Chrome and Firefox give a page a pinch as a
// `wheel` event with `ctrlKey`, and that is what every view here zooms on;
// Safari gives it as gesture events of its own, `gesturestart` and
// `gesturechange`, whose `scale` counts from the start of the gesture. Each is
// passed on to the views as the wheel event the other browsers send.

import { PINCH_DELTA_PER_E_FOLD } from './viewport/options.js';

/** Pass the pinches over `doc` on as wheel events. A pinch does not leave the
 *  document of a frame, so a frame whose picture zooms needs its own call. */
export function passPinches(doc) {
  // A touch screen sends the same events beside the touches of a pinch, which
  // the views that zoom by touch read themselves.
  if (navigator.maxTouchPoints) return;
  let last = 1;
  const pass = (event) => {
    const grown = event.type === 'gesturestart' ? event.scale : event.scale / last;
    last = event.scale;
    // Within the KiCad viewer's shadow tree the event's own target is the
    // element that holds it.
    const taken = !event.composedPath()[0].dispatchEvent(new WheelEvent('wheel', {
      clientX: event.clientX,
      clientY: event.clientY,
      ctrlKey: true,
      deltaY: -Math.log(grown) * PINCH_DELTA_PER_E_FOLD,
      bubbles: true,
      cancelable: true,
      composed: true,
    }));
    // Else Safari zooms the whole page, as it goes on doing where no view
    // takes the pinch.
    if (taken) event.preventDefault();
  };
  doc.addEventListener('gesturestart', pass, { passive: false });
  doc.addEventListener('gesturechange', pass, { passive: false });
}
