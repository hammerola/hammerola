"""The brotli copy of every file of a published revision, made in the background.

A view's geometry is tens of megabytes of JSON, and the proxy in front of the hub
gzips what it passes on the fly. A copy made ahead of time at the top quality is
a third smaller than that and costs the browser nothing: the hub serves
`<name>.br` beside `<name>` to a client that accepts it (`app._send_file`), and
the proxy leaves an answer that already carries a Content-Encoding alone. Until
the copy exists the plain file is served, so nothing waits for it: publication
only queues the revision (`BrotliJob.schedule`) and one thread works the queues:
a revision published while the hub runs goes ahead of the ones a start finds
on the volume, which step aside for it between files.

Only published revisions get a copy. A draft is rewritten by every build, so
its slot is never queued and no copy is ever written into it.

A revision's files are compressed one `node brotli.cjs` process each, smallest
first, at low priority, writing next to the project's other temporaries (`.wip-`
names, which `Store._sweep_leftovers` collects after a crash). Each result is
put in place as soon as it is written, so the small files the browser needs
first do not wait for the large ones. A result is kept only when it is smaller
than the file, and is installed under the project's lock after checking that the
revision still exists: `Store.remove_variant` deletes revisions under that lock.

Identical files are hard links (`Store._dedupe`), so a file that shares its
inode with one that already has a copy gets a hard link to that copy instead of
a second compression.

A failure (no node, a crash) is logged and leaves the revision without the
marker: the copies already installed stay, the rest of its files are served
plain, and the next start (`schedule_existing`) compresses them. A revision
worked without a failure gets the marker (`DONE_FILE`), so a file that never
shrinks is not compressed again at every start. The marker is a dot entry like
the store's own records: neither served nor listed, and outside the digest
records `_dedupe` reads.
"""

import os
import signal
import subprocess
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

from loguru import logger

from src.store import (BROTLI_SUFFIX, JSON_TMP_PREFIX, RESERVED_BUILD_NAMES,
                       Store, atomic_write_bytes)

THREAD_NAME = "hammerola-brotli"

# Where the image puts node (`src/cadbuild/publish.py` names the same path;
# tests/test_brotlijob.py holds the two together).
NODE = "/opt/gltf/node"
SCRIPT = Path(__file__).with_name("brotli.cjs")

SUFFIX = BROTLI_SUFFIX
DONE_FILE = ".brotli-done"
# `nice -n`: a compression of tens of megabytes at quality 11 takes minutes of
# one core, and the hub's requests come first.
NICENESS = "19"


def eligible(revision: Path) -> list[str]:
    """The files of a revision that get a copy and have none yet, as paths
    relative to it: regular files outside dot entries, not themselves copies."""
    found = []
    for directory, subdirectories, names in os.walk(revision):
        subdirectories[:] = [name for name in subdirectories
                             if not name.startswith(".")]
        for name in names:
            path = Path(directory) / name
            if (name.startswith(".") or name.endswith(SUFFIX)
                    or path.is_symlink() or not path.is_file()
                    or os.path.lexists(f"{path}{SUFFIX}")):
                continue
            found.append(str(path.relative_to(revision)))
    return sorted(found)


