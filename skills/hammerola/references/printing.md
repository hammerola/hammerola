# What the printer does to your numbers

Read when putting dimensions on the part: what the process takes off a
dimension, which minimums anything checks, knife edges, thin skins, pins and
embossing, the orientation the part is printed in, horizontal holes, and
fasteners, countersinks and threads.

This was measured on ONE machine (calipers on PETG, 0.4 nozzle), not on your
part, so a constant carrying one of these corrections is
`checklib.derived(value, note)` naming it, never `measured`.

| Feature | Comes out | Measured on |
|---|---|---|
| Hole | **0.22 mm under** nominal | Ø5.00 bore printed 4.78 |
| Straight wall | **0.18 mm under** nominal | a 4.60 D-flat printed 4.42 |
| Outside diameter | **0.20 mm under** nominal | Ø8.00 journal printed 7.80 |

Holes and shafts alike come out smaller. A **hole** gains interference for free:
a Ø22 seat at zero nominal clearance pressed onto a 608 bearing exactly right —
the shrinkage IS the press fit, so it is not corrected. A **shaft** loses it:
the Ø8 journal printed 7.80 against an 8.05 bore and needed Ø8.35 nominal to
land at 8.15. So `nominal = what you want measured + the loss above`, and **do
not carry over "holes shrink, shafts grow"**: here it gets the shaft backwards.

Bias each correction toward the error cheaper to rescue: a fat shaft is
sandpaper, a binding round hole takes a drill, but **a flat wall cannot be
rescued** — leave it the loosest. That is rescuing a bad print, not designing
for one: an unnamed operation still does not exist.

**A thin wall or an overhang is checked only by the part's own `checks()`.**
The hub refuses no part for being thin, however small; the overhang area it
logs (surface off the bed facing more than 45° below horizontal) is a number to
compare between revisions, not a gate. A minimum that matters on THIS part is
an `assert` in `checks()`: `checklib.minimum_feature()` is 0.8 mm, two lines of
the 0.4 nozzle, `checklib.thin_walls` measures the walls on sections you name,
`checklib.unsupported_area` counts overhang past 45° by default. A fit takes its
numbers from the measured offsets above.

**Four more minimums come from the text-to-cad FDM rules**
(`packages/cad/src/cad/_internal/dfm/printing.py` in
github.com/earthtojake/text-to-cad: Xometry's guide or that package's own
figure), not from this machine:

- **A knife edge** — a convex edge whose faces meet under 45° — thins to
  nothing and prints rounded. Blunt it to a flat or a round at least 0.8 mm
  across (two lines of the 0.4 nozzle), or open the angle to 45° or more.
- **A skin lying in the layer plane** (a tray's floor, a living hinge) is laid
  layer on layer, not line beside line: at least two layers, 0.4 mm at a
  0.2 mm layer. A single layer has no second one to tie its lines; under one
  layer it is not laid at all.
- **A pin** at least Ø1 mm, and as short as it can be.
- **Embossed text or a raised detail** at least 1 mm high.

**The orientation you model is the one it prints in**, Z up, as `checklib`
assumes: `print` may only move a part and turn it about Z. A part modelled
upside down publishes green, and only the render shows it. Design around
overhangs rather than supports, and chamfer the bottom edges rather than
filleting them: the lower half of a bed-edge fillet faces down steeper than
45°, which `unsupported_area` counts as overhang, and a 45° chamfer does not.

**A horizontal hole from Ø5 up is a teardrop**: its top becomes a point whose
two sides run at 45°, tangent to the circle and meeting r·√2 above the centre,
so the crown is no longer a flat arch laid on air. Below Ø5 the printer bridges
the crown well enough. The Ø5 threshold comes from the AgentsCAD rule set
(arXiv:2607.02448), not from this machine. `unsupported_area` never sees
this crown: the bottom of the hole lies under it, so the ray it drops lands.
The teardrop takes the top off the circle, so a hole that locates a shaft or a
pin on its whole circle stays round, and the operation that clears its crown
after printing (a drill, a reamer) is named next to it.

**Fasteners: M3, unless the part is tiny or bought hardware dictates
otherwise.** M2 threads in printed PETG strip almost at once.

| | |
|---|---|
| Clearance hole | 3.4 |
| Self-tapping pilot, PETG/PLA | 2.5 |
| Socket cap head, DIN 912 | Ø5.5 × 3.0 |
| Countersunk, cross-recessed, DIN 965 | head Ø**5.6** max, cone depth **1.65** |
| Countersunk, hex socket, ISO 10642 / DIN 7991 | head Ø**6.0** nominal (5.81 max), cone depth **1.70** |

**Never type a countersink depth — derive it.** The cone is 90°, so
`depth = (head diameter − clearance diameter) / 2`, a `checklib.derived(...)`
of the two constants. Cut deeper and the head lands on the mouth's sharp lip
and wedges the plate apart.

**Name the standard, and WHICH diameter.** DIN 965 M3 is Ø5.6 and ISO 10642 is
Ø6.0, so a socket head in a DIN 965 pocket stands ~0.2 mm proud — not cosmetic
on a face that must seat flat. DIN and its ISO "equivalent" differ (at M4, Ø7.5
against Ø8.4), and one screw has three published head diameters — ISO 10642 M3:
6.72 theoretical, 6.0 nominal, 5.81 dk max — of which only the last two are
metal. `ref/hardware/` names the standard AND which one a number is.
fasteners.eu serves the DIN 7991 table under an address saying ISO 10642.
