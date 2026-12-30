---
name: hammerola-kicad
description: The owner's KiCad rules, gates and scripts on top of Copperpour's vendor skills — schematic, symbols and footprints, placement, routing, silkscreen, zones, DRC/ERC, the board-readiness gate, the electrical review and power budget, datasheets, JLCPCB alternatives, panels, Gerbers and BOM/CPL. Load it for ANY KiCad, PCB, schematic, symbol, footprint, library, 3D model, gerber, BOM/CPL, DRC or ERC request and for any .kicad_* file, together with the vendor skill the step needs. Triggers include "разведи плату", "плата", "схема", "разводка", "шелк", "посадочное место", "гербер", "плата готова?", "проверь плату", "проверь схему", "панель", "аналог детали".
---

# KiCad: the owner's rules, gates and scripts

The vendor skills `konnect`, `kicad-pcb`, `kicad-schematic`, `kicad-library`, `kicad-review` and
`kicad-manufacture` stay exactly as Copperpour ships them, because `copperpour init` rewrites them.
Everything the owner added lives in this skill: this file, the references it names and
`scripts/`. Load the vendor skill for the task and read this file; where their texts disagree,
this skill wins. Paths below are relative to the skill's directory, `~/.claude/skills/hammerola-kicad/`.
Publishing a design on a hammerola hub is the skill `hammerola`.

The owner's board style rules are in `~/.claude/CLAUDE.md`, block «# Платы (KiCad)». Read that
block before placing, routing, editing silkscreen or reviewing a board; it is not repeated here.

## Routing

| Request | Vendor skills | This skill |
|---|---|---|
| Any KiCad file, Copperpour tool, kipy or pcbnew script | `konnect` | Channel 4 below, `references/copperpour-gaps.md` |
| Placement, routing, zones, stitching, silkscreen, mechanics, design rules | `konnect`, `kicad-pcb` | `references/layout-rules.md` |
| Schematic build or edit, power symbols, annotation, test points | `konnect`, `kicad-schematic` | `references/schematic-library.md` (Schematic), `scripts/audit.py` |
| Symbols, footprints, libraries, 3D models | `konnect`, `kicad-library` | `references/schematic-library.md` (Library), `scripts/audit.py`, the datasheet note in `references/datasheets.md` |
| Review, DRC/ERC, «плата готова?», critics | `konnect`, `kicad-review` | `scripts/ready.sh`, `references/review-critics.md`, `references/lens-checklist.md`, Layout definition of done in `references/layout-rules.md` |
| Isolation distances between domains: air gap, creepage around cut-outs, plan view over all layers | `konnect`, `kicad-pcb` | `references/layout-rules.md` (Safety distances across layers), lenses MI in `references/lens-checklist.md`, `scripts/creep.py` |
| «Проверь схему»: the electrical review of a revision — operating point, every pin in every state, the power budget per rail, corners, firmware, the diff against the previous revision | `konnect`, `kicad-review` | `references/schematic-review.md`, `references/power-budget.md`, `scripts/sch.py` |
| A part's rating, abs-max, pin level, a datasheet to cite; an SMD marking to decode | — | `references/datasheets.md` |
| Alternatives for a part from JLCPCB's stock, pin-to-pin comparison | `search_jlcpcb_parts`, `suggest_jlcpcb_alternatives`, `get_jlcpcb_part` | `references/parts-search.md` |
| Gerbers, BOM/CPL, pick-and-place, fab order, quotes | `konnect`, `kicad-manufacture` | `references/manufacture-assembly.md` |
| A panel of boards for assembly: KiKit, the panel's DRC, the Gerber diff | `konnect`, `kicad-manufacture` | `references/panel.md`, `scripts/panel_rules.py`, `scripts/gerbers.sh`, `scripts/gerber_diff.py` |
| Publishing a schematic, a board, its 3D model or Gerbers on the hub | — | the skill `hammerola`, its `references/boards.md` |
| A brief for a subagent | — | `references/review-critics.md` (Briefs and fixers), Agents below |

## Block review with the owner (before layout)

Layout does not start until the owner has reviewed the board at the block level. Before the
first placement brief, show him the block diagram: every functional block, the links between
blocks and how many parts each block takes; then wait for his answer. A block he drops or
changes goes out of the schematic first, and placement starts from the schematic he approved.

## Channel 4

**Channel 4** — only for an operation no Copperpour tool covers: kipy over the live IPC
socket, or KiCad's own pcbnew Python (LoadBoard/SaveBoard, FootprintLoad/FootprintSave)
on a file no KiCad window has open. Neither is a text edit. The one write to the file of an
open board is `scripts/put.py`: a checked copy goes in place of that file, and KiCad reads
it again over IPC. `.kicad_dru` is a plain-text rules file and may be edited as text. Name
every Channel-4 use in the hand-off.

