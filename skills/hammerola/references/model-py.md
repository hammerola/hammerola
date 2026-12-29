# model.py: the contract, and where CadQuery bites

Read when writing or changing `model.py`: what the hub requires of it, and
which CadQuery operations fail quietly.

Contents: CadQuery traps — hollowing, fillets, flush cuts, a shelf made by
union, mirrored bounds, loft and taper, curves, screw bosses, a mesh that is not
watertight · the
contract — `parts()`, the record types, `views`, `checks()`, what `checklib`
offers, the artifacts a build leaves.

## CadQuery, where it bites

**Hollow with a boolean rather than `.shell()`.** On cadquery 2.8.0 `.shell()`
failed on 28 of 32 lofts and on 5 of 6 tapered stars and irregular outlines,
and on a box with every edge filleted it returned an invalid, leaking body
without raising. A plain box, a box with rounded vertical edges, a union of a
box with a cylinder or with two more boxes, and a tapered box it hollowed
cleanly. The boolean does not depend on what the body is:

```python
outer = (cq.Workplane("XY")
         .box(WIDTH, DEPTH, HEIGHT, centered=(True, True, False))
         .edges("|Z").fillet(CORNER_R))
inner = (cq.Workplane("XY")
         .workplane(offset=FLOOR_T)
         .box(WIDTH - 2 * WALL, DEPTH - 2 * WALL, HEIGHT,
              centered=(True, True, False))
         .edges("|Z").fillet(max(0.1, CORNER_R - WALL)))
body = outer.cut(inner)
```

**Fillet the largest radius first.** On a 40×30×8 plate the vertical edges
took R5 and then the top edges R1 or R3; with the top edges filleted first, R5
failed both times with `BRep_API: command not done`. Cutting before filleting
did not hurt: corner holes or a pocket cut first, then a fillet over their rims,
built 4 of 4.

**Never wrap a fillet in a `try/except` that shrinks the radius until it
works.** A failing fillet says the radius or the geometry is wrong, and the
`except` publishes a radius nobody chose with a log saying the build passed.

**A cut or a union flush with a face needs no overshoot.** A pocket flush with
the top, a box and a hole cut exactly through the thickness, a notch flush with
two faces and unions on a shared face or with coplanar tops all came out valid,
watertight and of the exact volume, 7 of 7.

**A shelf is cut, not unioned.** A union cannot lower material that is already
there: a ledge unioned into a solid blank leaves the blank as it was and
bridges what was meant to be open. (On cadquery 2.8.0 a 20 mm cube with a
20×10×5 ledge unioned in kept 8000 mm³; cut, it had 7000.)

**A mirrored feature takes its bounds sorted.** Built as `x0 = s * A`,
`x1 = s * B`, it gets a negative size at `s = -1`, and `.box()` with a negative
size raises `Standard_DomainError` — a kernel error, not a mirror. Take `min`
and `max` of the two.

**`centered=(True, True, False)` on `.box()`** puts the bottom at Z = 0, so
`.faces("<Z")` is the bed.

**`.hole()` cuts through the whole part**; `.cboreHole()` and `.cskHole()` are
the counterbore and the countersink.

**A positive `taper` in `.extrude()` narrows the shape**, a negative one flares
it — silently, either way.

**`.loft()` holds: reach for it, `.sweep()` and splines wherever the shape is
not a prism** — a funnel from a round inlet into a slot, a grip, a transition
between two profiles. On cadquery 2.8.0 sixteen pairs of sections — circle into
rectangle, hexagon into octagon, a star, a slot, a 60-point outline into 45
points, an outline into its own offset — lofted smooth and ruled into 32 valid,
watertight solids that each took a hole and a union; where the mid-height
section was known in advance, the loft's matched it within 0.25 %. What does
break:

