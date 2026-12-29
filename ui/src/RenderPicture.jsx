// The Render button's picture of the model, laid over it (chromeview.js has the
// button, HammerolaViewer.jsx mounts this while the picture is on screen).
//
// The layer stands over the viewport from the press on, so the model cannot
// turn away under a picture that is on its way, and lets the model show until
// there is something of the picture to see. It is under the parts tree, the
// bar and the other cards of the page. Taking it off the page ends the render
// and frees the GPU.

import React from 'react';
import { css, MONO } from './style.jsx';
import { BAR_LAYER, FLOAT_BAR, quietBtn } from './viewlist.jsx';

const LAYER = 'position:absolute;inset:0;z-index:5';
/** The strip's own layer: the bar's, one bar higher. */
const STRIP_LAYER = `${BAR_LAYER}1;bottom:58px`;
/** As wide as `100%`, whatever the number. */
const PERCENT = `width:4ch;padding:0 6px;text-align:right;font:500 12px ${MONO};color:var(--text-soft)`;

/** The canvas follows its box when the window or a rail resizes it: the picture
 *  keeps its proportions and loses its edges rather than being redrawn. */
const FILL = { width: '100%', height: '100%', objectFit: 'cover', display: 'block' };

/**
 * `model()` is asked once, for what the viewport draws (`drawn()` of the
 * viewport element). `onSave(blob)` is handed a promise of the picture as it
 * stands, a PNG; `onClose` is Close; `onFail(error)` is told once that there
 * will be no picture, or no more of it.
 */
export function RenderPicture({ model, onSave, onClose, onFail }) {
  const host = React.useRef(null);
  const picture = React.useRef(null);
  // null until there is something to see
  const [percent, setPercent] = React.useState(null);
  const [inset, setInset] = React.useState(null);

  React.useEffect(() => {
    let gone = false;
    const fail = (error) => { if (!gone) onFail(error); };
    const drawn = model();
    if (!drawn) {
      fail(new Error('no model is drawn'));
      return undefined;
    }
    setInset(drawn.inset);
    // The tracer's chunk, `static/_v/hammerola-render.js`.
    import('./render/render.js').then(({ renderPicture }) => {
      if (gone) return;
      picture.current = renderPicture(drawn, { onProgress: setPercent, onError: fail });
      Object.assign(picture.current.canvas.style, FILL);
      host.current.appendChild(picture.current.canvas);
    }).catch(fail);
    return () => {
      gone = true;
      if (picture.current) picture.current.close();
    };
  }, []);

  const shown = percent !== null;
  return (
    <div style={css(LAYER)}>
      <div ref={host} style={{ position: 'absolute', visibility: shown ? 'visible' : 'hidden', ...inset }} />
      <div style={css(STRIP_LAYER)}>
        <div style={css(FLOAT_BAR)}>
          {percent !== 100 && <span style={css(PERCENT)}>{percent || 0}%</span>}
          <div onClick={shown ? () => onSave(picture.current.save()) : undefined} style={css(quietBtn(!shown))}>Save</div>
          <div onClick={onClose} style={css(quietBtn(false))}>Close</div>
        </div>
      </div>
    </div>
  );
}
