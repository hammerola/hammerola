---
name: hammerola-scan
description: Rebuild an existing part from what a scanner or an old export gives — several scans or Creality Scan sessions registered into one cleaned point cloud in the part's frame, measured (planes, sections, face maps), the caliper readings to ask for, then the model built and validated against the scan; also an STL whose CAD source is lost. The model itself is written and published under the skill hammerola. Triggers include "сшей сканы", "облако точек", "point cloud", "склей проходы сканера", "выровнять сканы", "скан с нескольких сторон", "реверс по сканам", "смоделировать по облаку точек", "Creality Scan", "STL без исходника".
---

# Scans and point clouds to a model

This skill gives the numbers a rebuilt part is drawn from and the way to check the
model against the scan. The model is written, checked and published under the skill
`hammerola` (`model.py`, `checks()`, the push): load it too. `<skill>` in the files
below is this skill's directory, `~/.claude/skills/hammerola-scan/`; the tools are
`pcl` (built in `<skill>/bin/`, its sources in `<skill>/pcl/`) and `<skill>/scripts/`,
listed in `references/pointcloud.md`.

| Moment | File |
|---|---|
| Several scans of a part to stitch, a point cloud, Creality Scan sessions: one registered, cleaned cloud in the part's frame, its planes, sections and face maps, and the caliper readings to ask for — before `references/scan.md` | `references/pointcloud.md` |
| Rebuilding a part from a 3D scan or a point cloud of it, or from an STL whose CAD source is lost | `references/scan.md` |

**Pictures: small first.** A picture costs tokens by its pixels: a phone
photo read whole (4032×3024) costs about 4 700, the same photo at 800 px on
its long side about 640, whatever you look for in it. Read a photo, a sheet
or a render larger than 800 px first as a copy cut down to 800 px, to see what
is in it and where. When a detail is not clear there, crop that region out of
the original at full size and read the crop; do not read the whole original.

```python
from PIL import Image, ImageOps
im = ImageOps.exif_transpose(Image.open("ref/photos/front.jpg"))  # phones store the rotation in EXIF
small = im.copy(); small.thumbnail((800, 800)); small.save("/tmp/front-800.jpg")
k = im.width / small.width                     # a region picked on the small copy, in its pixels
x0, y0, x1, y1 = 310, 120, 460, 240
im.crop((int(x0 * k), int(y0 * k), int(x1 * k), int(y1 * k))).save("/tmp/front-crop.jpg")
```