- **Two many-point outlines with different vertex counts**, such as a traced
  silhouette and its offset: the kernel pairs the vertices itself, pairs them
  wrong, and the wall folds through itself — `StdFail_NotDone`, or worse a
  solid that passes `isValid()` with a section 10–19 % too large. Resample both
  outlines to one point count before lofting, and section the result at
  mid-height against the area you expect.
- **`.shell()` on a loft** failed on 28 of those 32; hollow it with a boolean
  (above).
- **Time follows the point count**: an 876-point outline took 10 s, 1738
  points 53 s. Simplify a traced outline first.

**`.extrude(taper=…)` is no safer stand-in.** Where the draft would close the
outline up before the top, it still returns a valid solid, of the wrong shape:
a star of radii 16 and 7 mm drafted 20° over 20 mm came back with a 242 mm²
top face and its mid-height section 9 % too large.

**A curve goes in as a curve, never as a polyline through points on it.**
Points sampled along a curve and closed with `.polyline()` make one flat face
per segment, and the viewer draws an edge between every two: on a part you hold
in one hand the facets show at a glance. An arc is `.threePointArc()`,
`.radiusArc()` or `.sagittaArc()`; a curve with a formula is
`.parametricCurve(f)`; a curve through computed points is `.spline(pts)`, with
`tangents=` where it meets a line or an arc, and the two sides of a blade are
two splines. `.polyline()` is for outlines whose corners are real: a hexagon, a
chamfer, a wedge.

**Drill a screw boss from its own top, to its own depth.** `.extrude()` leaves
the workplane where it was, and `.hole()` bores down from the workplane: drilled
straight after the extrude, the hole goes through the floor under the boss and
leaves the boss solid. `.faces(">Z")` is no way up either: inside a box it
lands on the rim of the walls. Lift the workplane by the boss's height:

```python
.pushPoints(SEATS).circle(BOSS_OD / 2).extrude(BOSS_H)
.workplane(offset=BOSS_H)
.pushPoints(SEATS).hole(SCREW_D + FIT_CLEARANCE, BOSS_H)
```

## The contract with model.py

The template `create` unpacks is the live example — read it rather than this
section. In short: `model.py` defines `parts()` and `views()`, may define
`checks()`, may `import checklib`, and may `import kicadboard` to place a KiCad
board of the project, which the hub exports on every build
(`references/boards.md`, «The board in the model»).

* **`parts()` — the catalogue, the one place geometry lives.** A non-empty dict
  of records, `{"lid": {"shape": <CadQuery object>, "kind": "printable"}}`, with
  `color`, `material` and `note` optional. Instead of `shape` a record may carry `mesh`, a
  `trimesh.Trimesh` the model loaded (`trimesh.load("ref/scan.stl",
  force="mesh")`): somebody else's geometry as a `mock`, or a part made
  elsewhere (a Blender sculpt) as a `printable`, which is exported as
  `<key>.stl` and `<key>.3mf` and has no STEP. A mesh is never `hardware`. `at`
  on a reference moves a copy of the mesh, as it moves a solid; the catalogue's
  mesh stays where it was loaded.
  **A sticker or a printed panel is one `mock` with a picture**, never
  rectangles cut by colour: `{"front_label": {"image": "labels/front.png",
  "size": (90, 50), "kind": "mock"}}`, a PNG committed beside `model.py`, its
  path from there, and the width and height it is printed at, in millimetres. It
  is a flat rectangle centred on the origin that faces +Z with its top towards
  +Y, so a face's own plane lays it on the face:
  `{"part": "front_label", "at": lid().faces(">Z").workplane().plane.location}`
  (check which way up that plane is). A picture on another picture, a sticker on
  a printed panel, goes 0.1 mm above it with `at`: in one plane the two tear each
  other in the preview, the GLB and Blender. Transparent areas of the PNG show what is
  behind: rounded corners and holes are drawn there. It takes `at`, `alpha`,
  joints and groups like any part, and `note`; it has its own colours, so
  `color` and `material` are refused, and it is in no STL, 3MF or STEP. The view
  file carries the PNG once per reference, so export it no larger than its small
  print needs. The page's comparison marks it changed when the PNG or the size
  changes.
  **The key IS the part's identity**: its export
  stem, its row in the viewer's tree, what views point at, its entry in
  `meta.json`; there is no display name. Letters, digits, dot, dash and
  underscore, a letter or digit first, up to 128 characters; `assembled`,
  `print` and `print-<number>` (the files of the beds) are reserved. An unknown key in a record (a misspelt `colour`) is a
  warning, and the part is painted by its kind. The viewer draws parts of one
  `color` together, so a view of thousands of parts turns smoother in a few
  colours than in hundreds: a hint for choosing them, never a reason to merge
  parts, which stay one record each.
