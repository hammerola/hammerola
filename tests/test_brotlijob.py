"""The brotli copy of a published revision's files (`src/brotlijob.py`) and its
serving (`app._send_file`).

The job is driven on a bare `Store` with a stand-in compressor; the serving and
the start-up sweep go through a real hub. The real script runs only where the
image carries node (`/opt/gltf/node`).
"""

import json
import os
import subprocess
import threading
from pathlib import Path

import pytest
from harness import TOKEN, good_build, start_hub, stop_hub

from src import brotlijob
from src.app import accepts_brotli
from src.brotlijob import NODE, SCRIPT, BrotliJob
from src.store import Store

PID = "brot0001"
OWNER = {"X-Hammerola-Token": TOKEN}
NOTES = {"docs/notes.txt": b"notes, the same in every revision\n" * 20}
NEEDS_NODE = pytest.mark.skipif(not os.path.exists(NODE),
                                reason="the image carries no node")


@pytest.fixture(autouse=True)
def no_job_thread_left():
    """Before AND after: a job nobody closed leaves a thread polling its queue."""
    def alive():
        return [t.name for t in threading.enumerate()
                if t.name == brotlijob.THREAD_NAME]
    assert alive() == [], "an earlier test left a brotli thread running"
    yield
    assert alive() == [], "this test left a brotli thread running"