class BrotliJob:
    """The queues of revisions to compress and the thread that works them.

    All the memory is here, under one lock: nothing at module level.
    `compressor(pairs)` writes the brotli form of each `(source, destination)`
    and raises when it cannot; the default runs the node script, and a test
    puts its own.
    """

    def __init__(self, store: Store, compressor=None):
        self._store = store
        self._compress = compressor or self._run_node
        self._cond = threading.Condition()
        # `(pid, revision)` in the order they wait. A revision published while
        # the hub runs goes first: the backlog a start finds on the volume
        # takes hours of one core. Changed in place only, under the lock.
        self._fresh: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._backlog: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._current: tuple[str, str] | None = None
        self._process: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def schedule(self, pid: str, revision: str) -> None:
        """Queue one revision ahead of the backlog. Returns at once."""
        self._enqueue(self._fresh, [(pid, revision)])

    def schedule_existing(self) -> None:
        """Queue every published revision on the volume, newest first, for the
        ones a hub without node, or stopped before the copy was made, left
        without copies, behind any revision published meanwhile. The worker
        passes by a revision that has none missing."""
        found = []
        for entry in sorted(self._store.projects_dir.iterdir()):
            if entry.name.startswith(".") or not entry.is_dir():
                continue
            for meta in self._store.builds_of(entry.name):
                found.append((str(meta.get("published") or ""), entry.name,
                              meta["commit"]))
        found.sort(reverse=True)
        self._enqueue(self._backlog,
                      [(pid, revision) for _, pid, revision in found])

    def wait_idle(self, timeout: float = 60) -> bool:
        """Wait until nothing is queued and nothing is compressing. -> whether
        that came before `timeout`."""
        with self._cond:
            return self._cond.wait_for(
                lambda: (not self._fresh and not self._backlog
                         and self._current is None), timeout)

    def close(self) -> None:
        """Kill the compression that is running, stop the thread, wait for it
        briefly."""
        with self._cond:
            self._closed = True
            process, thread = self._process, self._thread
            self._cond.notify_all()
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if thread is not None:
            thread.join(timeout=5)

    def _enqueue(self, queue, items) -> None:
        with self._cond:
            if self._closed or not items:
                return
            for item in items:
                queue.setdefault(item, None)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name=THREAD_NAME, daemon=True)
                self._thread.start()
            self._cond.notify_all()

    def _run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(
                    lambda: self._fresh or self._backlog or self._closed)
                if self._closed:
                    return
                queue = self._fresh or self._backlog
                item = next(iter(queue))
                del queue[item]
                self._current = item
            try:
                self._work(*item, yields=queue is self._backlog)
            except Exception:
                logger.exception(f"brotli {item[0]}/{item[1]}: stopped, the rest "
                                 f"is retried at the next start")
            finally:
                with self._cond:
                    self._current = None
                    self._cond.notify_all()

    # -- one revision --------------------------------------------------------
    def _work(self, pid: str, name: str, yields: bool = False) -> None:
        """`yields`: a backlog revision steps aside between files for a
        revision published meanwhile, back at the head of the backlog. Its
        copies so far stay, and it resumes without them (`eligible`)."""
        revision = self._store.build_dir(pid, name)
        if (name in RESERVED_BUILD_NAMES or not revision.is_dir()
                or (revision / DONE_FILE).exists()):
            return
        pending = eligible(revision)
        if not pending:
            self._mark_done(pid, revision)
            return
        copies = self._existing_copies(pid)
        # Files sharing an inode are one content: the first of each is the one
        # that is compressed, the others are linked to its copy.
        groups: dict[tuple, list[str]] = {}
        for relative in pending:
            info = os.stat(revision / relative)
            groups.setdefault((info.st_dev, info.st_ino), []).append(relative)

        linked = set()
        with self._store._lock_for(pid):
            if not revision.is_dir():
                return
            for key, names in groups.items():
                # Checked under the lock: a twin whose revision was removed
                # since the walk above is no copy, and that content is
                # compressed below like any other.
                if key in copies and copies[key].is_file():
                    self._install(revision, names, copies[key], None)
                    linked.add(key)
        # Smallest first, each installed as soon as it is written: the files
        # the browser downloads first are not behind the largest ones.
        to_compress = sorted((names for key, names in groups.items()
                              if key not in linked),
                             key=lambda names: os.stat(revision / names[0]).st_size)
        for names in to_compress:
            if yields and self._step_aside((pid, name)):
                return
            tmp = self._store.project_dir(pid) / (
                f"{JSON_TMP_PREFIX}br-{uuid.uuid4().hex}")
            try:
                self._compress([(str(revision / names[0]), str(tmp))])
                if not tmp.exists():
                    raise RuntimeError(f"no output for {revision / names[0]}")
                with self._store._lock_for(pid):
                    if not revision.is_dir():
                        return
                    self._install(revision, names, None, tmp)
            finally:
                tmp.unlink(missing_ok=True)
        self._mark_done(pid, revision)

    def _step_aside(self, item: tuple[str, str]) -> bool:
        """Put `item` back at the head of the backlog when a freshly published
        revision waits. -> whether it did."""
        with self._cond:
            if not self._fresh:
                return False
            self._backlog[item] = None
            self._backlog.move_to_end(item, last=False)
            return True

    def _mark_done(self, pid: str, revision: Path) -> None:
        with self._store._lock_for(pid):
            if revision.is_dir():
                self._write_marker(pid, revision)

    def _write_marker(self, pid: str, revision: Path) -> None:
        """Under the project lock, with its temporary where the sweep looks."""
        atomic_write_bytes(revision / DONE_FILE, b"",
                           tmp_dir=self._store.project_dir(pid))

    def _existing_copies(self, pid: str) -> dict[tuple, Path]:
        """`{(device, inode): copy}` for every file of the project's revisions
        that has a copy beside it."""
        copies = {}
        pdir = self._store.project_dir(pid)
        for entry in pdir.iterdir():
            if (entry.name.startswith(".") or entry.name in RESERVED_BUILD_NAMES
                    or entry.is_symlink() or not entry.is_dir()):
                continue
            for directory, subdirectories, names in os.walk(entry):
                subdirectories[:] = [name for name in subdirectories
                                     if not name.startswith(".")]
                for name in names:
                    packed = Path(directory) / f"{name}{SUFFIX}"
                    if name.endswith(SUFFIX) or not packed.is_file():
                        continue
                    try:
                        info = os.stat(Path(directory) / name)
                    except OSError:
                        continue
                    copies.setdefault((info.st_dev, info.st_ino), packed)
        return copies

    @staticmethod
    def _install(revision: Path, names: list[str], twin: Path | None,
                 made: Path | None) -> None:
        """Put a copy beside each of `names`: a hard link to the copy of a file
        with the same inode (`twin`), else `made`, kept when smaller than the
        file. Under the project lock."""
        source = twin
        if source is None:
            try:
                if made.stat().st_size >= os.stat(revision / names[0]).st_size:
                    return
            except OSError as error:
                logger.warning(f"brotli: no copy of {revision / names[0]}: "
                               f"{error}")
                return
        for relative in names:
            target = revision / f"{relative}{SUFFIX}"
            try:
                if source is None:
                    os.rename(made, target)
                    source = target
                elif not os.path.lexists(target):
                    os.link(source, target)
            except OSError as error:
                logger.warning(f"brotli: no copy of {target}: {error}")

    def _run_node(self, pairs) -> None:
        arguments = [argument for pair in pairs for argument in pair]
        with self._cond:
            if self._closed:
                raise RuntimeError("the job is closed")
            self._process = process = subprocess.Popen(
                ["nice", "-n", NICENESS, NODE, str(SCRIPT), *arguments],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, start_new_session=True)
        try:
            _, error = process.communicate()
        finally:
            with self._cond:
                self._process = None
        if process.returncode != 0:
            raise RuntimeError(
                f"node exited {process.returncode}: "
                f"{error.decode('utf-8', 'replace').strip()[-300:]}")
