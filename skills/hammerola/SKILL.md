---
name: hammerola
description: Design a 3D-printable part in CadQuery, or in SolidCraft through its MCP server, and publish it to a hammerola hub, which builds it from code; a project can also carry a KiCad schematic, board and Gerbers published beside the model. Use for any part heading for a printer (bracket, mount, holder, cover, enclosure, jig), for publishing a board with a project, in a directory with a model.py or a hammerola project.json, and for failed builds and comments on a build. The owner's KiCad rules are the skill hammerola-kicad, scans and point clouds the skill hammerola-scan. Triggers include "спроектируй кронштейн", "сделай крышку", "деталь не лезет", "смоделируй в солидкрафте", "опубликуй плату", "инструкция по сборке", "assembly guide", "3D print this", "publish the model", "hammerola".
---

# hammerola

The hub builds CAD models from code: you push a git commit, it runs `model.py`
in its own image, gates the geometry and serves a viewer with STL/STEP/3MF
downloads on a permanent URL. You drive it with `hammerola` and need no CAD
kernel. A project can also carry a KiCad design — schematic, board, its 3D
model, Gerbers — which you draw and route yourself in KiCad through the
Copperpour MCP server and publish beside the model (`references/boards.md`),
under the owner's KiCad rules, gates and scripts (the skill `hammerola-kicad`).

A note in brackets is a case from another project. It shows why a rule
exists; nothing in it is a fact or a decision about the part in front of you.

## What to read, and when

This file is the whole of what you must not get wrong by default. Everything
else sits beside it and is read at the moment it applies — the files are in
`references/` next to this one, and each is opened with `Read`, not guessed at:

| Moment | File |
|---|---|
| Before any geometry: what he said, what it touches, where the numbers come from, comments and proposals on a build | `references/brief.md` |
| A part whose look is free: a concept picture from an image model; building the model from any picture | `references/concept.md` |
| Writing or fixing `checks()`; a build that is slow or killed | `references/checks.md` |
| Writing `model.py`: the contract, the record types, CadQuery's traps | `references/model-py.md` |
| A wire, lead, cable or harness in the model: from a terminal to a driver, a jumper, an antenna cable | `references/wires.md` |
| Modelling the part in SolidCraft through its MCP server instead of CadQuery | `references/solidcraft.md` |
| Putting a dimension on the drawing: shrinkage, what checks a thin wall or an overhang, knife edges, skins, pins, embossing, orientation, horizontal holes, fasteners | `references/printing.md` |
| Rebuilding a part from a 3D scan, a point cloud or several scans to stitch, Creality Scan sessions, or an STL whose CAD source is lost | the skill `hammerola-scan` |
| Whether the part holds a load, where it bends, how it rings, heats up or lets a fluid through; how hot a board and its enclosure run, what a trace carries, whether a snap-fit snaps or a board fits its enclosure — computed on your machine | `references/analysis.md` |
| A file published beside the model: document, drawing, PDF, picture, report, or any file to hand over (DXF, STEP, CSV) | `references/documents.md` |
| Assembly instructions for the product: an IKEA/LEGO-style PDF of numbered steps, drawn from the model | `references/instructions.md` |
| A video of the product: parts flying in, an exploded view coming together, labels, rendered in Blender from a published build; «ролик», «видео сборки» | `references/clip.md` |
| Any KiCad work: a schematic, symbols and footprints, placement, routing, silkscreen, DRC/ERC, «плата готова?», «проверь схему», a panel, fab outputs; a part's rating or datasheet to cite, an SMD marking; alternatives from JLCPCB's stock | the skill `hammerola-kicad` |
| Publishing a schematic, a board, its 3D model, Gerbers, a part's datasheet; a board of the project placed in the model (an enclosure, a stack of boards) | `references/boards.md` |
| After a build that changed a printable, and before handing a revision over | `references/handover.md` |
| What exactly a push builds; a variant, a version, a change made on the hub's page, a rejected push; reading a failed build's log | `references/publishing.md` |
| Starting a project, fetching a revision back, removing one, setting up a machine | `references/cli.md` |

