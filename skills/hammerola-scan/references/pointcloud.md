# Point clouds to CAD numbers

Read when there is more than one scan of a part, a point cloud rather than a clean
mesh, a scan the scanner software could not fuse or that lost detail when fused, or a
Creality Scan project to take sessions out of. This turns them into one registered,
cleaned cloud in the part's own datum frame, measures it (planes, sections, heights,
wall positions) and asks the owner for the photos and caliper readings the scan cannot
give; `references/scan.md` then governs the modelling and validation.

Professional reverse engineers skip the scanner's mesh fusion — it eats edges and
small features — and model straight on the point cloud. So does this: register the
passes yourself, keep every point, measure on the cloud. The one
fusion worth taking is Creality Scan's per-session Fused.ply: it is rebuilt from all of
the session's frames and keeps the edges (see the Creality Scan section).

```
<skill>/pcl/                     Rust, rayon; all heavy lifting: `pcl`, its sources
<skill>/bin/<target>/           `pcl` built for macOS on Apple silicon, Linux x86_64, Windows x86_64
<skill>/scripts/pcv.py           Python: read PLY and meshes, render, sections, frames, annotate, face maps
<skill>/scripts/pcfit.py         Python: fit a plane, circle, sphere, cylinder, cone; circles in slices
<skill>/scripts/pcsec.py         Python: sections as chains, lines and arcs; stacks of sections and their trends;
                                 outlines of a face or a view as a circle or lines, arcs and fillets (view_mask, contour)
<skill>/scripts/pcqa.py          Python: check a scan in one call: scatter, CAD or scan, open edges, skew of faces
<skill>/scripts/crealityscan.py  Python: session clouds out of Creality Scan project folders
<skill>/scripts/crealityfuse.py  Python: Creality Scan's own Fusion on a copy of a project (macOS, Windows)
<skill>/scripts/clean.py         Python: remove the turntable, table and background from a session cloud
<skill>/scripts/markers.py       Python: register Creality Scan sessions by the markers the scanner saw
```

`pcl`, `pcv.py`, `crealityscan.py`, `crealityfuse.py`, `clean.py` and `markers.py` are
MIT-licensed, © Erop1928 (`<skill>/pcl/LICENSE`).

`pcl` comes built for macOS on Apple silicon, Linux x86_64 and Windows x86_64, and is
built from its sources on any other machine (below, "Setting up a machine"); run it
with no arguments for the command list. Python side:
`sys.path.insert(0, r"<skill>/scripts"); import pcv`.

Speed reference (a 32-thread desktop): read a 1.7 M-point ASC 0.08 s (numpy
`fromstring` 20 s+); align four 1.4–2.2 M-point passes 19 s; plane extraction on 3 M
points 2.5 s. CPU is enough at these sizes; do not reach for the GPU until a step
takes minutes.

## Straight from the scanner's project folder (Creality Scan)

An ASC/STL the owner exported is one session, often the fused or worst one. The
scanner app keeps every session's cloud in its project folder: take them from there.

```
python <skill>/scripts/crealityscan.py list               # projects, sessions, result files, newest first
python <skill>/scripts/crealityscan.py export "My scan" OUT --dry-run # the cleaning only, seconds: pictures, nothing fused
python <skill>/scripts/crealityscan.py export "My scan" OUT # OUT/<project>_s<i>.ply + a 4-view sheet each
```

