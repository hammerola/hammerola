// The card of a comparison of two revisions, standing where the parts tree
// stands: which two, the way out, the three ways of looking at them, what
// differs, and what the colours mean. The model's page draws the comparison of
// a model in it (compareview.js), KicadCompare.jsx that of a schematic or a
// board.
//
// A plain function, like the bar (`toolBar`), so what it returns is read as
// part of the page's own tree.

import React from 'react';

import { ELLIPSIS, KEY_MONO, LABEL_SANS, ROW, ROW_LABELLED, tab } from './panelstyle.js';
import { css, MONO, SANS } from './style.jsx';

const CARD = 'display:flex;flex-direction:column;min-height:0;width:288px;background:var(--float-bg);'
  + 'border:1px solid var(--line);border-radius:10px;box-shadow:0 6px 24px var(--shadow-soft);overflow:hidden';
const ACROSS = ';width:auto;border-width:0 0 1px;border-radius:0 0 10px 10px';
const HEAD = 'flex:none;padding:12px 14px;border-bottom:1px solid var(--line-soft)';
const CHIP = `${KEY_MONO};font-size:11px;padding:2px 5px`;
const TABS = 'display:flex;gap:2px;padding:3px;background:var(--chip-bg);border-radius:7px;margin-top:10px';
// Flex with `min-width:0`: two labels carry a revision identifier (up to
// sixty-four characters), and a flex item does not shrink below its content
// unless allowed to, so a long one would widen the whole control. The name
// ellipses, the word beside it does not: without "only" the three tabs stop
// naming choices. `padding:0` because the box centres its own children.
const show = (active) => `${tab(active)};flex:1;min-width:0;display:flex;align-items:center;`
  + 'justify-content:center;gap:4px;padding-left:0;padding-right:0';
const NAME = `min-width:0;${ELLIPSIS}`;
const LEGEND = 'flex:none;padding:10px 12px;background:var(--card-bg);'
  + 'border:1px solid var(--line-soft);border-radius:7px;margin:';
const swatch = (colour) => `width:12px;height:12px;border-radius:3px;flex:none;background:${colour}`;

/** The chosen row of the list, and the rest. */
export const compareRow = (chosen) => 'padding:4px 6px;border-radius:5px;cursor:pointer;background:'
  + (chosen ? 'var(--accent-bg)' : 'transparent');

/** What a card with no list yet says instead: a heading and a sentence, since
 *  an empty list would read as "nothing changed", which is an answer. */
export const compareNote = (head, body) => [
  <div key="head" style={css(`font:600 11.5px ${SANS};margin-bottom:6px`)}>{head}</div>,
  <div key="body" style={css(`font:400 11.5px/1.6 ${SANS};color:var(--text-soft);overflow-wrap:anywhere`)}>{body}</div>,
];

/** The line over the rows. */
export const COMPARE_SUMMARY = `font:600 11.5px ${SANS};padding:0 2px 8px`;

/**
 * The card. `a` and `b` name the revisions, `exit` leaves the comparison;
 * `shown` is the tab on, `both`, `a` or `b`, and `onShow` takes another.
 * `children` is the body, which scrolls. `legend` is `[colour, words]` per
 * swatch, the colours those of the drawing, and `more` what stands under them.
 * `across` is the card over the whole width of a narrow window: its height is
 * the list's, so the legend scrolls with it, after the rows.
 */
export function compareCard({ a, b, exit, shown, onShow, children, legend, more = null, across = false }) {
  const choose = (which) => (event) => {
    event.stopPropagation();
    onShow(which);
  };
  /* A legend is mandatory here rather than decorative: there is no industry
     convention for added and removed (green is added in GitHub and NX, red is
     added in CATIA, and in metrology red means extra material), so the colours
     have to be labelled, and the pair has to stay legible to a colourblind
     reader — which is what the words beside them are for. */
  const meaning = (
    <div style={css(LEGEND + (across ? '12px 0 0' : '0 14px 14px'))}>
      <div style={css(`font:600 10px ${MONO};color:var(--text-muted);letter-spacing:.08em;margin-bottom:7px`)}>LEGEND &mdash; WHAT THE COLOURS AND WORDS MEAN</div>
      {legend.map(([colour, words], at) => (
        <div key={words} style={css(at < legend.length - 1 ? ROW_LABELLED : ROW)}>
          <span style={css(swatch(colour))} />
          <span style={css(LABEL_SANS)}>{words}</span>
        </div>
      ))}
      {more}
    </div>
  );
  return (
    <div style={css(CARD + (across ? ACROSS : ''))}>
      <div style={css(HEAD)}>
        {/* One line of 260px with two commits whole on it, which is what the gap
            and the chips' own size are chosen for. THE TWO CHIPS ARE THE ONLY
            THINGS HERE THAT MAY SHRINK, and they have to be told so twice —
            `min-width:0` to let a flex item go under its own content, and the
            ellipsis to say what happens then. They hold a revision identifier:
            seven characters for a commit, up to sixty-four for a build name. */}
        <div style={css(`${ROW};gap:5px`)}>
          <span style={css(`font:600 12.5px ${SANS};flex:none`)}>Comparing</span>
          <span title={a} style={css(CHIP)}>{a}</span>
          <span style={css('color:var(--text-muted);flex:none')}>&#8594;</span>
          <span title={b} style={css(CHIP)}>{b}</span>
          <span onClick={exit} style={css(`margin-left:auto;font:500 11px ${MONO};color:var(--accent-text);cursor:pointer;flex:none;white-space:nowrap`)}>exit &#10005;</span>
        </div>
        <div style={css(TABS)}>
          <div onClick={choose('both')} style={css(show(shown === 'both'))}>
            <span style={css(NAME)}>Overlay</span>
          </div>
          <div onClick={choose('a')} title={a} style={css(show(shown === 'a'))}>
            <span style={css(NAME)}>{a}</span>
            <span style={css('flex:none')}>only</span>
          </div>
          <div onClick={choose('b')} title={b} style={css(show(shown === 'b'))}>
            <span style={css(NAME)}>{b}</span>
            <span style={css('flex:none')}>only</span>
          </div>
        </div>
      </div>
      <div style={css('flex:1;overflow:auto;padding:12px 14px')}>
        {children}
        {across && meaning}
      </div>
      {!across && meaning}
    </div>
  );
}