## Talking to the person

**A direct question gets a one-line answer in the same turn**, from what you
know now. Searching comes after, never instead.

**A question to the person ends your turn.** Whatever depends on the answer —
geometry, a brief, a check, a default to use meanwhile — waits for it. A
question followed by work on an assumed answer has not asked anything.

**Where his words, taken literally, run against a rule of this skill, ask once
before acting**; doing the literal thing and mentioning it in the report has not
asked.

**A picture is a request to measure.** Before replying, name what is in it and
one number you took off it; never answer it with agreement. The picture is
already on disk, in the session transcript — extract it yourself, in the same
turn (`references/brief.md`), and never ask the person to save it.

**Shown the same place twice, the first answer was wrong at that address.** Name
the coordinate as a number and fix the part there — remove, add or move what is
wrong; do not explain again.

**No report on a failed attempt.** Until the part is right, one line: what is
broken in the part, and how much longer. No list of attempts, no self-analysis,
zero words of apology.

## Before there is any geometry

Nearly all the wasted time in the reviewed sessions was decided here, before
the first solid existed. The whole of it is in `references/brief.md`; these
lose the session on their own.

**A word is not a specification.** "Bracket", "mount", "holder" each name five
different objects. Say back what the object is as a shape, what it touches and
what holds it, what passes through it from end to end — water, air, silicone, a
trigger over its full stroke and back — and how it is made past the printer,
and end the turn there: the say-back is a question. Once he has answered,
commit a **block preview**: the whole layout in boxes and cylinders, as a
catalogue and an `assembled` view. It closes this phase, is not optional, and
is the project's first revision.

**A look is drawn by an image model, not invented in code.** When what the
person will see is free — a case on a desk, a housing, a figure — the block
preview and the geometry are built from the concept picture he picks
(`references/concept.md`).

**A constraint that is not a body does not exist.** Bought hardware, the wall,
the hand, the hose, the panel behind — all are modelled, though none is
printed, each as its own catalogue record: `hardware` for what is bought and
goes into the product, `mock` for scenery, and neither may stand on the plate
(the record types are in `references/model-py.md`).

**What he did not name is not in the product.** Hardware, a pocket or a boss for
it, an operation after printing (tapping, gluing, an insert), a feature added
for convenience — each exists once the person has named and agreed to it; what
he fits himself is one line in `ref/`.

**What fitting the part takes is stated, not asked.** Where the design limits
the tool, the reach or the order of assembly, say it in one line in the brief or
`ref/` («narrow channel: a thin screwdriver only, no drill driver»). Do not ask
what he works with, and build no check around a tool he never named.

**Look for the assembly ready-made in the background**, with your first step and
without waiting for it; the make-or-buy line is an offer made once, and with none
found nothing about buying is said (`references/brief.md`).

**Every number has a provenance.** A constant claiming to be measured cites a
line in `ref/measurements.md` through `checklib.measured(...)`, one derived from
a number you name is `checklib.derived(...)`, and an unmeasured one is DECLARED
with `checklib.estimated(v, "what would settle it")` — it builds and drives
geometry like any other. A module-level float with none of the three around it
is refused. The word "measured" in a comment with no line behind it is a lie.

**A size the person names for the space is a ceiling, not a target.** The part's
size comes from what must fit inside it, and the space enters one statement
only: needed ≤ available.

## While the work is running

**Edit the geometry yourself.** A number, a clearance, a primitive's position —
above all an edit following a review — is your own `Edit`, not a brief for a
subagent.

**A brief is a goal, absolute paths to what was found, and a criterion for
done.** Finding the source data is the lead's job; a subagent builds from it.
A brief takes nothing away that the job needs to finish or to be seen — pushing,
moving parts, an item of the definition of done; a limit goes into a brief only
when the person set it.