* **`kind` is required and has no default**: `printable` is exported with
  download buttons; `hardware` is bought and goes into the product (a screw, a
  bearing, a heat-set insert); `mock` is scenery (the wall, the board the case
  closes over). No `printable` is required: a catalogue of only `hardware` and
  `mock` publishes. **`"export": True` on a `hardware` record** publishes that
  bought part as `<key>.step` with a download button — every body of its shape
  in one file, in the catalogue's frame, no STL or 3MF and no printability
  gates: the STEP a component card hands to KiCad or another CAD. The flag is
  refused on any other kind; without it a bought part has nothing to download.
  Colour follows the kind unless the record names one: a palette entry chosen
  by the KEY for a printable, dark grey for hardware, light grey for a mock.
  **`"material": "brushed-aluminum"`** says what a part is made to look like:
  the viewer's Studio mode and the standalone GLB (`published(hub)`) draw it
  so, the ordinary view keeps the colour above. A `color` written beside it
  replaces the material's own. The names:
  <!-- materials -->
  `chrome`, `polished-steel`, `polished-aluminum`, `gold`, `copper`, `brass`,
  `stainless-steel`, `brushed-aluminum`, `cast-iron`, `titanium`, `galvanized`,
  `plastic-glossy`, `plastic-matte`, `abs-black`, `nylon`, `acrylic-clear`,
  `glass-clear`, `glass-tinted`, `glass-frosted`, `rubber-black`,
  `rubber-gray`, `rubber-red`, `paint-matte`, `paint-glossy`, `paint-metallic`,
  `car-paint`, `ceramic-white`, `carbon-fiber`, `concrete`.
  <!-- materials -->
