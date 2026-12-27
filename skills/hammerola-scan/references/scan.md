# Rebuilding a part from a scan or an STL

Read when the person hands over a mesh or a point cloud of an existing part to
rebuild as a model: a 3D scan of a real part (a broken one to replace, one to
fit against), or an STL whose CAD source is lost (a download, an old export).
The method is CNC Kitchen's ScanRuler reverse-engineering guides, put into this
hub's terms.

The mesh goes into the project as `ref/scan.stl` and is never edited. Numbers
are read off it with a script — trimesh, numpy and scipy, on your machine
(install them there if missing; the hub's image has them for `model.py`).
`pcsec.slice_mesh` cuts it into chains and `pcsec.primitives` reads a chain as
lines and arcs (`<skill>/scripts/`, `references/pointcloud.md`); least squares fits
a plane, a circle or a cylinder to the points of one face;
`mesh.ray.intersects_location(origins, directions, multiple_hits=True)` returns
every surface a straight line crosses — the probe for a single point and for a
sweep.

Several scans of the part, passes the scanner app could not fuse or Creality Scan
sessions go through `references/pointcloud.md` first: it registers them into one
cleaned cloud in the part's frame and measures it, and `pcl mesh` puts the
sessions' meshes (STL, or PLY with faces) into that frame as `ref/scan.stl`. A
point cloud (`.xyz`, `.asc`: x y z on a line, often normals after them) is read
with `np.loadtxt` (`trimesh.load` turns an `.xyz` into a `PointCloud`), and fits
work on its points as they are. Sections, rays and the deviation map need a mesh,
and nothing here triangulates a bare cloud: ask for the scanner's mesh export
alongside the cloud.

## First: a CAD export or a scan?

Decide before measuring anything, because the two are read in opposite ways.

| | CAD export | 3D scan |
|---|---|---|
| Vertices | on the true surface, to ~1e-5 mm | noisy samples near it |
| A flat face | long slivers, no vertex inside, plane residual ~1e-6 | thousands of small triangles, residual 0.01 mm and up |
| Round faces | rings that fit a circle with a round radius | rings that fit no circle exactly |
| Numbers | read exactly, then recognised as the design value | fitted, then snapped to a nominal within the tolerance |

A remeshed or decimated export reads like a scan: treat it as one and say why.

## A CAD export: read, don't fit

- **Group the faces** by the surface their vertices lie on: planes, cylinders,
  cones. The values come out exact; name the design value each one is (R3, a
  10.00 level, a 45° chamfer).
- **Find the frame.** Faces not square to the axes mean a part exported in its
  assembly position or tilted on a bed: work in the part's own frame and turn
  the result back as the last step.
- **Find the build axis**: the axis with most area in faces square to it and
  walls along it. A plate builds along its thickness, a bracket often along its
  extrusion axis, not Z. Mostly coaxial round faces and planes square to that
  axis is a turned part: one profile through the axis, revolved once.
- **Build in slabs**: every level square to the build axis is a step; between
  two levels the section is one exact profile — lines and arcs at their read
  centres and radii — extruded. Holes along other axes are cuts of their own,
  chamfers and rounds go on last, grouped by size. Each connected piece of the
  mesh is a body of its own.
- **Check by volume, not by eye**: the difference between model and mesh,
  extra and missing, as a share of the part's volume — about 1 % or less, and
  every cluster of difference over ~1 mm³ fixed or explained.
  `checklib.volume_difference(mesh, model, tolerance=0.01)` measures it:
  `mesh_only` is what the model lacks, `model_only` what it has too much of,
  each a `volume` and a `share`; a `grid_error` of a percent or two is normal
  and does not show in the difference, as both bodies share the grid. Each of
  `clusters` is a `"lump"` (a feature missing or extra) or a `"layer"` (a face
  standing off), with its `volume`, `centroid` and `flagged` over 1 mm³; a
  difference thinner than `smallest` is not seen, so give a smaller `cell` and
  a `box` round the zone. A mesh with any hole (`mesh_closed` false) — a scan,
  or a CAD export with one crack — gets a grid of at most 400 000 cells
  whatever `cell` asks, coarser than a closed mesh's: close a crack first, or
  give a `box` round the zone for a finer cell.
  `checklib.deviation` at a tolerance of 0.01 mm shows where.
- **Scaled after export** (a slicer's scale, inch to mm): 45° chamfers read as
  other angles in one direction, and heights are round only after dividing by
  one factor. Rebuild with the factor and report it with the design values.
- Say what it is: an exact geometric rebuild, not the designer's own feature
  tree.

## A scan: the method

**Measure from what the scan really shows, build the way the part's designer
did, and keep visible what is guessed.**

### 1. Check the scan before modelling

`pcqa.check` (`<skill>/scripts/pcqa.py`, `references/pointcloud.md` step 1) makes the
first three checks below and the CAD-or-scan call above in one go, on the mesh or on a
cloud: `python <skill>/scripts/pcqa.py ref/scan.stl --axis z` prints the scatter, the
source and by what, the open edges with the circles of the round ones and the skew of
the faces across z, and writes `ref/scan.qa.json`. Its warnings are what to say before
modelling.

- **Noise floor σ**: fit a plane to the largest clean face; its residual is
  the scan's noise. Nothing finer than about 3σ can be trusted.
- **Tilt between faces the part has parallel** (two sides of a plate): over
  about 0.3° is the scan or its alignment, not the part. Say so before
  modelling, and ask for another scan if there is one. (A plate's scan was
  1.3° out; a whole session went into whether its faces were tapered.)
- **Open rims are missing data, not holes**: through or blind is inferred
  unless both ends are seen.
- **A closed mesh is not a shell.** A scan exported "closed" is often the one
  skin the scanner saw with a cap pulled across its open rim: watertight, with
  a volume, and no inner surface. Cast a ray through a wall and count the
  crossings: two everywhere is skin and cap, a real shell gives four. Then no
  wall thickness comes off the scan — it takes a caliper, and that is said at
  the start; a search for paired surfaces on one skin returns the heights of
  steps, not walls. Cut the cap out before any deviation map
  (`scan.submesh([kept_faces], append=True)`): its vertices sit inside the part
  and measure nothing.
- **List at the start what the scan does not show** — the inside of pockets,
  deep channels, the far side of bosses — and say it once.

### 2. Classify, then set the tolerance T

The process, from what the surface shows: tool marks and sharp inside corners
are machined; draft, a parting line and even walls are moulded or die cast; a
rough skin and big fillets are cast or forged; layer lines are printed;
constant thickness with bends is sheet metal. Often two at once (a casting with
machined faces). Ask when unsure.

| Process | T, ± mm |
|---|---|
| Machined, ground | 0.02–0.05 |
| Injection moulded, die cast | 0.05–0.1 |
| Sand cast, forged, FDM printed | 0.3–0.5 |
| Worn, hand-finished, deformed | wider — say so |

**T = max(the process value, 3σ)**, plus about 0.1 % of the span on castings
and mouldings; machined faces of a casting are held to the machined T. T is
the `tolerance` of every `checklib.deviation` from here on, and it is said in
the report. In `model.py` it is `checklib.derived(...)` naming the process and
σ it came from.

On a moulded or cast part, **measure the draft early**: walls leaning 0.5–3°
explain faces that otherwise miss by the lean everywhere. Build the lean in
from the start.

### 3. The plan: regions, features, the target

- **Region inventory** before any geometry, from depth maps of the scan from
  every side (§6): each wall, tab, notch, lip, seat, rib, boss, slot, groove
  and parting line, small ones too, each with its function. (A mirror holder's three tabs,
  a notch in its bore and a lip were never on a list, so never built.)
- **Feature inventory with intent**: every hole, bore, pocket, boss and rib
  with its function and the nominal that function implies — clearance holes
  M4 → 4.5, M5 → 5.5, M6 → 6.6, M8 → 9; tap drill M6 → 5.0; catalogue bores 6,
  8, 10, 12, 15, 17, 20, 22, 25, 30; bosses 2–2.5 × the screw; ribs 0.5–0.7 of
  the wall; draft 0.5, 1, 1.5, 2, 3°; angles 15, 30, 45, 60°.
- **Snap to the nominal only when the measurement is within T of it**; record
  both, never snap across T. Positions too: a feature centred on what it
  belongs to and on its pitch, not where the scan put it.
- **How are such parts designed?** Name the part's class and write down how
  parts of that class are built — what the form grows from, which features
  share lines and planes. Build in that order: machined — stock, then every
  feature a cut; turned — one profile revolved, then off-axis features;
  moulded — outline on the parting plane, draft, shell, bosses, ribs; sheet
  metal — one skin at a gauge with its bends. (A pump housing built twice from
  the scan's shapes was withdrawn twice; the third, from how volutes are
  designed, stood.)
- **The target**: the share of the scan's surface within ±T —
  **90 %** on analytic parts (plates, turned, machined, sheet metal), **85 %**
  on castings and mouldings, **75 %** on freeform shells. He may set another.

### 4. Ask once, before the first feature

One message: the class, T, the target, the inventory, and these defaults —
then end the turn on it.

- One continuous body, even where the real part is two mouldings.
- Steps and warps under T are one surface.
- One round radius all the way round each edge loop.
- Functional markings modelled (polarity, arrows, scales); lettering and logos
  left off.
- Features on their design positions, not where the scan put them.
- Anything the scan cannot settle — through or blind, which face is the datum.

### 5. Datums

Align the scan by function: the face the part mates on, not the largest one.
A plate: its mounting plane, a line through two hole axes, a hole as origin. A
turned part: the longest clean cylinder as the axis, a shoulder as origin. A
symmetric part: find its mirror plane and report how far the scan is from
symmetric; symmetry is planned from the start, and the scan's asymmetry never
leaks into the model. A tilt that moves the far end by less than T is noise:
round it. `checklib.deviation` never moves the scan: apply the transform to
the mesh yourself.

The origin sits on fitted faces, never on the bounding box: a box moves with
the scan's ragged edge, a plane fitted over thousands of mm² does not. Before
applying the transform, check that its rotation has determinant +1: an axis
permutation with one sign wrong mirrors the part, a mirror looks right on a
roughly symmetric part, and it shows only when a chiral feature comes out
backwards — with every part built against it. The datum faces, their fitted
planes and the transform go into `ref/measurements.md`, so the frame can be
rebuilt from the scan alone.

### 6. Measure

- **Look at a feature before you measure it.** Draw it close up — its points
  alone (`pcv.render` on the points in its box) and a section across it
  (`pcv.section_png`) — and look at both pictures yourself before you fit it
  or say what shape it is. Where the picture shows no surface you could
  trace — holes, a lump, a thin wall's two faces run into one, a strip only
  a few point spacings across — the scan does not hold that feature: slice
  percentiles and face medians there print neat numbers that are noise. Say
  so, model it as `estimated`, and ask for a caliper reading or a photo.
  (A motor's 0.3 mm contact strip read as bent, then as tapering from 0.45
  to 0.25 mm thick; the scan there was a holed lump.)
- **Pictures say where; numbers come from fits, sections and rays.** Read the
  form off a depth map: the surface coloured by its height along the view
  axis, on a 10 mm grid (`trimesh.sample.sample_surface`, points binned to
  pixels, the highest kept in each). A step reads as a change of colour, and
  its number then comes from a fit or a ray. A shaded render of the whole
  noisy scan dithers into mush: recognise the object from it once, at the
  start, and look at each feature close up as above.
- **One line across a face does not measure it.** A sweep along one line can
  read a clean, steady step 60 mm long that is all artefact — a patch the
  scanner had in shadow, looking exactly like a moulded feature. Sweep two or
  three lines spaced across the face: a real feature holds on all of them, an
  artefact ends in both directions.
- **Sweep a feature end to end before fitting it.** Draft makes a pocket a
  trapezoid in plan, a floor runs flat and then climbs, a rib is 1.9 mm along
  its length and 4 mm at its head. A fit averages, and the average of a
  varying feature is true nowhere: look at the series, decide the shape, then
  fit each piece of it. When a fit and a sweep disagree, the sweep is usually
  right.
- Fit each face whole, not a patch of it, and say which surface you mean (a
  bore's inside, a boss's outside).
- Cut every pocket and hole at several heights: a circle in one slice may be a
  rounded rectangle in the next.
- Read every contour off the scan — a section, a footprint seen from above, an
  iso-line of a height map — as lines and arcs, never as a polyline of its
  points; tangent where the scan is smooth. `pcsec.primitives` takes any
  ordered chain, not only a slice's (`references/pointcloud.md`, step 5). A
  stretch that is neither, a freeform edge, goes in as `.splineApprox()` of its
  points with `tol` at the chain's noise (`chain_noise` in what `primitives`
  returns). A polyline carries the scanner's noise into the model: a board
  outline traced at 123 vertices came out with teeth of 0.2–0.6 mm along edges
  milled smooth.
- A face that looks flat is tried as a plane first; a doubly curved wall as a
  sphere or a torus before anything freeform.
- **Broken parts — read the break first.** A fracture is rough where its
  neighbours are smooth, has no draft or rounds where they have them, stops a
  wall mid-span, or leaves a feature with no twin across the part's symmetry.
  Rebuild the missing piece from its neighbours, mark it guessed, and ask when
  a "feature" sits at a break. (A bracket's broken-away end was read as a tooth
  and modelled; the person's notes undid it.)
- Threads on small holes: a striped wall, a fit with high σ. Size from the
  crest diameter: a crest of 5.1–5.2 rules out M5, so it is M6×1.

Every number goes into the model with its provenance (the skill `hammerola`, `SKILL.md`): a fitted
value is a line in `ref/measurements.md` — what was fitted, on which file, the
value, σ and the number of points — cited by `checklib.measured`. A reading
that turned out wrong stays in that file, marked wrong, with what showed it: a
wrong reading written down is one nobody repeats.

### 7. The loop: deviation map → worst place

The deviation map drives the design from the first feature to the last; it is
not a report written at the end. After every group of features:

1. Build with the scan measured against the model, behind a cached builder
   (each check worker imports the model afresh), its bands in `parts()` and a
   `deviation` view listing them:

   ```python
   @cache
   def measured():
       scan = trimesh.load("ref/scan.stl", force="mesh")
       bands, report = checklib.deviation(scan, bracket(), tolerance=T,
                                          thresholds=(T, 2 * T, 3 * T))
       print(f"deviation: {report.within} within, median "
             f"{report.median_absolute:.3f} mm, {report.minimum:.2f}.."
             f"{report.maximum:.2f} mm, {report.found} spots, "
             f"{report.feature_share:.0%} of the volume off T in features")
       for spot in report.clusters[:3]:
           side = "outside" if spot["sign"] > 0 else "inside"
           print(f"  {spot['nature']} {side}: {spot['volume']:.2f} mm3, depth "
                 f"{spot['depth']:.3f} mm at "
                 + ", ".join(f"{c:.1f}" for c in spot["centroid"]))
       for side, part in report.beyond.items():
           for spot in part["clusters"][:1]:
               print(f"  beyond, {side}: {part['count']} vertices, first "
                     f"{spot['volume']:.2f} mm3 at "
                     + ", ".join(f"{c:.1f}" for c in spot["centroid"]))
       return bands, report
   ```

   The print lands in the build log. Read `report.within[T]` there against
   the target, and look at the deviation view. A feature the model does
   not have at all: add `search_mm` between the largest deviation the loop
   must still see and the height or depth of that feature (about 10 T),
   and the scan further than that is listed apart in `report.beyond` —
   `in_model`, a recess or hole the model lacks, `out_of_model`, material
   it lacks — out of `within` and the medians; at the feature's full height
   or more it stays among the spots. Read `within[T]` against the target from a
   build without `search_mm`: with it, `within` covers only the surface
   left, and a small `search_mm` meets the target by dropping the very
   errors the loop is for. Thin walls: add `normal_limit_deg=80` with it,
   so a point of one face is not read against the face behind it; a point
   with no face turned its way within `search_mm` goes to `beyond` too.
2. Take the worst place — the spot with the most volume off T among those
   printed, `beyond` included. A `"feature"` spot is a shape to model;
   `"texture"` is roughness, layers or a casting's skin, not a shape. Before
   changing anything, cut a section across it, at its centroid and within
   its `box`, and read the scan against the model there: a band along every
   blend is one decision about blends, a field across a wall is the wall's
   form, a spot is a feature missing.
3. Fix the design there — the profile, the radius, the missing feature — not
   the symptom. Then leave a check in `checks()` that would have caught it,
   measuring the built solid (`references/checks.md` of the skill `hammerola`): probe down a column
   with `checklib.material_at` and compare where material starts with the
   fitted plane; sweep across an opening at several positions and require
   clear air; probe just inside and just outside a wall at the height that
   wall occupies — a probe at one fixed height misses a feature that sits
   lower; where the scan's profile varies, require the model's to vary — a
   saddle that came out flat goes red.
4. Build again. A place that has not moved after two tries: say so with its
   numbers and what you tried, and ask.

Done is the target met with every region built or named as left out — or his
sign-off on less after you said what is left. Short of that the reply says
**"not done"** with the open places, never "done with limitations". (A mirror
holder was measured once at the end and handed over at 62 % within T, its map
unseen. A fan reached 88.9 % with its blade roots removed and its blades
0.5 mm off, and was called done.)

Done, the comparison comes out of the model: the builder that calls
`checklib.deviation`, its bands in `parts()`, the `deviation` view and the
target in `checks()`. From then on neither the part nor the scan changes, and
every later build would spend its time on the same answer. The checks step 3
left stay in `checks()`, and the scan stays in `ref/`: when the part's form is
worked on again, the comparison goes back in for that time.

### 8. His comments on the part

He holds the part; you hold its mesh.

- **A coordinate in his comment is an address**: read the scan there and quote
  the number back, rather than guessing from a picture which feature he meant.
- **He says the scan is unclear somewhere: believe him.** A reading that holds
  in one patch only and disagrees with every clean stretch around it is an
  artefact, however steady it looks.
- **A region that matters with thin data** — an undercut the scanner could not
  see — is worth a rescan. Ask for it together with two or three faces you have
  already fitted, in the same pass; register the new scan by fitting those
  planes, not by eye, check the registration on at least three independent
  planes and quote the agreement.

### 9. The report

Only numbers from the last build — after the last change, never an earlier
run's. In the reply:

- class and T with its reason; σ of the scan; what the scan does not show;
- how it was modelled (the order from §3);
- every feature: function, measured value, nominal, and **M**, **P** or **I**:

  | Mark | Means | In `model.py` |
  |---|---|---|
  | M — measured | read off the scan within T | `checklib.measured`, a line in `ref/measurements.md` |
  | P — partly supported | snapped to a nominal, one end seen, a break rebuilt from its neighbours | `checklib.derived`, naming the measured line it came from |
  | I — inferred | no scan behind it: hidden inside, missing | `checklib.estimated`, with what would settle it |

- validation: share within ±T against the target, the signed and absolute
  medians, the extremes, and every place still over T with its cause — an
  error left, a documented omission, surface texture, or the real part's warp
  or asymmetry.