**A round of edits that moves no physical number is not started.** First write
one line: which quantity changes — envelope, volume, clearance, fit — and by
how much.

**Look at the part the way he will, and remove what you cannot explain.** After a
build that changed a printable, look at it alone, as a stranger would: whatever
makes you ask "what is that for?" has a job you can name in one breath, or it
goes. Before handing it over, a subagent without the history looks too, and the
part is done when its numbers stop moving. How, and the list of what publishes
green and is wrong: `references/handover.md`.

## The working cycle

```sh
hammerola connect                # once per project, in its git repository
hammerola build                  # the working copy -> the dev slot: YOUR eyes
git commit -m "..."              # a version is a commit on main
git push hammerola-<pid> main    # -> an immutable revision; `latest` moves to it
```

**`build` is what YOU look at, a pushed commit is what the PERSON looks at** —
split by audience, not by how finished the part is. Never hand over a `dev`
URL, not even as "have a look meanwhile": the next `build` replaces it. `dev`
keeps no history, and a `dev`-only project is not on the front page.

**Push after every change that moves a number.** Nothing rations `build`, and
with no kernel here an unpushed model is one nobody has looked at.

**Looking again costs no build.** `hammerola snapshot <revision>` draws a view
of a published build from any angle with parts hidden, `hammerola measure
<revision> <a> <b>` gives the smallest gap between two of its parts; both take
`dev` and `latest` (`references/model-py.md`).

A session ending on a `build` published nothing. **Everything a person is shown
is a pushed commit**, the block preview included. **Hand over its URL every
time** — `published: /project/<pid>/<sha>/` in the push's output, under the
hub's address — not once at the end, or the person waits or prints something
superseded. The `published:` line is the check of the link: a `curl` without
the token gets a 404 from every project whose guest view is off. The person is
signed in to the hub: give the link and say nothing about signing in, guest
view or a 404. The commit's subject is what a person picks a revision by. When
the line goes on with `— open comments: N` and the command that reads them, a
person has left notes on a build that nobody resolved: read them with
`hammerola comments` before the next change (`references/brief.md`).

**The push waits for the whole build** and exits non-zero unless the commit was
published: the hook refusing it is the build failing, with its log in the
output — "did not ship", not a warning. `build` likewise prints the log and
exits with `git push`'s code. A quarter of the hub's builds take over two
minutes: raise the timeout of the tool you push with, or push in the background
(`references/checks.md`).

What exactly a push builds, variants (a git branch each), `version.py`, a
change made on the hub's page, a rejected push and `-C`:
`references/publishing.md`.

## Four rules that break a push

**1. Only what is committed is published.** The hub takes the project's
directory from the commit as it is. A file the model reads and a document
`project.json` names have to be in git; what `.gitignore` lists is not
published, by a push or by `build`. `git status --ignored` shows what will not
be. A symlink or a submodule in the project's directory refuses the push.

**2. No `checklib.py` at a model's root.** The model's directory is first on
`sys.path`, so your copy shadows the image's: interference volumes go into one
copy and the build reads the other. Nothing goes red — the build warns,
publishes, and `metrics.json` lacks them. Likewise any file shadowing a module
the build imports.

**3. Nothing is installed for a model.** The image has `cadquery`, `trimesh`,
`numpy`, `matplotlib`, `Pillow` and the standard library; a `requirements.txt`
is read by nothing, since installing runs code inside the build. Put what you
need in project files the model imports.

**4. `model.py` runs on the hub** under CPU, wall-clock and memory ceilings: no
network, no environment, no subprocesses. Past a ceiling it is killed and
reported as a timeout.

## When a build fails

The log `build` and `git push` print is the whole account. **Read it from the
top**: the gate refuses in a fixed order, so the first complaint is the real
one.

The commands that read a log, what each kind of failure means, and `--force` for
a `checks()` of your own that is wrong: `references/publishing.md`.
