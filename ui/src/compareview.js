/**
 * The panel that stands where the tree stands while two revisions are compared,
 * as the values its card is drawn from (comparecard.jsx).
 * Not `compareView`: hub.js already uses that name for the view a comparison
 * is of. This panel draws the comparison report.
 *
 * It reads only the five `cmp*` fields, so it takes three actions
 * (`leaveCompare`, `compareRevisions`, `set`), `stop` and the readers of the
 * hub's report. `NOT_COMPARED_WHY` stays in HammerolaViewer.jsx because
 * `tests/test_ui_source.py` reads it there as text and checks it against what
 * the hub writes on every `not compared` row.
 */
import { COMPARE_SUMMARY, compareRow } from './comparecard.jsx';
import { DIFF_COLOURS, shortId } from './hub.js';
import { MONO, SANS } from './style.jsx';

export function comparePanel(s, deps) {
  const {
    stop,
    compareRows, compareSummary, statusChip, rowReason, mm3,
    NOT_COMPARED, NOT_COMPARED_WHY,
    set, leaveCompare, compareRevisions,
  } = deps;

  // -- the comparison panel, which stands where the tree stands
  //
  // Four states, only one of them a list: waiting for the hub, refused (no
  // token in this browser), failed (with the hub's words), and the report.
  // The first three are a heading and a paragraph; an empty list would read as
  // "nothing changed", which must stay a truthful answer.
  const [a = '', b = ''] = (Array.isArray(s.cmpPair) ? s.cmpPair : []).map(shortId);
  const cmpRows = compareRows(s.cmpReport);
  const cmpDone = s.cmpStage === 'ready';
  const cmpNote = cmpDone ? null
    : s.cmpStage === 'locked'
      ? { head: 'This needs the editing token',
          body: 'A comparison is computed on request, and both of its documents'
            + ' are read under the same token that publishes. Add the token in'
            + ' the header, then press Compare again.' }
      : s.cmpStage === 'failed'
        ? { head: 'The comparison did not finish',
            body: s.cmpError || 'the hub did not say why' }
        : { head: 'Measuring the difference…',
            body: 'The hub is intersecting the two revisions part by part. It'
              + ' takes a second or two once the build queue reaches it.' };

  return {
    // -- comparing two revisions ----------------------------------------------
    cmpA: a, cmpB: b,
    // A method rather than a closure, because closing the panel has an
    // ADDRESS to put back when this page was opened as a comparison, and that
    // is a paragraph of reasoning rather than a state patch (`leaveCompare`).
    exitCompare: stop(() => leaveCompare()),
    // The three ways of looking at one comparison. Each is one group hidden in
    // the scene (`diffHidden`), so they are `set` like any other viewport
    // state and cost no fetch.
    cmpShow: s.diffShow,
    showCmp: (show) => set({ diffShow: show }),

    cmpNoteStyle: 'display:' + (cmpNote ? 'block' : 'none'),
    cmpNoteHead: cmpNote ? cmpNote.head : '',
    cmpNote: cmpNote ? cmpNote.body : '',
    cmpRetryStyle: `margin-top:9px;padding:5px 11px;border-radius:6px;font:600 11.5px ${SANS};cursor:pointer;background:var(--accent);color:var(--text-on-accent);display:`
      + (s.cmpStage === 'failed' || s.cmpStage === 'locked' ? 'inline-block' : 'none'),
    retryCompare: stop(() => compareRevisions(s.cmpPair)),

    cmpSummary: cmpDone ? compareSummary(cmpRows) : '',
    cmpSummaryStyle: `${COMPARE_SUMMARY};display:` + (cmpDone ? 'block' : 'none'),
    cmpRows: cmpRows.map((row) => ({
      key: row.key,
      // The catalogue key is drawn, not a name looked up in this build's
      // catalogue: the compared pair need not include this build, and a `new`
      // part has no entry in the older revision's catalogue. The key is the
      // identity, what the author wrote and what the agent is told about.
      name: row.key,
      status: row.status,
      volume: [row.added > 0 ? `+${mm3(row.added)}` : '',
               row.removed > 0 ? `−${mm3(row.removed)}` : '']
        .filter(Boolean).join(' / ') + (row.added > 0 || row.removed > 0 ? ' mm³' : ''),
      // A column, because a refused part has a second line under it; the
      // first line is the flex row, and the sentence below is `display:none`
      // where there is nothing to say.
      rowStyle: compareRow(s.cmpSel === row.key),
      nameStyle: `flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:400 11.5px ${MONO};color:var(--text)`,
      // The chip, and the legend's line about `not compared` wears the same
      // one — see `statusChip`, where the argument for each colour is.
      statusStyle: statusChip(row.status),
      volumeStyle: `flex:none;font:400 10px ${MONO};color:var(--text-muted)`,
      // WHY THE KERNEL WOULD NOT ANSWER FOR THIS PART, in the hub's own words
      // and only where the words are about THIS part (`rowReason`). It wraps
      // rather than being cut to a hint: it names which identity failed and by
      // how much, and half of that is no use.
      reason: rowReason(row),
      reasonStyle: `padding:1px 1px 0;font:400 10.5px/1.45 ${SANS};color:var(--text-muted);display:`
        + (rowReason(row) ? 'block' : 'none'),
      // The other half of "по строке списка можно попасть к детали на модели,
      // и наоборот": this direction writes the key and `comparePaths` turns it
      // into every solid the scene draws it as. The `hmr:pick` handler is the
      // other one.
      onSelect: stop(() => set({ cmpSel: row.key })),
    })),
    // The legend's swatches are the payload's OWN colours (hub.DIFF_COLOURS)
    // and deliberately not palette roles: they are samples of what is on the
    // model, and a sample that followed the theme would stop being one. The
    // neutral one is the colour's meaning, not a claim about the tab: A-only
    // and B-only show one revision, ghosted in this same colour.
    cmpLegend: [
      [DIFF_COLOURS.added, `added — material only in ${b}`],
      [DIFF_COLOURS.removed, `removed — material only in ${a}`],
      [DIFF_COLOURS.neutral, 'unchanged — ghosted'],
    ],
    // THE WORD IS THE HUB'S AND NOT A LABEL WRITTEN AGAIN HERE: the legend
    // explains the chip the rows wear, so it draws the same chip with the same
    // word in it, and a spelling that drifted from the hub's would be a legend
    // about a status nothing in the list has.
    legendNotCompared: NOT_COMPARED,
    legendNotComparedStyle: statusChip(NOT_COMPARED),
    // THE SENTENCE UNDER THE WORD, out here rather than written into the
    // markup for the reason the word is: it has to agree with what the hub
    // writes on the row (`NOT_COMPARED_WHY`), and an assertion about that is
    // a test rather than a note in two files.
    legendNotComparedWhy: NOT_COMPARED_WHY,
  };
}
