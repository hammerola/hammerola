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
