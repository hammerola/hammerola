#!/bin/bash
# usage: ready.sh <board.kicad_pcb>   (board-readiness gate: drc.sh -> geocheck.py -> inv.py on a copy, then audit.py on the .kicad_sch named like the board, if there is one; board and schematic are not modified)
# needs: bash, python3, kicad-cli (KICAD_CLI) and KiCad's bundled Python with pcbnew (KICAD_PY overrides the macOS path)
# exit 1 if DRC has an error, a dangling track or via, or an unconnected item, geocheck.py finds anything but its advisory kinds, a fitted footprint is neither SMD nor THT, or audit.py finds an error
set -u
H="$(cd "$(dirname "$0")" && pwd)"
PY="${KICAD_PY:-/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3}"
B="${1:?usage: ready.sh <board.kicad_pcb>}"
OUT="$(mktemp -d "${TMPDIR:-/tmp}/ready.XXXXXX")"
C="$OUT/$(basename "$B")"
fail=0
echo "== DRC"
bash "$H/drc.sh" "$B" - "$OUT" || fail=1
echo "== track geometry (findings: $OUT/geo.json)"
"$PY" "$H/geocheck.py" "$C" "$OUT/geo.json" || fail=1
echo "== footprints (full list: $OUT/inv.txt)"
"$PY" "$H/inv.py" "$C" > "$OUT/inv.txt" || fail=1
grep -E '^(visible refs|mounting|unspec fitted)' "$OUT/inv.txt"
if [ -f "${B%.kicad_pcb}.kicad_sch" ]; then
  echo "== parts and wiring"
  python3 "$H/audit.py" "${B%.kicad_pcb}.kicad_sch" || fail=1
else
  echo "== parts and wiring: skipped, no .kicad_sch named like the board"
fi
if [ "$fail" -eq 0 ]; then echo "== ready.sh: PASS"; else echo "== ready.sh: FAIL"; fi
exit "$fail"
