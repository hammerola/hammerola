"""The ready-built `pcl` binaries of the scan skill, and the sources they were built from.

`skills/hammerola-scan/bin/SOURCES.sha256` lists a hash of every file that goes
into the build. A source edited without a rebuild leaves binaries that no longer
match what the owner reads in `pcl/`, with every other check green.
"""

import hashlib
import shutil

from src import onboarding

SCAN = onboarding.SKILLS_DIR / "hammerola-scan"
LIST = "bin/SOURCES.sha256"
FIX = ("run `make pcl` and commit the sources and the build together, so the "
       "binaries in `bin/` are built from the sources beside them")


def problems(scan) -> list:
    """What is wrong between the list and `pcl/` of a scan skill at `scan`."""
    listed = {}
    for line in (scan / LIST).read_text(encoding="utf-8").splitlines():
        digest, name = line.split(None, 1)
        listed[name] = digest
    sources = {"Cargo.toml", "Cargo.lock",
               *(path.name for path in (scan / "pcl").glob("*.rs"))}
    found = [f"{name} is listed and is not a source of the build"
             for name in sorted(set(listed) - sources)]
    found += [f"{name} is a source of the build and is not listed"
              for name in sorted(sources - set(listed))]
    for name in sorted(sources & set(listed)):
        actual = hashlib.sha256((scan / "pcl" / name).read_bytes()).hexdigest()
        if actual != listed[name]:
            found.append(f"{name} changed since the binaries were built")
    return found


def test_the_binaries_are_built_from_the_sources_beside_them():
    assert problems(SCAN) == [], FIX


def test_the_check_sees_a_changed_source_and_a_new_one(tmp_path):
    """Without this a list that matched nothing would keep the test green."""
    copy = tmp_path / "hammerola-scan"
    shutil.copytree(SCAN, copy, ignore=shutil.ignore_patterns("bin", ".target"))
    (copy / "bin").mkdir()
    shutil.copy(SCAN / LIST, copy / LIST)
    assert problems(copy) == []

    (copy / "pcl" / "main.rs").write_bytes(
        (copy / "pcl" / "main.rs").read_bytes() + b"\n")
    assert problems(copy) == ["main.rs changed since the binaries were built"]

    (copy / "pcl" / "extra.rs").write_text("", encoding="utf-8")
    assert "extra.rs is a source of the build and is not listed" in problems(copy)