* **`views()` — tabs of REFERENCES into the catalogue.** A list of
  `{"id", "name", "parts": [...]}`; `name` captions the picker and falls back to
  the id, and `"views": {"<id>": "<name>"}` in `project.json` overrides it
  (where a rename on the hub's page writes it). **A view carries no geometry of
  its own.** Each entry of `parts` is:
  * `"lid"` — the catalogue part as it is;
  * `{"part": "pin", "at": cq.Location(...), "alpha": 0.6}` — placed by a rigid
    motion; `alpha` runs 0..1 and defaults to 1.0;
  * `{"part": "strap", "shape": bent, "deformed": "clamped round the pipe"}` —
    the one way geometry enters a view, for a part genuinely another shape in
    place. The reason is required and logged, and it is refused in `print`;
  * `{"group": "housing", "parts": [...]}` — groups nest and are presentation
    only: **no gate sees a group**. Its name obeys the key rule and may not be a
    catalogue key; nesting past 64 levels is refused. `"whole": True` on a group
    makes the scene pick it as one object — for a thing made of several meshes
    or solids that a reader picks as one (a sticker split by ink, a board's part
    split by colour); the tree still opens it onto its parts.

  **Group the tree the way the product comes apart.** The top level of a view
  is the product's units (case, battery, board, display), each part sits inside
  the unit it belongs to, and a unit made of units nests. Never fill a view by
  looping over the catalogue: that is a flat list in which nobody can find a
  part or hide a unit. Keys sharing a prefix (`charger`, `charger_inductor`,
  `charger_input_caps`) are a group already; its name may not be a catalogue
  key, so call it `charger_stage`. Every view of the product keeps the same
  groups. Only a model of a few parts stays flat.

  One part may be referenced any number of times — five pins, five references.

  **A joint moves a part in the viewer, by a slider, without a rebuild.**
  `HINGE = checklib.revolute("hinge", origin=(0, -WIDTH / 2, HEIGHT), axis=(1,
  0, 0), limits=(0, 110))` turns in degrees about `axis` through `origin`;
  `checklib.slider("drawer", axis=(0, 1, 0), limits=(0, 80))` slides in
  millimetres. Put it on a reference, `{"part": "lid", "at": LID_SEATED,
  "joint": HINGE}`, or on a group, which it moves whole; a joint on a group
  inside another rides on the outer one (an elbow on a shoulder). Value 0 is
  where `at` puts the part — what the gates check — so `limits` must hold 0,
  and `origin` and `axis` are in the view's frame with every joint at 0. Named
  positions go on the view, `"poses": {"open": {"hinge": 110}}`, any joint not
  named at 0. The same joint drives `checks()`: `HINGE.location(55)` is one
  position as a `cq.Location`, and
  `checklib.swept_clearance(HINGE.sweep(lid_as_assembled(), stops=12),
  build_base(), names=("lid", "base"))` runs the lid through the travel the
  slider shows.

  **An exploded view is one slider too.** `EXPLODE = checklib.explode("explode")`
  is a joint whose value runs 0..100 %, and each entry it moves carries its own
  vector: `{"group": "board", "parts": [...], "joint": EXPLODE.by((0, 0, 30))}`
  goes 30 mm up at 100 %, `EXPLODE.by((-20, 0, 0))` on another entry goes
  sideways, an entry without the joint stays. The vector is millimetres in the
  view's frame with every joint at 0, and 0 % is where `at` puts each entry, so
  the gates see the assembly. An entry inside an exploded group may carry
  `EXPLODE.by(...)` as well and goes the group's way plus its own — a
  sub-assembly coming apart inside the whole. `"poses": {"apart": {"explode":
  100}}` is the fully exploded picture in one click. An explosion has no
  `location` or `sweep`: it is a picture, not a motion to check.

  **Fasteners are never fused.** Each piece a person fits on its own — a nut,
  its lock nut, a washer, a screw — stays a solid of its own: one record
  referenced at each seat, or the pieces collected into one record with
  `cq.Compound.makeCompound(...)`, never joined with `.union()`. A union welds
  a nut to its lock nut and a washer to the screw head on it, and the
  assembly guide (`references/instructions.md`) then draws the pair as one
  piece and counts `1×` where the text says two.
* **Two view ids carry the gates.** **`assembled` is required**: the product is
  judged by it, parts are counted from it alone, and **every `printable` key
  must be in it** (alpha 0 does not count). A printed part that is not part of
  the product — an assembly jig — is left out by name and reason instead:
  `"absent_ok": [("drill_jig", "assembly jig, not part of the product")]`,
  the reason logged; show it in a view of its own. Nothing in `assembled` may
  overlap anything unless declared: `"interference_ok": [("nozzle", "seat", "threaded joint")]`,
  the reason required and logged. A `mock` is never asked; **`hardware` is** —
  a screw biting into its printed hole is a declared overlap.

  **`print` is the bed, and it is downloaded whole.** The build writes
  `print.3mf` from it: each reference an object of its own, where its `at` put
  it, standing on z = 0, offered on the page as `print plate` under 3MF and
  opened in Bambu Studio in one click. So a model of more than one printable
  lays out every one of them here, as many copies as one product takes; without
  a `print` view there is only each part's own 3MF. When the owner has named
  the printer, write its bed on the view in millimetres — `{"id": "print",
  "bed": (256, 256), "parts": [...]}` — and the page draws a bed of that size
  under each bed's parts, centred as Bambu Studio centres them: what hangs over
  the edge shows. If the parts do not fit, split them over beds:
  `{"part": "pin", "at": ..., "plate": 2}` puts a reference on bed 2 (no
  `plate` is bed 1), and each bed is a file of its own — `print.3mf`,
  `print-2.3mf`, … Lay the beds side by side in the view, their centres at
  least a bed's width apart so the drawn beds do not overlap, and assert each bed's footprint against the printer in `checks()`; the hub
  checks no size. Not knowing the printer, write no `bed` and keep one bed. Printables only; `at` may move a part
  and turn it about Z and nothing else — a tilt re-orients it, a mirror makes
  another part. No two parts inside one another unless declared:
  `"nested_ok": [("shim", "ring")]`. Both lists name CATALOGUE KEYS and cover
  every instance of the pair; one reference cannot be exempted alone.
* **`"note"` on a record** — `{"shape": screw, "kind": "hardware", "note":
  "M3x8 DIN912"}` — is the AUTHOR's note, shown beside the part in the browser:
  what the geometry cannot say (catalogue name, datasheet, the fit taken, why a
  number is what it is). One line of **plain text**: nothing in it is parsed, a
  link is not clickable, and `<`, `>` and control characters are refused. At
  most 200 characters, at most 10 000 records a catalogue; an empty note is an
  error, so leave the key out. It is neither the viewer's own note nor a
  comment.
* **What a `printable` owes.** It becomes `<key>.stl`, `<key>.step` and
  `<key>.3mf`, and **it is one fused body**. The gate reads `.val()`, the first
  body on the stack, alone: only it is validated, measured, written to the STL
  and rendered. So `plate.add(bosses)` publishes green with the bosses missing
  from the STL, the 3MF and the preview while the STEP has them, and
  `pushPoints(...).box(..., combine=False)` REPLACES the stack and loses the
  base. `assembled.stl` is glued from every body of the view, so its `N parts`
  in the log and the footer counts bodies, and more than the view holds means a
  printable not fused (a plate with three bosses added: `volume 9.60 cm3`,
  `4 parts`; replacing it: `0.22 cm3`, `3 parts`). Only disconnected pieces are
  refused (`N disconnected pieces, not one body`): fuse them, or give each its
  own record.

  A `mesh` printable is held to the same — closed, one body, standing on a
  face, a positive volume — but each failure is
  a `warning: printable '<key>' (a mesh) …` line in the log and not a refusal:
  the STL and the 3MF are published either way, so read those lines before
  calling the part printable. The interference gate does not measure a pair
  with a mesh on either side and says how many it skipped; `hammerola measure`
  measures such a pair on the mesh. `hammerola diff` shows a mesh's numbers as
  any part's, but `--material` and the page's comparison fuse STEP solids and
  leave a mesh out.
* **`checks()`** — optional, for what is specific to this part: fits,
  clearances, hardware, bed size (nobody's real machine until someone says
  which printer this is for). It fails by `assert cond, "why"` or by
  returning a list of problem strings. A `checks()` that provably holds no check
  fails the build.
* **`published(hub)`** — optional: what the project does with a revision outside
  the hub, such as putting its model on a website. Define it at the top level of
  `model.py`. The hub calls it once git has accepted a push and moved its
  branches, once for each branch whose `latest` moves — after a build, after a draft's build was taken
  for the commit, after the branch moved onto a commit built on another branch —
  and after files changed on the page were built and moved their branch, with
  the model of the revision that becomes `latest`; never for a draft, a check
  worker, a name changed on the page or a push that leaves `latest` where it
  was. `hub.glb(view, parts)` is one view as GLB bytes, its parts in their
  materials where they name one (the viewer's ordinary view shows colours
  alone): `view` is a dict shaped as an entry of `views()`, `parts` a catalogue
  shaped as `parts()` returns. `hub.compress(glb)` returns it Draco-compressed
  and simplified (gltf-transform's `optimize`, with Draco and a simplification
  error of 0.001 of the mesh's extent); text drawn as geometry, such as a
  sticker's, falls apart at that and keeps its letters with
  `hub.compress(glb, simplify_error=0.0001)`, about twice the bytes. `optimize`
  flattens the tree into one mesh a material; with five or more materials they
  lose their names, and the ones that differ in colour, metalness and roughness
  alone become one, without their separate grain. `hub.compress(glb,
  flatten=False)` keeps each group of the view a node of its own, by its name,
  for a page that hides or shows it. A board shown outside without its routing
  takes `records(..., copper="none")` or `copper="pads"` (`references/boards.md`).
  The hub keeps nothing of it: the function sends the bytes on itself, with what the
  environment gives it — the hub's variables named `BUILD_ENV_*` reach the build
  and `published()` under the same name, and the hub adds `HAMMEROLA_PROJECT`
  (the project id), `HAMMEROLA_VARIANT` (the branch) and `HAMMEROLA_REVISION`
  (the commit; `dev` in the build of a draft). In a build the three name that
  run: a draft's build taken for a commit saw `dev`, and a build reached by
  moving a branch saw the branch it was built on, so only `published()` knows
  the revision for sure. Send with `urllib.request`: the image pins no HTTP
  client for models, and one a dependency pulls in can go with it. It runs in the build queue under a build's ceilings,
  in the project's directory, and its output is printed in the push. If it
  raises, the push still goes in: the output says `warning: published() for
  <variant> …`, `latest` moves, and what is outside stays as it was; nothing
  outside is removed with a variant or the project.

  ```python
  import os
  import urllib.request

  def parts(copper="all"):
      return {**AMP.records("amp", at=AMP_AT, copper=copper),
              "case": {"shape": case(), "kind": "printable"}}

  def published(hub):
      if os.environ["HAMMEROLA_VARIANT"] != "main":
          return
      catalogue = parts(copper="none")
      glb = hub.compress(hub.glb({"id": "site", "parts": list(catalogue)}, catalogue))
      urllib.request.urlopen(urllib.request.Request(
          f'{os.environ["BUILD_ENV_UPLOAD_URL"]}/{os.environ["HAMMEROLA_PROJECT"]}.glb',
          data=glb, method="PUT",
          headers={"Authorization": "Bearer " + os.environ["BUILD_ENV_UPLOAD_KEY"]}),
          timeout=60)
  ```
* **`import checklib`** — reusable checks, none of which runs unless you call
  it. Assembly: `pairwise_interference`, `mating_face_flat`,
  `material_under_head`, `swept_clearance` (a moving part through a fixed one),
  `tool_access` (does a driver reach the screw and turn). Manufacture:
  `unsupported_area` (overhang at the print orientation), `thin_walls`,
  `minimum_feature` (the smallest thing the nozzle lays). Against a sample:
  `deviation` measures a scan of the real part against the model and returns
  coloured bands for `parts()` — blue where the scan is inside the model, green
  inside your band, red outside — with signed and absolute medians, the
  extremes, the fraction inside each threshold and the spots off it ranked by
  volume (`references/scan.md`, the deviation loop); it cleans up its own mesh,
  so the no-meshing rule in `references/checks.md` does not reach it.
  `volume_difference` measures the material a model and a mesh do not share —
  a rebuilt CAD export against the export — as volumes, shares of the model
  and clusters (`references/scan.md`, check by volume).
  `material_at` is the fast
  point probe; `volume` and `is_empty` say whether a boolean left anything
  (`assert wp.vals()` cannot); `section` times a stretch of `checks()` in the
  log; `check` registers a unit the hub runs in a worker of its own (see
  «Keeping checks fast enough to run» in `references/checks.md`); `revolute`,
  `slider` and `explode` declare a joint (above). Each reads
  EVERY body of the part it is
  handed, `.add()` assemblies included. It lives in the hub's image; nothing to
  install or vendor.

That is all of `checklib`, and the gate is all of the hub: **nothing calls a
helper for you**, so a model that never calls `unsupported_area` publishes green
with a face hanging in the air. Provenance (`references/brief.md`) is the one
thing checked
strictly. Of the bed the gate reads the layout, not the printing: parts inside
one another by over 0.05 mm on all three axes, or a part re-oriented onto the
plate, refuse the build, and the air between parts, adhesion and the machine's
size are read by nothing but a picture.

**The `print` picture is the cheapest check, and the only one of the BED.** A
build renders an isometric PNG per printable, one of `assembled` and one of
`print`, and none of any other view (the `<stem>_card.png` beside the last two
is the front page's tile, not for you). Look at `print_preview.png` after every
build that moved a part or a view: a part face down, on edge or off the plate
shows there and nowhere else. No `print` view means no plate, and the log says
so. Each picture comes off its stem's own STL, with a footer:
`Bounding box: 60.0 x 20.0 x 6.0 mm`, the triangle count, and `watertight` — on
a plate or an assembly, `N parts`.

**`hammerola artifacts <build>`** brings every picture worth looking at into
`.hammerola/`, with each part's STL/STEP/3MF, `assembled.stl` and, given a
`print` view, `print.stl` and the 3MF of each bed. It takes `dev` and `latest` too, so it works straight
after a `build`. Never assemble a picture's URL by hand: the command asks the
build what it published.

**`hammerola snapshot <build>`** draws one view of a build that exists, on the
hub, without building it again: `--view VIEW` (default `assembled`), `--angle`
one of `iso`, `front`, `right`, `back`, `top`, `bottom`, `multi` for all six on
one sheet, or `ELEV,AZIM` in degrees (a negative one as `--angle=-30,45`),
`--hide NAME` for each part or group in the way, `--output FILE` (default
`.hammerola/snapshots/`). It prints where the PNG landed. A part's name is its
key in the catalogue, a group's the one `views()` gives it, and a group goes
with everything in it: `--hide amp` takes a whole board out. Every group of
that name goes, so with several boards in the view hide one board's `U1` by its
keys (`amp_parts_U1_…`). A wrong name is refused.

**`hammerola measure <build> <a> <b>`** prints the smallest distance between two
parts of one view (`--view`, default `assembled`), the two closest points and
how it was measured: two printable solids exactly, on their STEP; a pair with
anything else, or with a `deformed` reference, on the view's mesh, which can
differ from the true gap by up to the tolerance it names either way — larger on
convex faces, smaller on concave ones such as a hole — and reads a part wholly
inside the other as the gap between their surfaces. `0 mm` is touching or
overlapping, and on the mesh also within that tolerance; a part placed several
times gives its nearest pair, named.

**A size comes back three ways**: the footer, `metrics.json` and the log.
`curl -H "X-Hammerola-Token: <token>" <hub>/project/<pid>/dev/metrics.json` gives
`bbox_mm` for every PRINTABLE right after a `build`; hardware and mocks are
measured nowhere. Without the header a project whose guest view is off answers
404, as if there were no such project. A hub behind a password proxy refuses a
bare `curl`; the log's per-part line gives the same sizes. The log prints
`<part>: … cm3, …x…x… mm, first layer … mm2, overhang … mm2` per part, the
assembly's line, and, after an earlier `dev` build, a `metrics vs dev:` block of
what moved. So a `print()` is for what the build does NOT measure — a
clearance, the one gap this round is about. The log keeps the FIRST 1 MiB of
stdout and stderr merged: print short and early. `hammerola diff <old> <new>`
compares two *published* revisions and refuses `dev`.
