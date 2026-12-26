// The role dropdown of the Access and Accounts windows, and the row it sits in.
//
// The dropdown is drawn as a text field of a dialog is. A native select is grey
// and bevelled in Safari and as wide as the option chosen, so its own look is
// turned off and the arrow is drawn over it.

import React from 'react';

import { DIALOG_FIELD } from './panelstyle.js';
import { css, SANS } from './style.jsx';

// A row: the login, then the controls. When they do not fit (a phone), the login
// takes a line of its own and the controls go under it, the dropdown filling its
// line, rather than the login squeezing to a few letters.
export const ROW = 'display:flex;flex-wrap:wrap;align-items:center;gap:8px';
export const ROW_FIRST = 'flex:1 1 120px;min-width:0';

const SELECT_BOX = 'position:relative;flex:1 0 184px';
const SELECT = `${DIALOG_FIELD};width:100%;padding-right:28px;appearance:none;-webkit-appearance:none;`
  + `font:500 12px ${SANS};cursor:pointer`;
const ARROW = 'position:absolute;right:10px;top:50%;transform:translateY(-50%);pointer-events:none;'
  + 'display:flex;color:var(--text-soft)';

/** A role dropdown. `options` is `{value: label}`; `disabled` while a change is on its way. */
export const roleSelect = (value, options, disabled, onChange) => (
  <div style={css(SELECT_BOX)}>
    <select value={value} disabled={disabled} style={css(SELECT)} onChange={(event) => onChange(event.target.value)}>
      {Object.keys(options).map((key) => <option key={key} value={key}>{options[key]}</option>)}
    </select>
    <span style={css(ARROW)}>
      <svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6">
        <path d="M4 6l4 4 4-4" />
      </svg>
    </span>
  </div>
);