konnect's Channel 1 therefore reads: if MCP tools are not available, **STOP** and tell the
user — never fall back to text editing. kicad-pcb rule 1 ("Never edit .kicad_pcb directly")
does not cover Channel 4. The gaps that need it, and the pcbnew/kipy pitfalls, are in
`references/copperpour-gaps.md`.

Interpreters on macOS:

- KiCad's Python with pcbnew:
  `/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3`
- kicad-cli: `/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`

## Board readiness («плата готова?»)

Run `scripts/ready.sh <board>.kicad_pcb`. It copies the board with its `.kicad_pro` and
`.kicad_dru` to a temporary directory, runs steps 1–3 on the copy and step 4 on the project:

1. `drc.sh` — kicad-cli DRC with zone refill; fails on any error, dangling track or via, or
   unconnected item;
2. `geocheck.py` — the script part of the track-geometry gate; fails on any finding except
   the advisory jog, loop and detour, which it only counts;
3. `inv.py` — footprint inventory; fails if a fitted footprint is neither SMD nor THT;
4. `audit.py` — symbols against footprints, KiCad's own symbols and datasheet notes, and the
   wiring, from the `.kicad_sch` named like the board, if there is one; fails on an error.
   Its questions fail nothing: answer each from the datasheet. Parts it lists as compared with
   nothing need a datasheet note.

It exits 0 only when all of them pass, and changes neither the board nor the schematic (kicad-cli
adds a `.kicad_prl` to a project without one). A pass is necessary, not sufficient: a board is
"placed" or "routed" only against the Layout definition of done in
`references/layout-rules.md`, with a count or measurement for every line. The DRC part of the
track-geometry gate runs as `scripts/drc.sh <board> <rules.dru>` with the two `geo_*` rules from
that gate in `<rules.dru>`. For the detailed per-segment report run `dump.py`, then `check.py`; it is stricter than the gate,
and its jogs, loops, detours and short segments need no fix.

## Assembly data

Before any BOM or CPL leaves the project, quotes and demos included, apply
`references/manufacture-assembly.md`. `inv.py` shows each footprint's mounting type and
exclusion flags.

## Scripts

Each script starts with a three-line header: what it does, usage, interpreter. Run them with
the interpreter they name: the hub's installer does not keep the executable bit. What each one
does, with its interpreter: `references/scripts.md`.

## Agents

Use these instead of the vendor agents; their `skills:` field preloads this skill:

- `kicad-pcb-layout` — placement, routing, silkscreen, zones (`konnect`, `kicad-pcb`). It runs at
  effort `medium`; spawn it with `effort: "xhigh"` for a brief that is a design decision
  (a floorplan, a choice between placements), not for an edit–check loop.
- `kicad-pcb-critic` — design and layout review, fork of `kicad-design-review-agent`.
- `kicad-schematic-build` — schematic builds, fork of `kicad-schematic-build-agent`.

`kicad-pcb-layout` and `kicad-pcb-critic` have Bash and run the scripts themselves;
`kicad-schematic-build` has Copperpour tools and Read only.

A layout agent also needs the Monitor tool: an `autoroute.sh` run outlasts a shell call, so it
runs in the background, and without Monitor the agent can only poll for its end. Whoever
defines the agent on an installation lists Monitor beside Bash.

## References

- `references/layout-rules.md` — definition of done, mechanics, placement, silkscreen, routing,
  track-geometry gate, autorouting, stitching, DRC errors, safety distances, rules 11–12.
- `references/copperpour-gaps.md` — Copperpour v0.15 / KiCad 10.0.6 gaps and their workarounds.
- `references/schematic-library.md` — power symbols, test points, annotation gate, production
  footprints, symbol fields, courtyards, 3D models on placed boards.
- `references/review-critics.md` — severity changes, layout critics, briefs and fixers.
- `references/manufacture-assembly.md` — part codes, stock, exclusions, BOM/CPL parity.
- `references/lens-checklist.md` — review lenses (TG, GR, DC, MI, SK, DFM, SCH) with sources.
- `references/schematic-review.md` — the electrical review: hard rules, order, pin states,
  firmware cross-check, corners, protection and isolation, production artifacts,
  orchestration, KiCad pitfalls.
- `references/power-budget.md` — the per-rail budget: `sch.py rails` skeleton, pricing the
  rows, source vs load, dissipation, what becomes a finding, the report tables.
- `references/datasheets.md` — locating a datasheet, reading the envelope, SMD markings,
  the citation form, «not found», the pin note `audit.py` reads.
- `references/parts-search.md` — alternatives from JLCPCB's stock: intake, candidates,
  funnel, extraction, verification, pinout tiers, the CSV, QA.
- `references/panel.md` — a panel through KiKit: rules, config, Gerbers, the panel's DRC
  and the Gerber diff.
- `references/scripts.md` — what each script does and the interpreter it runs under.
- Publishing a KiCad design and Gerbers on the hub: the skill `hammerola`, `references/boards.md`.