def halving(seen=None):
    """A compressor whose result is smaller than any file of 5 bytes or more."""
    def compress(pairs):
        for source, destination in pairs:
            if seen is not None:
                seen.append(source)
            data = Path(source).read_bytes()
            Path(destination).write_bytes(b"br" + data[:len(data) // 2])
    return compress


def growing(pairs):
    for source, destination in pairs:
        Path(destination).write_bytes(Path(source).read_bytes() + b"!")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


@pytest.fixture
def job(store):
    made = []

    def make(compressor):
        made.append(BrotliJob(store, compressor))
        return made[-1]
    yield make
    for each in made:
        each.close()


def revision(store, name, files, pid=PID):
    directory = store.build_dir(pid, name)
    for relative, data in files.items():
        (directory / relative).parent.mkdir(parents=True, exist_ok=True)
        (directory / relative).write_bytes(data)
    return directory


def run(job, name, pid=PID):
    job.schedule(pid, name)
    assert job.wait_idle(timeout=30)


def test_every_file_of_a_revision_gets_a_copy_but_dot_entries_and_copies(
        store, job):
    files = {"a.json": b"x" * 100, "docs/b.txt": b"y" * 100,
             ".files.sha256": b"z" * 100, ".hidden/c.txt": b"w" * 100}
    directory = revision(store, "r1", files)
    (directory / "link.json").symlink_to("a.json")
    run(job(halving()), "r1")
    run(job(halving()), "r1")

    assert sorted(str(p.relative_to(directory))
                  for p in directory.rglob("*.br")) == ["a.json.br",
                                                        "docs/b.txt.br"]
    assert (directory / "a.json.br").read_bytes() == b"br" + b"x" * 50


def test_a_copy_that_is_not_smaller_is_dropped_with_its_temporary(store, job):
    directory = revision(store, "r1", {"a.json": b"x" * 100})
    run(job(growing), "r1")
    assert not list(directory.glob("*.br"))
    assert [p.name for p in store.project_dir(PID).iterdir()] == ["r1"]


def test_a_file_with_a_twin_that_has_a_copy_gets_a_link_to_it(store, job):
    seen = []
    worker = job(halving(seen))
    first = revision(store, "r1", NOTES)
    run(worker, "r1")
    second = store.build_dir(PID, "r2")
    (second / "docs").mkdir(parents=True)
    os.link(first / "docs/notes.txt", second / "docs/notes.txt")
    run(worker, "r2")

    assert seen == [str(first / "docs/notes.txt")]
    assert (os.stat(second / "docs/notes.txt.br").st_ino
            == os.stat(first / "docs/notes.txt.br").st_ino)


def test_twins_in_one_revision_are_compressed_once(store, job):
    seen = []
    directory = revision(store, "r1", {"a.txt": b"x" * 100})
    os.link(directory / "a.txt", directory / "b.txt")
    run(job(halving(seen)), "r1")
    assert len(seen) == 1
    assert (os.stat(directory / "a.txt.br").st_ino
            == os.stat(directory / "b.txt.br").st_ino)


def test_a_revision_removed_meanwhile_gets_nothing_and_leaves_nothing(
        store, job):
    import shutil
    directory = revision(store, "r1", {"a.json": b"x" * 100})

    def compress_and_lose_the_revision(pairs):
        halving()(pairs)
        shutil.rmtree(directory)

    run(job(compress_and_lose_the_revision), "r1")
    assert not directory.exists()
    assert list(store.project_dir(PID).iterdir()) == []


def test_a_finished_revision_is_not_worked_again(store, job):
    seen = []
    directory = revision(store, "r1", {"a.json": b"x" * 100})
    run(job(growing), "r1")
    assert (directory / brotlijob.DONE_FILE).exists()
    assert [p.name for p in store.project_dir(PID).iterdir()] == ["r1"]
    run(job(halving(seen)), "r1")
    assert seen == [] and not list(directory.glob("*.br"))


def test_a_failing_compressor_leaves_the_revision_as_it_was(store, job):
    directory = revision(store, "r1", {"a.json": b"x" * 100})

    def broken(pairs):
        raise RuntimeError("no node")

    worker = job(broken)
    run(worker, "r1")
    assert not list(directory.glob("*.br"))
    assert not (directory / brotlijob.DONE_FILE).exists()
    # The thread went on: the next revision is worked.
    other = revision(store, "r2", {"a.json": b"y" * 100})
    worker._compress = halving()
    run(worker, "r2")
    assert (other / "a.json.br").exists()


def test_a_draft_slot_is_never_worked(store, job):
    directory = revision(store, "dev", {"a.json": b"x" * 100})
    run(job(halving()), "dev")
    assert not list(directory.glob("*.br"))


def test_files_are_worked_smallest_first_each_installed_when_written(
        store, job):
    directory = revision(store, "r1", {"big.json": b"x" * 400,
                                       "small.json": b"y" * 100,
                                       "mid.json": b"z" * 200})
    order = []

    def compress(pairs):
        # What an earlier file made is already in place by the next call.
        order.append((Path(pairs[0][0]).name,
                      sorted(p.name for p in directory.glob("*.br"))))
        halving()(pairs)

    run(job(compress), "r1")
    assert order == [("small.json", []), ("mid.json", ["small.json.br"]),
                     ("big.json", ["mid.json.br", "small.json.br"])]
    assert (directory / brotlijob.DONE_FILE).exists()


def test_a_run_that_fails_midway_keeps_its_copies_and_the_next_finishes(
        store, job):
    directory = revision(store, "r1", {"big.json": b"x" * 400,
                                       "small.json": b"y" * 100,
                                       "mid.json": b"z" * 200})

    def fails_after_the_first(pairs):
        if Path(pairs[0][0]).name != "small.json":
            raise RuntimeError("node died")
        halving()(pairs)

    run(job(fails_after_the_first), "r1")
    assert sorted(p.name for p in directory.glob("*.br")) == ["small.json.br"]
    assert not (directory / brotlijob.DONE_FILE).exists()
    seen = []
    run(job(halving(seen)), "r1")
    assert sorted(Path(source).name for source in seen) == ["big.json",
                                                            "mid.json"]
    assert (directory / brotlijob.DONE_FILE).exists()


def test_a_compressor_that_writes_nothing_is_a_failure_without_a_marker(
        store, job):
    directory = revision(store, "r1", {"a.json": b"x" * 100})
    run(job(lambda pairs: None), "r1")
    assert not (directory / brotlijob.DONE_FILE).exists()
    assert [p.name for p in store.project_dir(PID).iterdir()] == ["r1"]


def test_a_closed_job_marks_nothing(store, job):
    directory = revision(store, "r1", {"a.json": b"x" * 100})
    worker = job(None)
    worker.close()
    with pytest.raises(RuntimeError):
        worker._work(PID, "r1")
    assert not (directory / brotlijob.DONE_FILE).exists()
    assert not list(directory.glob("*.br"))


def test_a_copy_is_not_handed_on_to_a_revision_copied_from_one_without_a_record(
        brotli_hub):
    first = published(brotli_hub)
    (first / ".files.sha256").unlink()
    (first / "meta.json.br").write_bytes(b"stale")
    meta = json.loads((first / "meta.json").read_text(encoding="utf-8"))
    meta["commit"] = "c2"
    status, _ = brotli_hub.store.publish_copy(PID, "c1", "c2", meta, "digest",
                                              "main")
    assert status == 201
    second = brotli_hub.project_dir(PID) / "c2"
    assert brotli_hub.server.brotli.wait_idle(timeout=30)
    assert (second / "meta.json.br").read_bytes() != b"stale"


# -- the script ---------------------------------------------------------------
def _node(*arguments):
    return subprocess.run([NODE, *arguments], capture_output=True)


@NEEDS_NODE
def test_the_script_writes_a_brotli_stream_that_reads_back(tmp_path):
    source = tmp_path / "a.json"
    source.write_bytes(b'{"vertices": [1, 2, 3]}' * 500)
    other = tmp_path / "b.txt"
    other.write_bytes(b"")
    done = _node(str(SCRIPT), str(source), str(tmp_path / "a.br"),
                 str(other), str(tmp_path / "b.br"))
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "a.br").stat().st_size < source.stat().st_size
    back = _node("-e", "process.stdout.write(require('zlib').brotliDecompressSync("
                       "require('fs').readFileSync(process.argv[1])))",
                 str(tmp_path / "a.br"))
    assert back.stdout == source.read_bytes()


@NEEDS_NODE
def test_the_script_fails_on_a_missing_source_and_on_a_odd_argument_list(
        tmp_path):
    assert _node(str(SCRIPT), str(tmp_path / "none"),
                 str(tmp_path / "x.br")).returncode != 0
    assert _node(str(SCRIPT), str(tmp_path / "none")).returncode != 0


@NEEDS_NODE
def test_the_job_runs_the_script_by_default(store, job):
    directory = revision(store, "r1", {"a.json": b'{"k": 1}' * 400})
    run(job(None), "r1")
    assert (directory / "a.json.br").stat().st_size < 3200
    assert [p.name for p in store.project_dir(PID).iterdir()] == ["r1"]


def test_the_node_path_is_the_one_the_build_uses():
    from src.cadbuild import publish
    assert NODE == publish.NODE


# -- serving --------------------------------------------------------------------
@pytest.fixture
def brotli_hub(tmp_path):
    hub = start_hub(tmp_path / "data", brotli_runner=halving())
    yield hub
    stop_hub(hub)


def published(hub, commit="c1", marker="a"):
    assert hub.publish(PID, commit, good_build(marker, extra_files=NOTES)
                       ).status_code == 201
    assert hub.server.brotli.wait_idle(timeout=30)
    return hub.project_dir(PID) / commit


def test_a_client_that_accepts_brotli_gets_the_copy_typed_by_the_asked_name(
        brotli_hub):
    directory = published(brotli_hub)
    plain = brotli_hub.get(f"/project/{PID}/c1/assembled.json")
    packed = brotli_hub.get(f"/project/{PID}/c1/assembled.json",
                            headers={"Accept-Encoding": "gzip, br;q=0.8"})
    copy = (directory / "assembled.json.br").read_bytes()

    assert plain.status_code == packed.status_code == 200
    assert packed.headers["Content-Encoding"] == "br"
    assert packed.headers["Content-Length"] == str(len(copy))
    assert packed.headers["Content-Type"] == plain.headers["Content-Type"]
    assert packed.headers["Content-Type"] == "application/json"
    assert packed.headers["Cache-Control"] == plain.headers["Cache-Control"]
    assert packed.content == copy
    assert "Content-Encoding" not in plain.headers
    assert plain.content == (directory / "assembled.json").read_bytes()


@pytest.mark.parametrize("accept", [None, "gzip", "br;q=0", "brx", "*"])
def test_a_client_that_does_not_accept_brotli_gets_the_file(brotli_hub, accept):
    published(brotli_hub)
    headers = {} if accept is None else {"Accept-Encoding": accept}
    answer = brotli_hub.get(f"/project/{PID}/c1/assembled.json",
                            headers=headers)
    assert "Content-Encoding" not in answer.headers
    assert answer.headers["Vary"] == "Accept-Encoding"
    assert answer.content.startswith(b"{")


def test_a_file_without_a_copy_is_the_file_and_still_varies(brotli_hub):
    directory = published(brotli_hub)
    (directory / "assembled.json.br").unlink()
    answer = brotli_hub.get(f"/project/{PID}/c1/assembled.json",
                            headers={"Accept-Encoding": "br"})
    assert answer.status_code == 200
    assert "Content-Encoding" not in answer.headers
    assert answer.headers["Vary"] == "Accept-Encoding"


def test_a_pointer_keeps_the_etag_of_the_file_and_answers_304_with_vary(
        brotli_hub):
    published(brotli_hub)
    path = f"/project/{PID}/latest/assembled.json"
    plain = brotli_hub.get(path)
    packed = brotli_hub.get(path, headers={"Accept-Encoding": "br"})
    assert packed.headers["Content-Encoding"] == "br"
    assert packed.headers["ETag"] == plain.headers["ETag"]
    assert packed.headers["Vary"] == plain.headers["Vary"] == "Accept-Encoding"

    again = brotli_hub.get(path, headers={"Accept-Encoding": "br",
                                          "If-None-Match": plain.headers["ETag"]})
    assert again.status_code == 304
    assert again.headers["Vary"] == "Accept-Encoding"


def test_head_says_what_get_says(brotli_hub):
    published(brotli_hub)
    path = f"/project/{PID}/c1/assembled.json"
    asked = {"Accept-Encoding": "br"}
    got = brotli_hub.get(path, headers=asked)
    import httpx
    head = httpx.head(brotli_hub.url + path, headers=asked, trust_env=False)
    assert head.status_code == 200 and not head.content
    for name in ("Content-Encoding", "Content-Length", "Content-Type", "Vary"):
        assert head.headers[name] == got.headers[name], name


def test_a_download_is_typed_by_its_name_not_by_its_copy(brotli_hub):
    published(brotli_hub)
    path = f"/project/{PID}/c1/lid.stl"
    plain = brotli_hub.get(path, headers=OWNER)
    packed = brotli_hub.get(path, headers={**OWNER, "Accept-Encoding": "br"})
    assert packed.headers["Content-Encoding"] == "br"
    for name in ("Content-Type", "Content-Disposition"):
        assert packed.headers.get(name) == plain.headers.get(name), name


def test_a_draft_never_has_a_copy_and_the_revision_slot_copy_has_none(
        brotli_hub):
    directory = published(brotli_hub)
    assert (directory / "assembled.json.br").exists()
    slot = brotli_hub.project_dir(PID) / "dev"
    assert not list(slot.rglob("*.br"))

    assert brotli_hub.publish(PID, "dev", good_build("draft")).status_code == 201
    assert brotli_hub.server.brotli.wait_idle(timeout=30)
    assert not list(slot.rglob("*.br"))
    answer = brotli_hub.get(f"/project/{PID}/dev/assembled.json",
                            headers={"Accept-Encoding": "br"})
    assert answer.status_code == 200
    assert "Content-Encoding" not in answer.headers
    assert answer.headers["Vary"] == "Accept-Encoding"


def test_a_file_unchanged_between_revisions_shares_its_copy(brotli_hub):
    first = published(brotli_hub, "c1", "a")
    second = published(brotli_hub, "c2", "b")
    assert (os.stat(first / "docs/notes.txt.br").st_ino
            == os.stat(second / "docs/notes.txt.br").st_ino)
    assert (os.stat(first / "assembled.json.br").st_ino
            != os.stat(second / "assembled.json.br").st_ino)


def test_the_start_sweeps_the_revisions_that_lack_copies_newest_first(tmp_path):
    def no_node(pairs):
        raise RuntimeError("no node")

    first = start_hub(tmp_path / "data", brotli_runner=no_node)
    try:
        for commit in ("c1", "c2"):
            assert first.publish(PID, commit, good_build(commit)
                                 ).status_code == 201
        assert first.server.brotli.wait_idle(timeout=30)
    finally:
        stop_hub(first)

    seen = []
    second = start_hub(tmp_path / "data", brotli_runner=halving(seen))
    try:
        assert second.server.brotli.wait_idle(timeout=30)
        pdir = second.project_dir(PID)
        for commit in ("c1", "c2"):
            assert (pdir / commit / "assembled.json.br").exists(), commit
        assert not list((pdir / "dev").glob("*.br"))
        order = [Path(source).parent.name for source in seen]
        assert order.index("c2") < order.index("c1")
    finally:
        stop_hub(second)

    again = []
    third = start_hub(tmp_path / "data", brotli_runner=halving(again))
    try:
        assert third.server.brotli.wait_idle(timeout=30)
        assert again == []
        marker = f"/project/{PID}/c1/{brotlijob.DONE_FILE}"
        assert third.get(marker, headers=OWNER).status_code == 404
    finally:
        stop_hub(third)


def test_a_revision_published_meanwhile_goes_ahead_of_the_backlog(tmp_path):
    def no_node(pairs):
        raise RuntimeError("no node")

    first = start_hub(tmp_path / "data", brotli_runner=no_node)
    try:
        for commit in ("c0", "c1"):
            assert first.publish(PID, commit, good_build(commit)
                                 ).status_code == 201
        assert first.server.brotli.wait_idle(timeout=30)
    finally:
        stop_hub(first)

    seen = []
    started = threading.Event()

    def publishing_midway(pairs):
        if not seen:
            # The worker starts inside `start_hub`, before `hub` is bound.
            assert started.wait(30)
            assert hub.publish(PID, "c2", good_build("c2")).status_code == 201
        halving(seen)(pairs)

    hub = start_hub(tmp_path / "data", brotli_runner=publishing_midway)
    started.set()
    try:
        assert hub.server.brotli.wait_idle(timeout=30)
        pdir = hub.project_dir(PID)
        order = [Path(source).relative_to(pdir).parts[0] for source in seen]
        fresh = order.count("c2")
        rest = order[fresh + 1:]
        # The backlog is c1, c0: c1's first file, then the whole fresh
        # revision, then the rest of c1 back at the head, then c0.
        assert fresh >= 1 and rest.count("c1") >= 1 and rest.count("c0") >= 1
        assert order[:fresh + 1] == ["c1"] + ["c2"] * fresh
        assert rest == ["c1"] * rest.count("c1") + ["c0"] * rest.count("c0")
        for commit in ("c0", "c1", "c2"):
            assert (pdir / commit / brotlijob.DONE_FILE).exists(), commit
    finally:
        stop_hub(hub)


@pytest.mark.parametrize("header, accepted", [
    ("br", True), ("gzip, deflate, br", True), ("BR;q=0.5", True),
    ("br; q=1", True), ("br;q=0", False), ("br;q=0.0", False),
    ("br;q=x", False), ("", False), ("gzip", False), ("*", False)])
def test_accept_encoding_is_read_for_br_with_a_quality(header, accepted):
    assert accepts_brotli(header) is accepted