- Root: `%LOCALAPPDATA%\Creality\CrealityScan\Projects\<project>` on Windows,
  `~/Library/CrealityScan/Projects/<project>` on macOS; elsewhere the script searches
  (or set `CREALITYSCAN_PROJECTS`). `project.obp` lists
  the sessions in scan order. `export` takes each session's `result/Fused.ply` when the
  app has fused it (Fusion). A session the app has not fused, export fuses itself on
  macOS or Windows with Creality Scan installed: `crealityfuse.py` runs the app's scan
  library on a copy of the project (the owner's folder is only read): an APFS clone of the
  whole project on macOS, on Windows a copy of only the sessions asked for (1–2 GB each,
  seconds on an SSD) in `%TEMP%`, removed afterwards. The skill is pinned to that library's version 3.5.7: on
  first use it and the libraries it loads are copied out of the app — into
  `~/Library/Caches/pointcloud-skill/liborbbec_scan-3.5.7/` (207 MB) on macOS, the whole
  `Plugins\x86_64` folder into `%LOCALAPPDATA%\pointcloud-skill\lib_orbbec_scan-3.5.7\`
  (330 MB) on Windows — and that copy is
  used from then on, so an app update cannot change the calls under the skill; with no copy
  and another version in the app, index.txt names that version and export falls back to
  model.ply (below). Fusion runs with super detail on, the
  library's default voxel capped at 0.06 mm but not below the finest voxel the library
  allows for the scan after cleaning: 0.09–0.1 mm while a whole turntable and background are
  left in, 0.04–0.05 mm for the same sessions after deleting them in the app. So before
  fusing, export removes the turntable or table and the background from every session it
  fuses itself (`clean.py`, through the library, on the clone): the owner does not clean
  in the app. It finds the plane the object stands on and drops everything below it, a
  ~0.6 mm strip above it where the object touches it (the object's own bottom at the
  contact goes with the strip), and every piece not attached to the object; a marker
  anchor touching the object stays. The object is the piece nearest the middle of the
  table's visible surface, so marker anchors at the turntable's rim go even when they are
  larger than the part, and a part held on a stand the scanner does not see stays. A cloud with no support plane loses only the small
  pieces not attached to the object. Fusion
  takes 0.5–5 min per session on an M4 laptop (262 s for 5 100 frames), so give export
  minutes when several sessions need it. index.txt says it was fused here and at what
  voxel, and what the cleaning removed; `<project>_s<i>_clean.png` shows the cloud before
  (grey below the plane, red the strip, orange the pieces dropped) and after: look at it.
  Fusion brings back fragments the raw cloud did not have (streaks at the level of the
  table that was cut off), so export then drops the small pieces (under 1 % of the object)
  of the fused cloud not attached to it: the session's line says how many ("after
  fusion: ..."), and
  `<project>_s<i>_detached.png` shows them.
  Fusion takes minutes and a wrong cut shows only after it, so run `export --dry-run` first:
  it runs only this cleaning, on the same cloud in the same way, so its ids are the ones the
  real export uses, fuses and copies nothing, and writes for each session export would clean
  `<project>_s<i>_clean.png` with the id of every candidate piece for the object drawn
  beside it and joined to it by a line, or `<project>_s<i>_planes.png` where the detector
  cannot tell which plane the object stands on (its line in index.txt is REFUSED, with the
  reason; the other sessions are still cleaned and drawn; exit code 2). Open every picture
  and decide, as the agent: for a refusal take the id of the plane directly under the
  object (the turntable disc, not the table under it), or `none` if the session has no
  table, and pass `--plane s<i>=<id>` (or `=none`); when `_clean.png` kept the wrong piece
  (a marker anchor instead of the part), pass `--object s<i>=<id>`, the id joined to the
  right piece in the "before" views. Repeat the dry run with those choices until every
  picture is right, then run export without `--dry-run` with the same choices; without
  `--dry-run` a refusal or an id the session does not have (a FAILED line) still stops the
  run before any fusion.
  The detector cuts only by a plane that has almost nothing under it and reaches well
  beyond what stands on it; a base or ledge of the part that looks like a table from above
  leads to a refusal, and the answer is then the table's id, never the part's. A turntable
  almost entirely covered by a large part may be left in ("cleaning: nothing to remove" or
  "no support plane found").
  When `_clean.png` shows a wrong cut that `--plane` and `--object` cannot fix (the table
  left in, the part cut), clean that session in the app
  by hand AND press Fusion there, then export again: export copies app-fused sessions as
  they are, while a session the app has not fused is cleaned again by the detector. When the scan's minimum still held the voxel
  above 0.06 mm after the cleaning, the line says so: relay it to the owner. Where fusion is unavailable or fails, export copies the raw
  `result/model.ply` (x y z intensity nx ny nz, ~0.07–0.14 mm spacing) cleaned the same
  way and prints a line asking for Fusion on that session in the app: relay it to the
  owner. `pcl` and `pcv` read either file as is. Fusion rebuilds the session
  from all of its frames: 7.9 M points against 0.36 M in model.ply for one session of a
  90 mm part. In a Fused.ply the app made, the turntable, table and clutter around the
  part are gone only where they were deleted in the app, and a deletion made on the fused
  mesh reaches Fused.ply alone; export copies those as they are. Export cleans each session
  it fuses itself and the raw model.ply it falls back to; left in, they can be larger than
  the part and outweigh it in registration. Pieces missing from model.ply can come back
  in Fused.ply: in one project up to 3.6 % of a session's vertices, fragments up to 30 mm
  across and 20 mm off the raw surface. The export sheet shows them.
  On that 90 mm cylinder Fused.ply was as flat and as sharp as model.ply (end face rms
  0.029 vs 0.031 mm, rim at full radius 0.1 mm below the face in both) with fewer
  outliers. `--fused` also copies the app's merged `Mesh.ply`.
- Sessions of one project are in separate frames: `pcl align OUT s1.ply s2.ply ...
  --global 1`. Three sessions of a sprayed medium-format holder registered at p50
  0.04–0.08 mm, overlap 46–91 %. Check the merged sheet coloured by session: a
  door or slide that moved between sessions shows as two copies.
- `resources.obscan` (SQLite) holds the raw frames, poses and markers, but its
  blobs are encrypted (the app ships aes256.dll). Leave them alone: Fused.ply is that
  data reconstructed by the app's own library, and export fuses a session the app has not.
- The app may still be writing (`-wal` files): copy, never write into its folders.
- Look at older projects too: the camera body or the part's mating piece is often
  already scanned there (a camera body next to its film holder).

## The pipeline

1. **Look at what came in.** `pcl info *.asc *.stl` — counts, normals, bbox, spacing.
   Scanner ASC exports usually carry normals (x y z nx ny nz) — keep them, they
   orient everything downstream. An STL of a pass is the same points triangulated;
   `pcl` reads either.
   Then one picture per pass (`pcv.render`) to know what each saw.
   Check each pass, and later the cropped `part.ply`, before measuring anything:
   `python <skill>/scripts/pcqa.py pass.ply --out qa.png` (`pcqa.check(P, N)` beside
   `pcv`; a mesh is `pcqa.check(V=V, F=F)`) prints the scatter (rms off the plane
   through the points within the larger of 0.5 mm and 4 spacings, a spacing being the
   median distance to the nearest point; median and p90 over 5000 of them), CAD export
   or scan and by what, the open edges, all of their length, in loops with the circle of
   each round one (a mesh's open chains and branchings, where it is not manifold, are
   listed and measured; an unbranched chain, such as a rim short of an edge, may get a
   circle, a branching not), and per axis the thickness between the faces met from either
   side with its skew;
   it writes `pass.qa.json` beside the file and draws the scatter and the edges. A pass
   is in the scanner's frame, so its skews say nothing; on the part in its frame give
   `--planes planes.json` (the σ of the largest plane, the angle between planes facing
   each other) and `--axis` the axes across which faces should be parallel. A skew of
   0.3° or more is the merge or the alignment, or a real wedge: decide before modelling.
   A loop is round by its spread across its circle's axis, not along it: a bore the
   scanner saw into ends in a loop ragged along the bore, inside it rather than at its
   mouth, and that loop keeps its circle (a box's ⌀4 corner holes, ragged over 2–2.6 mm:
   ⌀4.006 and ⌀4.265, rms 0.10 and 0.09 across). The circle's plane follows the ragged
   edge (18° and 28° off z there): for the bore's diameter fit it with `pcfit.cylinder`.
   - **Cut off a marker anchor set on the part** in each pass's own file before `align`:
     moved between passes, it lands in the merge and in the mesh once per pass.
     `pcl planes pass.ply --json p.json --out p_labels.ply` numbers the faces; render
     `p_labels.ply` coloured by tag with the ids at the centroids (`pcv.annotate`) and
     pick the face the anchor stands on. Flip that plane's `n`, `d` if the median of
     `P @ n - d` over the pass is positive (the part then lies on the negative side), and
     render the points with `P @ n - d > 0.5` in another colour: if they are the anchor
     alone, drop them all; if a feature of the part sticks out of that face too (a boss, a
     cable gland), limit the mask to a box around the anchor. Write a PLY pass with
     `clean.read_ply` and `clean.write_ply(dst, head, V, keep, F)`, which keeps the
     triangles whose three corners stay, so a fused session still meshes; another format
     with `pcv.write_ply`. On a power supply case with the anchor on opposite faces in its
     two sessions this dropped 1.58 M points of 8.8 M and of 9.3 M; the patch under the
     anchor's foot that each session never saw is covered by the other in the merge, and
     the second session's pose changed by under 0.001 mm.
2. **Register.** `pcl align OUT 1.asc 2.asc 3.asc 4.asc`
   - Passes from one scanner project usually share a coordinate system to a few mm
     (check: equal bboxes). Then ICP from identity is enough. Passes with
     unrelated frames (separate projects, the part flipped and re-zeroed):
     add `--global 1` (FPFH features + RANSAC, candidate poses refined by ICP; below).
   - **Two sides of a part (flipped between passes) overlap little — often 8–15 %.**
     ICP is then weakly constrained and drifts (0.77 mm in one round on a snap-fit case
     half), worse if a loose part moved between passes. If the scanner aligned the
     sides by its markers (equal bboxes), `--keep 1` keeps that alignment; compare
     both with `pcl dist` (more matched points at the same p50 wins). The report
     flags pairs under 15 % overlap.
   - **Bboxes that differ by centimetres mean separate frames: use `--global 1`.**
     ICP from identity lands in a false minimum that looks fine by rmse: on the
     front half of a snap-fit case it gave 11–13 % overlap and p50 0.065 mm, while FPFH+RANSAC
     gave 70–74 % overlap and p50 0.024 mm. Low overlap after plain ICP is the
     tell; try `--global 1` before `--keep 1`.
   - **How `--global 1` picks a pose.** It starts coarse: a voxel that leaves about 3000
     points in the larger scan, FPFH features, RANSAC. The 5 best RANSAC poses that lie at
     least 10 voxels apart (RMS over the scan) are each refined with the same multiscale
     ICP as the rest of `align`, on the full 0.25 mm clouds. After each coarse ICP stage a
     pose drops out when it reaches a pose another one reached after the same stage and
     went on from (followed once, not twice), when its fitness is under 0.3 of the best
     one, or when its rmse is over 2.5× the best. Levels only add poses: the winner is the lowest final rmse among all poses
     refined so far, at any level. A level is unresolved when RANSAC found no pose, when
     under 22 % of the winner's points found a surface, or when a different pose comes
     within 1.2× of its rmse — a cylinder end for end, a square box turned 90°. Then the
     next level doubles the points, down to `--voxel` (default 1 mm). An unresolved level
     that found no pose the earlier levels had not (all its poses within 1 mm of ones
     already refined) ends the search too: more points would not change the choice. The
     result is the same for any thread count. The log of a rounded square box:

         global probe: 657 pts at 4 mm, ICP pyramid 0.1s
         global level 1: voxel 1.87 mm, 2813 / 2787 pts, 385 correspondences, 5 poses, ransac 0.1s, icp 1.4s
           pose 0: 18 inliers -> fitness 0.392 rmse 0.2265 mm (36 it)  <- pick
           pose 1: 13 inliers -> fitness 0.406 rmse 0.2454 mm (40 it), 57.69 mm from pick
           ...
           pose 4: 8 inliers -> fitness 0.038 rmse 1.9615 mm (2 it), stopped at voxel 2.00, 88.06 mm from pick
           pick so far: level 1 pose 0 fitness 0.392 rmse 0.2265 mm, runner-up level 1 pose 1 rmse 0.2454 mm, 57.69 mm away
           unresolved (runner-up within 1.2x of its rmse) -> next level
         global level 2: voxel 1.32 mm, 5473 / 5406 pts, 744 correspondences, 5 poses, ransac 0.1s, icp 0.3s
           pose 0: 17 inliers -> fitness 0.392 rmse 0.2265 mm (36 it), same as level 1 pose 0, 44.91 mm from pick
           pose 1: 13 inliers -> fitness 0.888 rmse 1.5634 mm (40 it), stopped at voxel 2.00, 43.43 mm from pick
           pose 2: 15 inliers -> fitness 0.316 rmse 0.0425 mm (40 it)  <- pick
           ...
           pick so far: level 2 pose 2 fitness 0.316 rmse 0.0425 mm, runner-up level 1 pose 0 rmse 0.2265 mm, 44.91 mm away
         global: level 2, voxel 1.32 mm, 5473 / 5406 pts, pick level 2 pose 2 fitness 0.316 rmse 0.0425 mm, 15 inliers of 744 correspondences, 2.0s

     `stopped at voxel` — dropped after that ICP stage, its numbers are from there;
     `same as level L pose P` — reached a pose already refined, not refined again;
     `pick so far` — the winner over all levels up to this one;
     `unresolved (...) -> next level` — the level did not decide; `... -> stop` — it did
     not decide and found nothing new, so the search ends there. Level 1 here picked a
     wrong turn of the box, but another turn came within 1.2× of its rmse; level 2 found
     the right one at a fifth of that rmse.
   - **`WARNING <scan>:` lines** open `report.txt` (and appear in the log). *Ambiguous
     down to voxel 1.00 mm* or *ambiguous at voxel N mm, which found no pose the coarser
     levels had not*: two different poses fit about equally; the lower rmse is
     used — look at the merge coloured by scan and decide on a chiral feature, as for a
     near-symmetric part above. *Only N % of its points found a surface on the
     reference* (under 22 %): the scan probably shows a different object or shares no
     surface with the reference, and its place in `merged.ply` is not to be trusted. When
     several scans get it, the reference may be the odd one out: try another `--ref` or
     align a subset of the scans. Correctly registered Creality Scan sessions reached
     26–96 %, and two sides of a flipped part (8–15 % overlap, above) fall under the line
     too: check such a scan with sections against the others before dropping it. The
     line does not catch a small scan of another object laid onto a large reference with
     a table or clutter in it: such a scan finds 20–45 % somewhere on it.
   - **Creality Scan sessions the clouds do not register** (`WARNING` lines, sheet.png
     wrong) are registered by their markers: export wrote `<project>_s<i>_markers.txt`
     next to each session of a project with two or more. `python <skill>/scripts/markers.py
     align OUT/mk s0.ply s1.ply ...` (`--ref` as in align) leaves out the table's markers,
     finds groups of markers that sit alike in a session and the reference, takes the
     group whose pose lands most of the cloud on the reference and writes `T{i}.txt`
     (align's convention) and `report.txt`. Then `pcl apply s1.ply s1_m.ply --T
     OUT/mk/T1.txt` for each session and `pcl align OUT s0.ply s1_m.ply ... --keep 1` for
     sheet.png, judged as usual. On an egg the 18 markers on the part gave the library's
     own marker pose to 0.0001 mm, fit 81 %. Markers only on anchors that stayed while the
     part was turned give the anchors' pose, not the part's: on a cylinder and a power
     supply the anchors' group fit 29.5 % and 33 %, and sheet.png showed two copies of the
     part; so a group under 50 % is not taken. Two sides of a part that overlap little fall
     under 50 % too (the right pose of the power supply: 37 %). Exit 2 refuses a session (no
     group, the best under 50 %, or two that fit alike): open its `OUT/mk/markers_s<i>.png`
     and the reference's (every marker numbered; grey the table's, green the group taken,
     orange other groups, red the rest). Orange markers on the part are a group found but
     not taken: name three of them, or any three stickers on the part seen in both, with
     `--pick i:a,b,c=x,y,z` (session i's ids = the reference's). With stickers only on
     anchors or the table, markers cannot register the part: stay with the clouds. Run
     markers.py on the exported files (the `_markers.txt` sit next to them); a pass with an
     anchor cut off keeps its frame, so the same `T{i}.txt` applies to it.
   - It registers every pass to `--ref` (default the first), then refines each pass
     against the UNION of all others for `--rounds` rounds, so the error is spread
     instead of piled on the pair that overlaps least.
   - Writes `T{i}.txt` (4×4, row-major, pass → ref frame), `aligned{i}.ply` (0.25 mm,
     tag = pass), `merged.ply` (the raw points without the covered edge bands (below),
     voxel-averaged at `--merge`, default 0.1 mm, tag = pass), `sheet.png` (one row per
     pass, alone in the ref frame, and a last row with the merge coloured by pass, from
     four views), `report.txt`.
   - **The merge leaves out each pass's edge band where another pass covers it.** A pass's
     last ~0.5 mm along its open edge sits off the surface: on Creality Scan sessions the
     p90 distance to the other pass peaks 0.1–0.3 mm from the edge at 4–6× its level
     inside and is down to 1.3–2× by 0.5–0.6 mm; averaged in, it leaves a step along the
     seam. A point within 0.5 mm of its pass's edge is dropped where another pass, at
     least as dense there, lies within 0.2 mm of it, facing the same way, farther from its
     own edge; the log counts the drops per pass.
   - Open `sheet.png` and look at it yourself before trusting the merge. `report.txt`
     cannot see a scan placed end for end on a symmetric part: on a cylinder the wrong
     pose scored p50 0.09 mm and more overlap than the right one. A rigid feature of the
     part must sit at the same place in every row; what was moved between passes — a
     marker anchor set on another face, a cable lying loose — sits differently by
     design and says nothing about the registration.
3. **Datum frame from planes.** `pcl planes merged.ply --json planes.json --out labels.ply`
   lists every plane patch: normal, offset, rms, centroid, in-plane extent.
   `pcv.plane_families` groups them; three families near 90° = a box-like part.
   `pcv.frame_from_axes(x, z, origin)` gives a right-handed world→part 4×4 (it
   refuses a mirror); write it with `np.savetxt("frame.txt", M)`. Origin on fitted
   faces — the mid-plane between two opposite outer faces, a datum face — never on the
   bounding box. `pcl down merged.ply part.ply --voxel 0 --sor 0 --T frame.txt`
   applies it.
   - **Crop the part.** Whatever stands on the part or hangs off it and is not the
     part — a marker anchor, a loose cable — is still in `part.ply`, and its faces end
     up among the planes and stretch every picture's colour range. In the part frame
     keep the box of the outer faces plus a margin (a numpy mask on `part.ply`), and add
     back by hand a named feature that sticks out of it (a cable gland). An anchor moved
     between passes shows up twice, on two faces: that is the anchor, not the
     registration. Re-run `planes` on the cropped cloud: normals read as ±X/±Y/±Z and
     offsets are the dimensions of walls square to the frame.
   - **A wall with draft is two planes.** A moulded case's side wall comes out as two
     patches tilted a few degrees either way (±2.7–3.2° on one case) that meet at the
     parting line; `plane_families` (8° tolerance) merges them, and
     the mid-offset of such a family is no real dimension (one case: 74.23 mm from the
     family, 75.00 at the parting line, 73.55 at the faces). Read such a dimension off
     sections at named heights and give the height with it.
4. **Prove the registration before using it.** Read `report.txt`: pairwise
   point-to-plane distance on the overlap, p50/p90. Then cut sections coloured by
   pass (`pcv.section_png(..., tag=T)`) across thin walls and corners, in the part
   frame: in the reference pass's frame an axis-aligned section crosses the part
   obliquely. One line per surface = good; two parallel lines of different colours = a
   pass is off, and its offset is readable straight off the grid. Do this at 2–3
   places, not one.
5. **Measure.** Pictures to find, numbers from fits:
   - `pcv.render(..., values=P[:,2])` — depth-coloured orthographic views
     (`view=(270, 90)` from +Z, `(270, -90)` from −Z, `(270, 0)` from −Y, `(0, 0)` from +X).
   - `pcv.section_png(path, P, axis, value, width, tag=T, box=..., pix=0.02)` —
     a slab of the cloud on a mm grid. The cloud has no "inside": a section shows
     only surfaces the scanner saw, which is exactly the honesty you want.
   - `res = pcv.face_map("face.png", P, N, axis=2, side=-1)` — one face as a height map
     (here seen from −Z, and drawn as seen from there); `view=(origin, normal, u)` looks
     against any normal instead, and `res["frame"]` takes its (u, v, h) back to the part.
     The gap between levels comes from the scan: `res["cell_noise"]`, from neighbouring
     cells, and `res["level_step"]`, three times it but at least 0.02 mm (`tol=` sets it;
     0.005 and 0.02 on a box scanned at `pix=0.1`). The noise needs neighbouring cells: on
     points sparser than `pix` it reads the slopes instead (a card's `scan.stl` has 0.29
     mm between vertices on its flat faces and gave 0.082 at `pix=0.1`, 0.0034 at 0.3).
     Cells steeper than `steep_deg` (10°), fillets, ramps and walls, are hatched grey and
     take part in no level and no region; a step leaves the cells on both sides of it
     flat. The other cells fall into levels where their heights thin out, so a tilted or
     domed face is one level and two faces a step apart are two; a region ends where its
     face gets steeper than 10° (a domed button 0.8 mm high on a box came out 8.3 mm
     across, its foot hatched). A gentle warp of the largest level, a quadric no steeper
     than 5° that bends by a level step or more, is taken off before the levels are found
     (`res["form"]`; `form=None` leaves it on). The levels are cut, and their band, range
     and sigma read, on the map without the warp; a level's height, its plane and its
     regions are its cells' own heights, so a level away from the largest one keeps its
     height (a panel on a domed box lid reads 20.46 with the dome's warp taken off). Per
     level: height, band, range, sigma, share of the map and the plane through its cells'
     own heights (tilt and the way it rises, rms, a point and the normal; the largest
     level's plane is a datum face for `frame_from_axes`); per level
     the regions with bbox, size, bbox centre, area, height, slope and corner radius; the
     empty places (a hole or a shadow) with bbox centre, fill (area / bbox area: 0.79 for
     a round hole, low for a ring; with the size it tells a slot or a ring from a round
     hole) and equivalent diameter; one text line each in `res["text"]`, and a picture
     with their ids (`out=None`: no picture). A bbox and the corner radius read off its
     diagonal (in steps of 3.4·`pix`) are no outline: `contours=True` gives each region and
     empty place its `shape`, the `pcsec.contour` of its cells (below, after the sections),
     after its own text line the contour's, each headed `<id> shape:` (one for the mask and
     the loops read and dropped, then one per loop), and the shapes drawn over the picture
     (grey, with no R and no corners, where a shape misses its trace by more than tol: a
     ragged edge, such as where a face turns steep).
     It costs time on ragged and rounded regions of a few hundred cells' sides: on a laptop
     the box's −Z face took 0.7 s without it and 8.6 s with it (+Z: 0.7 and 6.7 s).
     Heights and bands in `res` are in h = side·P[:, axis]; the text gives the axis
     coordinate. Points the scanner saw through a hole (the table, parts behind
     the face) fill it: cut them off by height first (without the cut, one of four holes
     of a camera module was lost). A face steeper than `steep_deg` is in no level: give it
     `bands=[(lo, hi)]` in h, your own thresholds over all the cells, steep ones too (no
     form is taken off then).
   - Numbers come from fits (`import pcfit`, beside `pcv`). Pick the points, then fit:

         idx = pcfit.select(P, N, box=(x0, x1, y0, y1, z0, z1),        # any of these
                            normal=(0, 0, 1), within_deg=60,            # N within 60° of +Z
                            axis=((x, y, 0), (0, 0, 1)), r=(r0, r1),    # a ring around an axis
                            radial="out")                               # N away from it ("in": at it)
         res = pcfit.plane(P, idx, N=N)       # a face: centre, normal, extent
         res = pcfit.circle(P[idx][:, :2])    # a wall seen along Z; n×3 points: in their own plane
         res = pcfit.sphere(P, idx)           # a lens, a dome: centre, r, cap_deg, cap_top
         res = pcfit.cylinder(P, N, idx)      # a bore, a boss: axis, centre, r, along, arc_deg
         res = pcfit.cone(P, N, idx)          # a chamfer, a countersink: half_angle_deg, r_at, at, apex
         res = pcfit.rings(P, idx=idx, axis=((x, y, 0), (0, 0, 1)), at=[4, 5, 6], band=0.1,
                           out="rings.png")    # circles in slices: axis, tilt, taper
         print("\n".join(res["text"]))
         pcfit.picture("fit.png", P, res, idx)  # the residuals; look at it

     A fit takes exactly the points it is given: one surface per call, chosen with `select`
     (intersect index arrays with `np.intersect1d` for a condition it lacks, such as
     `abs(N[:, 2]) < 0.6`). It drops points beyond k·σ and fits again (k=3; k=0 keeps
     them all), and the answer says how many it used of how many and why the rest went
     (`n_in`, `n_used`, `dropped`); above 200 000 points it takes every n-th. Read
     `sigma` (rms residual: the scan's noise on a clean face), `form` (the residuals' peak
     to valley: the shape's deviation from the fitted element) and how much of the element
     the points cover: `arc_deg` around a circle or an axis, `cap_deg` (the half-angle of a
     sphere's cap seen), `along` (the extent along the axis, as P·axis). The standard
     errors of the fitted numbers, σ²(JᵀJ)⁻¹, are `r_sd`, `centre_sd` and a cone's
     `half_angle_sd_deg`: a narrow band off a sphere's equator fits a radius well off at a
     σ as low as the noise, and only `r_sd` shows it (a 1° band of a sphere R 8: `r_sd`
     0.023, against 0.001 for the cap above it). They are first-order estimates: a large
     one says the number is poorly determined, but on such a selection the real error can
     be many times larger (a 0.1 mm layer at z 6 of that sphere: R 8.619 at `r_sd`
     0.046). Under 60° of arc or 30° of cap the radius is poorly determined, and a
     warning says so; there give the diameter you know, `d=` (circle, sphere,
     cylinder): the free fit comes first, is
     refused when it is more than max(1 mm, 0.1·d) off (another element, or a typo), and
     then only the centre or the axis is fitted; `unfixed` and `shift` show what that
     changed. A sphere, cylinder or cone that a plane fits about as well is refused ("no
     curvature"; `allow_flat=True` gives it anyway), as is a cylinder or cone whose
     normals spread under 5°. When the selection reaches a neighbouring surface,
     `start="lmeds"` starts from the best of 500 minimal samples; the k·σ rejection after
     it still runs over all the points given. Without N, give
     `axis=` (a direction) to a cylinder or cone, or the normals are estimated from
     neighbouring points. Every error is a `pcfit.FitError` saying what to do instead.
     On a camera's front glass (`n_z > 0.5`, within 4.6 of the lens axis, z > 20; 10 603
     points) `sphere` gave R 8.013 with σ 0.007 and `r_sd` 0.0012, its centre at z 14.025.
   - `rings` reads a turned feature along its axis: a circle in each slice (at the
     heights `at` along the guessed axis, or at `levels` steps over the points'
     extent), the line through their centres the new axis, sliced again across it. A
     slice that stands out from the others (it grazes a fillet at the base, or a
     neighbouring surface) is dropped and named, so it does not pull the axis: its radius
     4 of its standard errors or more off the median, its σ 1.5 times the median σ or
     more, or its covered arc 5° or more short of the median slice's; a clean cylinder
     loses no slice. Per slice: centre, r, `r_sd`, σ, arc, and the points it had and its
     circle used (`n_in`, `n_used`, `dropped`); then the axis, its tilt from the guess,
     the radius trend (`taper` in mm per mm, `half_angle_deg`), the radii's rms from it,
     and where the points went (`n_used` of `n_in`; `dropped`: between the slices, in
     dropped slices, left out by a kept slice's circle). A knurled lens tube (outward
     points 6.0–7.6 from the axis, `at` 4…12, `band=0.1`): all 9 slices kept, r 6.973
     at z 4 to 6.895 at z 12, −0.0091 mm/mm, axis 0.14° off Z.
   - A mesh (`ref/scan/scan.stl`): `V, F, VN = pcv.read_mesh(path)`, and V, VN go to the
     fits as P, N.
   - Sections as numbers (`import pcsec`, beside `pcv`): `section_png` shows a slab,
     `pcsec` reads it.

         res = pcsec.slice_cloud(P, N, axis=2, value=8.0, box=(u0, u1, v0, v1))  # or plane=(o, n), u=
         res = pcsec.slice_mesh(V, F, axis=1, value=0.0, box=(39, 44, -1.2, 0.3))
         ch = max(res["chains"], key=lambda c: c["length"])
         pr = pcsec.primitives(ch["uv"], closed=ch["closed"])  # lines and arcs of one chain
         st = pcsec.slices(V=V, F=F, axis=2, offsets=np.arange(-10, -1.5, 1.0), primitives=True)
         pcsec.picture("cut.png", res, P)                   # or st: contours and trends

     (u, v) are the plane's two other axes in order (axis 1: x and z), `box` is in them
     and `res["plane"]` takes them back to the part. `slice_cloud` thins the slab
     (`width` 0.15) to a line, each point moved onto the line through its neighbours
     within 3 spacings (at least the width), and orders it into chains along its minimum
     spanning tree; a gap over `link` (4 spacings) ends a chain. `slice_mesh` cuts the
     triangles: a closed surface gives loops, a hole in the scan ends a chain. Both drop
     and count (`dropped`) the points off `box` and the chains under 1 mm or 10 points,
     and list the closed chains first, each kind longest first: a whole part's section
     has many, so give `box` and take the one you read. Per chain: `uv` (`xyz=True` adds
     the points in 3D), `closed`, length, bbox, `chain_noise`; a closed one its area,
     centroid and `wall` ("boss": N faces out of it, "hole": into it). A cut takes
     0.1–0.2 s on a 1.5 M-point cloud. `primitives` gives the fewest lines and arcs,
     each within `tol` of its points (5 chain noises, at least 0.02; `tol=` sets it) and
     with no run of residual signs too long for chance, which is how a piece over half a
     fillet or a step is told. Where a line also fits, an arc has to turn 15° or bow 5
     tol (`detail=` 0…1 scales both; at 1 it only has to fit significantly better than a
     line), so a wall that bows 0.05 over 40 mm stays one line; where no line fits, a
     gentle arc is an arc. Per piece: ends, length or R, centre, the arc's middle (the
     side it bows to), rms, max and the chain's indices; then the corners between lines
     (none where two turn back the way they came, under 3° from parallel; two that run on
     the same way keep their corner however small the kink), the fillets (an arc tangent
     to the lines either side, with the corner it rounds; no corner between lines under 3°
     apart, or crossing farther from the arc's centre than the chain is across), where a
     line meets an arc (`tangent` when the line is within `tol` of touching the circle, and
     then both end where it touches; otherwise the kink) and the chain's largest
     deviation from its pieces. On the y = 0 cut of a
     panel's glass edge (the calls above: a mesh, 0.12 mm between section points) the
     glass is a line to x 41.33, then, from where the line touches it, arcs R 1.86, 1.04
     (the lip, concave) and 1.28 down the bevel, all within 0.009. `slices` cuts at up
     to 100 offsets, sums up each contour (centre, size, area, the circle when it is
     round: rms within 1.5 chain noises or 0.0075 r, max within 4 rms) and joins the
     contours of neighbouring levels into features; a feature over 3 levels or more gets
     straight trends over the offset: its centre (the axis's tilt to the plane's
     normal), each side of its bbox (deg > 0: it opens as the offset grows; by one line
     through the lines facing that way, a side broken by a lug whole, when every level
     has one, so give `primitives=True`; otherwise by the extreme point, which catches a
     bowed wall's belly), the radius over its round levels (half-angle) and the area. A
     level that stands out from a trend is dropped and named with the trend, and so is a
     level that is not round from the radius. A knurled lens tube's cloud at z 4…12: one
     feature, a circle on each level, r 6.973 to 6.894, −0.0091 mm/mm, axis 0.15° off Z.
     A `scan.stl` made by `pcl mesh` keeps each session's shell, so its sections carry a
     contour per session a few hundredths apart, each its own feature, besides the rest
     of the part: the `slices` call above gives 206 features on a panel, and with
     `box=(41, 46, -30, 30)` round its +X wall 24, two of them over 5 levels or more,
     one per shell: −1.96° and −2.10° by lines. Read those side by side.
   - Outlines as numbers (`pcsec`): the edge of a face map's region or empty place, or of
     what a view sees, as one circle or as lines and arcs with the corners they round.

         res = pcv.face_map(None, P, N, axis=2, side=-1, contours=True)  # each region's "shape"
         mask, grid = pcsec.view_mask(P, N, axis=2, side=-1, band=(1.3, 1.9))  # or view=, box=
         res = pcsec.contour(mask, grid)                    # tol=, loops=4, min_area=2

     `view_mask` marks the `pix` cells (0.1) one point or more falls in, in face_map's view
     (`axis`/`side` or `view`): with N it drops the points facing away from the viewer and
     keeps the steep walls facing it, `band=(lo, hi)` keeps lo ≤ h < hi, `box` crops; `grid`
     holds u0, v0, pix and the points dropped by reason. In the band of a face the opening
     of a hole or a recess is where its walls are. `contour` follows the borders between
     occupied and empty cells, a vertex at the middle of each side they share; occupied
     cells join across sides, empty ones across corners too, so two regions that touch at a
     corner are two loops, and each loop is an outer border or a hole in one (`hole`,
     `parent`), one level deep: an outer border inside a hole has no parent. Loops holding
     under `min_area` mm² of cells are dropped (their `area`, the polygon's through the
     sides' middles, is half a cell less), of the rest the `loops` largest read, and both
     are counted. A loop is a circle when pcfit's circle keeps its vertices within `tol`
     and their rms within tol/2, so a polygon whose corners stay that close to a circle is
     one: at pix 0.1 (tol 0.3) a square 2 × 2 is a circle d 2.295, a hexagon 5 across flats
     one d 5.268 and a square 2.2 turned 10° 2 arcs, at 0.05 all three are lines with sharp
     corners; read such a window at a finer pix where the points are dense enough.
     Otherwise it is `primitives` at that tol, 3 cells (at least 0.1) unless given: a
     scan's mask is ragged by a cell or two, and at 2 cells the 4 mm holes of the box's +Z
     face read as arcs. The splitter reads a loop of up to 300 vertices whole and a longer
     one as the means of runs of k = ⌈n/300⌉ vertices, at most 8 (runs k or k + 1 long):
     150 to 300 means up to 2400 vertices, n/8 past that; `read` and `run` give the points
     and k (n and 1 when whole), and the loop's text line says when it was thinned. Its
     time grows with the square of the points on a ragged or rounded loop.
     `corners` are where the lines meet (none where two turn back the way they came, as the
     long sides of a narrow strip do), each with its fillet (r, centre, the points it
     touches the lines at) or none; an arc between lines under 3° apart, or crossing farther
     from its centre than the loop is across, rounds no corner (a slot's end) and shows its
     middle; `max_dev` is the largest distance of the trace's own vertices from the shape,
     and the text says when it is over tol. Within tol fewer pieces win, and an arc carried
     along a short side strays from it by less than tol: to tell a slot's sides from its
     ends the cell and tol must be well under its width. A slot 2.31 × 3.42 drawn into
     cells reads as arcs alone at 0.1 (sides of 11 cells) in 11 of 14 turns, and as 2 lines
     and 2 half circles at `pix=0.03` with `tol=0.05` (at the default 0.1 in 11 of 14 turns).
     A cell finer than the points' spacing leaves the mask in specks: the camera board's
     cloud has its points 0.055 apart, and its four slots of that size give no loop at 0.03,
     a dozen pieces or none at 0.05, and 2 arcs or a circle at 0.1, their plated walls
     scattered by about ±0.2 (max_dev 0.15–0.29), whether the band is a face's or the
     walls'. So a slot under ~5 mm reads as a slot only where the points are dense — a
     mesh sampled densely, as the lid below — at pix 0.03, tol 0.05 and a `box`; in a
     scanner's cloud fit each end's circle to its wall points (`pcfit.select` with a `box`,
     `pcfit.circle`). To sample a mesh, put points on each triangle in proportion to its
     area, about one per 0.0025 mm², each with its triangle's normal. A rounded rectangle
     46.3 × 27.1 with fillets R 3.3, turned to the grid by 0…45° in steps of 3°, keeps its
     sides within 0.04 of their place and its sizes across within 0.06; its fillets read
     within 0.23 of R at every turn but 39°, where one reads R 4.22, and at 21…36° two of
     its arcs are free arcs, with no corner. The two oval recesses of a panel's lid seen
     from −Z (its mesh sampled a point per 0.0025 mm², band h 11.0…12.6) are 2 lines and 2
     half circles at 0.1, 7.12 × 13.20 and 6.91 × 12.98. On the box's −Z face the window
     floor (`r4`) is 4 lines and 4 fillets R 2.78–3.08; the region ends where the floor's
     own fillet into the walls gets steep, so it is smaller than the window; the 4 mm holes
     h1 and h3 of +Z are circles d 4.10 and 4.05.
   - Planes of the whole part: `planes_f.json` offsets, with rms as the face's noise.
6. **Hand the hub a mesh.** `pcl mesh scan.stl s0.ply:T0.txt s1.ply:T1.txt --T frame.txt --voxel 0.3`
   takes the sessions as exported (STL or PLY meshes; a PLY needs its face list),
   transforms them into the part frame and decimates by vertex clustering — the
   `ref/scan.stl` that `checklib.deviation` needs.
   Keep it under ~50 MB (`--voxel 0.4–0.5`, or only the cleanest passes).
   Offline, `pcl dist cloud.ply model_points.ply --out dev.ply` gives signed
   point-to-plane deviation per point (tag = µm) without any mesh.

Then model per `references/scan.md`: class and tolerance, inventory, the
one question, the deviation loop.

## What goes wrong with scans of real parts

- **Two specimens of one part are two parts.** Register them for comparison only
  through faces that cannot move (the outer shell), never through a loose piece, and
  build each frame from its own planes. Try both orientations of a near-symmetric
  part and decide on a chiral feature, not on ICP fitness alone.
- **A matte spray (primer, chalk spray) is worth it**: plane rms fell from
  0.03–0.07 mm on black glossy PS to 0.009–0.024 mm primed. A light coat adds
  ~0.01–0.03 mm per face; note it, it is under the tolerance of a moulding.

- **Thin walls pull scans together.** The nearest point to an outer-wall point is
  often the inner face 0.8 mm away. ICP here only pairs points whose normals agree
  (dot ≥ 0.7); plain nearest-neighbour ICP collapses walls. Same rule for any
  deviation you compute yourself; `checklib.deviation` applies it with
  `normal_limit_deg=80` and a `search_mm`.
- **Inner faces of thin walls and deep pockets are mostly missing.** A wall
  thickness off a scan is usually one face fitted + the other guessed. Say so and
  ask for a caliper reading (below).
- **Marker stickers** leave round holes 3–6 mm across, or discs proud by the sticker
  thickness, on flat faces. They are not features. Fill them as the surrounding
  face. Ask if unsure whether a round spot is a marker or a dimple.
- **Dark and glossy plastic** scans noisy (plane rms 0.07 mm vs 0.025 on matte);
  the pass that saw a face most squarely is the clean one — `aligned{i}.ply` shows
  which. Average, do not pick, unless one pass is visibly worse there.
- **A fused mesh may round edges and drop sub-mm detail**: check one sharp edge
  against the raw cloud before trusting it (Creality's per-session Fused.ply passed
  that check, see above). Do not smooth the cloud before measuring; noise
  averages out in a fit, an edge smoothed away does not come back.
- **The scanner's own mesh export may be skin + cap** — see `references/scan.md`.

## Asking the owner: photos and measurements

They hold the part; you hold a cloud with holes in it. Ask instead of guessing,
whenever a number matters and the scan cannot settle it to the tolerance:
a wall's thickness, the inside of a pocket, the far side of a boss, whether a
round spot is a hole, a dimple or a marker, through or blind.

**First try to settle it yourself.** Cluster the cloud's points by position along the
wall normal in thin windows at several heights and positions (`P[:, axis]` sorted, split
on gaps > 0.25 mm, each cluster's mean normal tells which side it faces). Two clusters
with opposite normals ARE the wall: thickness read, no question needed. Ask only for
what has one face or none on the scan.

**A distance request is a measure sheet, never a bare arrow on an overview.** On an
overview "the wall" can be the wall, its outer rib, or wall + flange — the owner has to
guess which two faces you mean (it happened: "B1/B2 — непонятно, какие точки").

```python
pcv.measure_sheet(out, P, N, axis=0, value=x, box=(y0, y1, z0, z1), tag=T,
                  items=[("B", (x, ya, z), (x, yb, z)), ("?", (x, y, z), None)],
                  title="what and why, in the owner's words")
```

draws the section with the two points of each item, and the whole part from two angles
with the section plane and the same items, so the place is found on the real part.
Under it, one line per label: from which face to which, with what tool, how many times.
Check the jaws can reach: a wall under an overhanging lip cannot be calipered.

**A photo request is a photo sheet**: `pcv.photo_sheet(out, P, N, view=(azim, elev),
region=(x0, x1, y0, y1, z0, z1), label="F", title=...)` renders the part from the
camera direction you want and frames what to photograph.

**A reading that disagrees with the scan is first an address problem.** Before
doubting the scan's scale, sweep the same dimension over every place the owner could
have measured it (heights, sides, flanges) and find where the scan gives their
number. (Length: 88.9 between the main end faces, 89.65 by caliper, 89.63–89.77 on the
scan at the height the jaws actually sat — the scale was fine, the address was not.)
A real scale error shows the same ratio on two independent dimensions.

Photos: name the view and what it is for ("чтобы понять, сквозное ли отверстие"). Do
not tell the owner the scan's number before they measure — it biases the reading;
compare afterwards and quote both.

Show the picture in the chat (`hqc_attach` in hqc sessions, or whatever your client uses to show an image) — a path alone is not enough.
Readings go into `ref/measurements.md` as `caliper` lines, beside the scan's value
for the same place; where they disagree by more than the tolerance, the caliper
wins and the line says why.

## Files a job leaves

```
work/align/T*.txt, report.txt   registration, per pass
work/align/merged.ply           all passes, 0.1 mm, tag = pass
work/align/sheet.png            each pass and the merge, four views: look before trusting it
work/T_frame.txt                world -> part frame (det +1), from planes listed in measurements.md
work/part.ply                   merged cloud in the part frame
work/planes_f.json              planes in the part frame: the dimension list
```

## Setting up a machine

Do every step yourself and check it; ask the person only for what is theirs to know
(which scanner and app, where their scans are).

**`pcl`** comes built from the sources in `<skill>/pcl/`, for any CPU of its platform:

| Machine | `pcl` |
|---|---|
| macOS on Apple silicon | `<skill>/bin/aarch64-apple-darwin/pcl` |
| Linux x86_64, glibc 2.28 or newer | `<skill>/bin/x86_64-unknown-linux-gnu/pcl` |
| Windows x86_64 | `<skill>\bin\x86_64-pc-windows-gnu\pcl.exe` |

The skill's installer writes every file without the executable bit, and `hammerola skill
update` writes them again, so on macOS and Linux run this before the first `pcl` of a
session:

```sh
chmod +x <skill>/bin/aarch64-apple-darwin/pcl       # macOS; on Linux x86_64-unknown-linux-gnu
<skill>/bin/aarch64-apple-darwin/pcl                # no arguments: prints the command list
```

`pcl` in this file is that binary. Any other machine builds it from the sources — Rust ≥
1.85 (edition 2024; install it with rustup, rustup.rs, if `cargo` is missing). Run this
before the first `pcl` of a session: with nothing changed cargo is done in a second, after
`hammerola skill update` (which rewrites every file) it rebuilds in about a minute, so the
binary always matches the sources beside it:

```sh
RUSTFLAGS="-C target-cpu=native" cargo build --release \
  --manifest-path <skill>/pcl/Cargo.toml --target-dir <skill>/pcl/.target
<skill>/pcl/.target/release/pcl      # no arguments: prints the command list
```

On Windows PowerShell sets the flag with `$env:RUSTFLAGS="-C target-cpu=native"`. The
target directory starts with a dot so `hammerola skill` does not read the build as a
changed skill. `target-cpu=native` is fast, but the binary only runs on CPUs like the
build machine's: for a binary to copy to other machines, build without it. On macOS the
linker needs the Xcode command-line tools (`xcode-select --install`). No GPU, no system
libraries; all crates are pure Rust.

**Python** 3.10+ with `numpy`, `scipy` and `Pillow` (`pip install numpy scipy pillow`):
that is all `pcv.py`, `pcfit.py`, `pcsec.py`, `pcqa.py`, `crealityscan.py` and `clean.py` import. Check:

```sh
python -c "import sys; sys.path.insert(0, '<skill>/scripts'); import pcv, pcfit, pcsec, pcqa, clean, crealityscan; print('ok')"
```

Labels on pictures need a TrueType font with Cyrillic; `pcv._font` tries Arial / Segoe
(Windows), DejaVu (Linux), `/System/Library/Fonts/Supplemental/Arial.ttf` (macOS). If
labels come out as boxes, add a font path there.

**Where the scans are.** Ask which scanner and app the person uses, then look; do not
ask them to export unless the raw data cannot be found.

- Creality Scan (Raptor, Otter, Pika, Ferret): `python <skill>/scripts/crealityscan.py list`.
  Away from the usual roots (the Creality Scan section) the script searches `~/Library`
  and `~` for a folder holding `project.obp`; if it finds none, search yourself
  (`find ~ -name project.obp 2>/dev/null`) and pass the folder as
  `CREALITYSCAN_PROJECTS=/path/to/Projects`. Fusion in `export` needs Creality Scan
  installed — in `/Applications` on macOS, in `C:\Program Files\CrealityScan` on Windows
  (64-bit Python with numpy and scipy). With another library version in the app and no
  cache, export takes model.ply and prints a request to press Fusion in the app, as on
  Linux. The library looks for scanners on USB and the network while it works; fusion
  itself needs neither. Tested on Windows with Creality Scan 4.x (Pika; fusion through
  the app's library 3.5.7) and on macOS with Creality Scan 4.3.5 (Raptor).
- Other scanners (Revopoint Revo Scan, Shining3D EXStar/EXScan, Artec Studio): find
  their project folder the same way (the newest large `.ply`/`.asc`/`.xyz` files under
  the app's data folder or `~/Documents`) and check `pcl info` on each. Prefer per-pass
  point clouds over the app's fused mesh. If only an export exists, ask for "point
  cloud, ASC or PLY, with normals, per pass, not fused".
- Exports the person hands over: `.asc` / `.xyz` (x y z [nx ny nz]), `.ply` (binary or
  ASCII), `.stl` per pass all load in `pcl` and `pcv`.

Write down what you found (scanner, app, project folder) in your memory or notes so the
next session does not search again.

**Smoke test**: `pcl info <a scan>` (count, normals, bbox, spacing) and
`pcl planes <a scan> --json planes.json` (planes with rms ~0.01–0.1 mm), then
`pcv.render("look.png", P, N)` on it and look at the picture.

The speed figures above are from a 32-thread desktop; expect 2–4× slower on a laptop.
While the person is still scanning, cap threads (`RAYON_NUM_THREADS=4`) so the scanner
app keeps its real-time tracking.
