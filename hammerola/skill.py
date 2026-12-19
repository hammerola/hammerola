"""`hammerola skill` and `skill update` — the instructions, and whether they are stale.

The client, the template and the model contract fail loudly when stale (a
stale client refuses to publish, see `update.py`); a stale skill fails
silently, teaching renamed commands and removed flags. This verb checks it.

The hub serves a SET of skills, one directory each, and the client installs
them side by side in the directory Claude Code reads skills from. A directory
there is OURS when its `SKILL.md` names the skill the same as the directory is
named and the name is `hammerola` or `hammerola-<something>`; everything else
under that directory is somebody else's skill and is never written into,
digested or swept.

Two other moments look too, at `DEFAULT_PATH` only and out of a manifest they
fetched anyway (`stale_notice`): `update`, and the refusal of a client older
than its hub — the client moved, so the commands the skills teach may have.
Nothing looks anywhere else, because the tool cannot know which copy of the
skills an agent is reading (plugin, project copy, ...). Nothing blocks a push on
a stale skill.

No token: `/start` and the skill archive are public (`src/onboarding.py`).

The installed set and the hub's are compared by `tree_digest`, a digest of
every file of every skill in it. The hub imports this same function for the
manifest's `skill_digest` (this package imports nothing from the service), so
both sides compute it one way and any change to any file of any skill changes
it.
"""

import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

from hammerola import config
from hammerola.errors import ClientError
from hammerola.hub import HubError
from hammerola.sources import public_hub
from hammerola.unpack import extract, read_members

# The directory Claude Code reads skills from, and the one this installs into:
# one subdirectory per skill, each with its `SKILL.md` and the files that entry
# document points at by relative path, so they land together or not at all.
DEFAULT_PATH = "~/.claude/skills"

# The entry document of each skill directory, whose frontmatter names the skill.
# The hub spells it too (`onboarding.SKILL_ENTRY`) and a test compares the two.
ENTRY = "SKILL.md"

# Manifest keys; a test compares them with `src/onboarding.py`.
SKILL_KEY = "skill"
DIGEST_KEY = "skill_digest"

# How many hex digits of a digest are printed: enough to tell two copies apart
# by eye, short enough to read.
SHOWN = 12

# The frontmatter block (no YAML parser in the stdlib) and the `name:` in it.
_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_NAME_LINE = re.compile(r"^name:[ \t]*(\S+)[ \t]*$", re.MULTILINE)

# What makes a skill name OURS rather than somebody else's: the family prefix.
# Together with the name matching the directory it decides which directories
# may be written into and swept, so `tests/test_onboarding.py` holds it against
# every directory the hub serves.
FAMILY = "hammerola"

UPDATE_HINT = "hammerola skill update"


def run(args) -> int:
    """`skill`, or `skill update` — whichever the parser reached."""
    if args.skill_command == "update":
        return update(args)
    return show(args)


def show(args) -> int:
    """Say which copy is here and which the hub serves. -> exit code.

    Zero whenever the question is answered, stale or not installed included.
    Unreachable hub, missing address or unreadable directory raise.
    """
    path = _path(args)
    refused = _a_skills_own_directory(path)
    # Only our own directories are read: a refused `--path` may be one skill's
    # or somebody's folder.
    names = [] if refused is not None else our_skills(path)
    local = tree_digest(path) if names else None

    # The local half is printed before the network is touched.
    if refused is not None:
        print(f"found at {config.display_path(path)}, not a directory of "
              f"skills")
    elif local is None:
        print(f"not installed: no skill of this family in "
              f"{config.display_path(path)}")
    else:
        print(f"digest {local[:SHOWN]} installed at "
              f"{config.display_path(path)} ({', '.join(names)})")
    sys.stdout.flush()

    hub_url = config.hub_url(None)
    served = _served_digest(hub_url)
    print(f"digest {served[:SHOWN]} served by {hub_url}")

    if refused is None and local == served:
        print("up to date")
        return 0
    if refused is None:
        # About to recommend an update: ask the place check `install` runs,
        # over the skills this hub serves, so a command that would refuse is
        # not the one recommended.
        try:
            _fetch_and_check(path, public_hub(hub_url), hub_url)
        except ClientError as error:
            refused = str(error).rsplit("\n  Nothing was written.", 1)[0]
    if refused is not None:
        # `update` refuses this directory, so do not send anybody at it.
        print(f"`{UPDATE_HINT}` will not write here: {refused}")
    elif local is None:
        print(f"`{UPDATE_HINT}` installs them")
    else:
        print(f"out of date. `{UPDATE_HINT}` writes the hub's copy over it")
    return 0


def stale_notice(served):
    """The line saying the installed skills are not the hub's, or None.

    `served` is the `skill_digest` of a manifest the caller already holds, so
    the question costs no round trip. Only our own skills at `DEFAULT_PATH` are
    compared. Nothing of ours installed there and a hub that states no digest
    both give None: the caller's own answer goes on, and `hammerola skill` is
    the verb that explains those states.
    """
    try:
        # No HOME and no passwd entry is an ordinary state in a container
        # started with `--user` (`config._home`).
        path = Path(DEFAULT_PATH).expanduser()
    except (RuntimeError, KeyError):
        return None
    if not isinstance(served, str):
        return None
    # The question is a side note: a file the walk cannot read must not take
    # the caller's own answer, a written client or a refusal, down with it.
    try:
        if not our_skills(path):
            return None
        installed = tree_digest(path)
    except (OSError, ClientError):
        return None
    if installed == served:
        return None
    return (f"the skills at {config.display_path(path)} are out of date: run "
            f"`{UPDATE_HINT}` and read them again")


def update(args) -> int:
    """`skill update`: `install` into `--path`, or the usual place."""
    return install(_path(args))


def install(path: Path, hub=None) -> int:
    """Fetch the hub's skills and write them into `path`. -> exit code.

    `hub` is passed by `login`, which installs the skills at `DEFAULT_PATH`
    through the address and proxy login it has just checked; `skill update`
    builds it from the settings.

    The archive is read whole and every refusal (`_refuse_the_archive`,
    `_refuse_the_place`) comes before a single file is opened for writing, so a
    proxy's login page never lands as the agent's instructions and a mistyped
    `--path` costs an error message and nothing on disk.

    Then the skills are written and the directory is made to match the archive:
    inside each skill the files the archive did not write are removed, and so
    is every other skill of ours that the archive no longer carries. Somebody
    else's directory beside them is never touched.
    """
    hub = hub or public_hub(config.hub_url(None))
    hub_url = hub.url
    body, names = _fetch_and_check(path, hub, hub_url)
    served_from = f"the skills {hub_url} served"

    before_names = our_skills(path)
    before = tree_digest(path) if before_names else None

    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ClientError(f"cannot create {path}: {error}") from error
    written = extract(body, path, served_from)
    print(f"wrote {len(written)} files of {', '.join(names)} to "
          f"{config.display_path(path)}")

    removed = _sweep(path, written, names)
    for name in before_names:
        if name not in names and _remove_whole(path / name):
            removed.append(f"{name}/")
    if removed:
        print(f"  removed {', '.join(removed)}, which this version does not "
              f"have")
    # Read once the sweep is done, so it is the digest `hammerola skill` finds.
    print(f"  {_moved(before, tree_digest(path))}")
    return 0


def _fetch_and_check(path: Path, hub, hub_url: str):
    """Fetch the archive and run every refusal. -> (archive bytes, skill names).

    Nothing is written; `install` and `show` both ask it, so the verb that
    recommends an update and the one that does it agree on what is refused.
    """
    manifest = hub.start()
    where = manifest.get(SKILL_KEY)
    if not isinstance(where, str) or not where:
        raise HubError(f"{hub_url} answered the start manifest without naming "
                       f"the skills.\n  Nothing was written.")
    body = hub.fetch_path(where)
    documents = read_members(body, f"the skills {hub_url} served")
    names = _refuse_the_archive(documents, hub_url)
    _refuse_the_place(path, names)
    return body, names


def _refuse_the_archive(documents: dict, hub_url: str) -> list:
    """The skill names the archive brings, or a refusal. -> names, sorted.

    Every member sits in a top-level directory that carries its own entry
    document, and that document names the skill as the directory is named,
    inside the family. What fails this is not an archive of ours (a proxy's
    page, a hub of another product), and writing it would put directories among
    the agent's skills that the next run could not tell from somebody else's.
    """
    served = f"{hub_url} served an archive that"
    tops = sorted({name.split("/")[0] for name in documents})
    for name in documents:
        if "/" not in name:
            raise ClientError(
                f"{served} has {name} outside any skill directory, so it is "
                f"not a set of skills this can install.\n  Nothing was "
                f"written.")
    for top in tops:
        entry = documents.get(f"{top}/{ENTRY}")
        if entry is None:
            raise ClientError(
                f"{served} has no {top}/{ENTRY}, so {top} is not a skill "
                f"this can install.\n  Nothing was written.")
        try:
            named = _name_of(entry.decode("utf-8"))
        except UnicodeDecodeError:
            named = None
        if not _is_ours_by(top, named):
            says = f"`{named}`" if named else "no skill"
            raise ClientError(
                f"{served} names {says} in {top}/{ENTRY}, and only a "
                f"directory of the family `{FAMILY}`, `{FAMILY}-<name>`, "
                f"whose {ENTRY} names it the same, is installed.\n  Nothing "
                f"was written.")
    return tops


def _refuse_the_place(path: Path, names: list) -> None:
    """Raise unless every skill of the archive may be written under `path`.

    `path` names the directory the skills are in. One that holds an `ENTRY`
    itself is a skill's own directory: written into, it would get our skills as
    subdirectories nobody reads. And a place the archive brings that is already
    there must be ours or empty. Writing into somebody else's skill gains
    nothing, and the run after it would find our document there, read the place
    as ours and sweep their files.

    The refusal LISTS what it found, because the cases that surprise are the
    ones `ls` shows as empty — a `.DS_Store` Finder left.
    """
    reason = _a_skills_own_directory(path)
    if reason is not None:
        raise ClientError(f"{reason}\n  Nothing was written.")
    for name in names:
        target = path / name
        if not os.path.lexists(target) or is_ours(target):
            continue
        shown = config.display_path(target)
        if target.is_symlink():
            raise ClientError(
                f"{shown} is a symlink, and this never writes through one: "
                f"it may point into somebody's checkout.\n  Replace the link "
                f"with a directory, or remove the link itself (not what it "
                f"points at), and the update installs `{name}` fresh.\n  "
                f"Nothing was written.")
        if not target.is_dir():
            raise ClientError(
                f"{shown} is a file, and this install brings a skill of that "
                f"name as a directory.\n  Move the file away and the update "
                f"installs `{name}` fresh.\n  Nothing was written.")
        try:
            found = sorted(entry.name for entry in target.iterdir())
        except OSError as error:
            raise ClientError(
                f"cannot read {shown}: {error}\n  Nothing was written."
            ) from error
        if not found:
            continue
        listed = ", ".join(found[:5]) + (", ..." if len(found) > 5 else "")
        why = (f"its {ENTRY} does not name `{name}`"
               if (target / ENTRY).exists() else f"it holds no {ENTRY}")
        raise ClientError(
            f"{shown} holds {listed} and is not a skill of ours ({why}), and "
            f"this install brings a skill of that "
            f"name. Writing there would put our files among somebody else's, "
            f"and the next update would remove the ones it does not have.\n"
            f"  If {shown} is ours, delete that directory and the update "
            f"installs it fresh.\n  Nothing was written.")


def _a_skills_own_directory(path: Path):
    """Why `path` is one skill's directory and not the directory of skills, or None.

    A path one level too deep, `~/.claude/skills/hammerola`, is the likeliest
    mistake.
    """
    if not (path / ENTRY).exists():
        return None
    return (f"{config.display_path(path)} holds a {ENTRY}, so it is one "
            f"skill's directory, and `--path` names the directory the skills "
            f"are in: try `--path {config.display_path(path.parent)}`.")


def _sweep(path: Path, written: list, names: list) -> list:
    """Delete what this version did not write inside the skills it wrote. -> removed.

    A reference withdrawn in a later version would otherwise stay on disk,
    where an agent finds it with `ls` and reads a rule that was taken back as
    one that still stands — nothing about it looks stale, since the entry
    document beside it is current. The same holds for a script that moved to
    another skill.

    What `tree_files` leaves out of the digest is left alone here, in the
    directories the archive writes into: a name that starts with `.` or
    `__pycache__` is the editor's, Finder's or Python's, and a build output
    kept in a hidden directory is the owner's. A directory the archive writes
    nothing below goes whole (`_remove_unwritten_directories`).

    Deepest first, so a directory is empty by the time it is tried; one that
    still holds something is one this version writes into, or holds what was
    left alone, and is kept. Returned: each file removed, and each directory
    removed whole as `<dir>/`; a directory merely emptied by the files in it is
    not listed.

    A symlink is removed as itself, never followed: `is_dir()` says yes to one
    that points at a directory, and `rmdir` would then ask about the target.
    """
    keep = {path.joinpath(*name.split("/")) for name in written}
    written_dirs = {parent for item in keep for parent in item.parents}
    removed = []
    for name in names:
        root = path / name
        removed.extend(_remove_unwritten_directories(path, root, written_dirs))
        for item in sorted(root.rglob("*"), reverse=True):
            if _left_out(item.relative_to(path).as_posix()):
                continue
            if item.is_dir() and not item.is_symlink():
                try:
                    item.rmdir()
                except OSError:
                    pass
                continue
            if item in keep:
                continue
            try:
                item.unlink()
            except OSError as error:
                # Not a failed update: the skills are written, and the lines
                # above have said so. This is the one thing left undone, and
                # it is said out loud, because a withdrawn document nobody
                # knows is still there is exactly what this removal prevents.
                print(f"  cannot remove {config.display_path(item)}: {error}")
                continue
            removed.append(item.relative_to(path).as_posix())
    return sorted(removed)


def _remove_unwritten_directories(path: Path, root: Path, written_dirs) -> list:
    """Remove, whole, each visible directory under `root` the archive writes nothing below.

    A directory that moved to another skill (the scan tools' `pcl/`) is taken
    with its hidden contents: the build output in it is a stale binary of a
    tool that no longer lives here. Hidden entries are kept only in directories
    the archive still writes into. Symlinks are never entered. -> `<dir>/`
    for each one removed.
    """
    removed = []
    pending = [root]
    while pending:
        for child in sorted(pending.pop().iterdir()):
            if (child.is_symlink() or not child.is_dir()
                    or _left_out(child.relative_to(path).as_posix())):
                continue
            if child in written_dirs:
                pending.append(child)
            elif _remove_whole(child):
                removed.append(f"{child.relative_to(path).as_posix()}/")
    return removed


def _remove_whole(directory: Path) -> bool:
    """Delete a directory whole. -> whether it is gone."""
    try:
        shutil.rmtree(directory)
    except OSError as error:
        print(f"  cannot remove {config.display_path(directory)}: {error}")
        return False
    return True


def our_skills(path) -> list:
    """The names of the directories under `path` that are ours, sorted.

    Nothing at `path`, or a file there, is no skills rather than an error.
    """
    try:
        children = sorted(Path(path).iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as error:
        raise ClientError(f"cannot read {path}: {error}") from error
    return [child.name for child in children if is_ours(child)]


def is_ours(directory) -> bool:
    """Whether `directory` is a skill of this family. Never raises.

    The name, the directory it is in and the name its `SKILL.md` gives itself
    all agree. A symlink is never ours: it may point into somebody's checkout,
    and what is ours gets written into and swept.
    """
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        return False
    try:
        text = (directory / ENTRY).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return _is_ours_by(directory.name, _name_of(text))


def _is_ours_by(directory_name: str, named) -> bool:
    """Whether a skill named `named` sits rightly in a directory of that name."""
    return named == directory_name and (
        named == FAMILY or named.startswith(FAMILY + "-"))


def _name_of(text: str):
    """The `name:` of a skill document's frontmatter, or None."""
    block = _FRONTMATTER.match(text)
    if block is None:
        return None
    found = _NAME_LINE.search(block.group(1))
    return None if found is None else found.group(1)


def tree_digest(directory) -> str:
    """sha256 hex over every file `tree_files` lists under `directory`.

    Each file goes in as `<skill>/<path inside it>\\0<sha256 hex of its
    bytes>\\n`, in path order, so an edited, added, removed or renamed file, or a
    skill added or withdrawn, changes the digest. The hub computes the
    manifest's `skill_digest` with this function over `skills/`, and `skill`
    over the installed set.
    """
    digest = hashlib.sha256()
    for name, path in tree_files(directory):
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{name}\0{content}\n".encode("utf-8"))
    return digest.hexdigest()


def tree_files(directory) -> list:
    """(`<skill>/<path>`, path) for every file `tree_digest` covers, sorted.

    Only the skills that are ours (`our_skills`): the directory of an installed
    set is the agent's own, with other skills in it, and the hub's `skills/`
    holds nothing else. Regular files only, never a symlink, nothing under a
    name that starts with `.` and nothing under `__pycache__`: macOS leaves
    `.DS_Store` in an installed directory, and the hub refuses to serve a hidden
    file in a skill (`onboarding.skill_bytes`); Python writes bytecode beside a
    module of a skill imported or compiled from the installed copy (`import
    pns_mcp`, `py_compile`), and the image never carries any (`.dockerignore`);
    a build kept beside a tool of the skill is hidden for the same reason
    (`pcl/.target`). Either would read as a stale skill on every machine that
    has one.
    """
    root = Path(directory)
    found = []
    for skill in our_skills(root):
        for path in (root / skill).rglob("*"):
            name = path.relative_to(root).as_posix()
            if (not path.is_file() or path.is_symlink()
                    or _left_out(name)):
                continue
            found.append((name, path))
    return sorted(found)


def _left_out(name: str) -> bool:
    """Whether a `/`-separated path is one the digest and the sweep leave alone."""
    return any(part.startswith(".") or part == "__pycache__"
               for part in name.split("/"))


def _path(args) -> Path:
    """The DIRECTORY the skills are in. `--path` first, then the usual place."""
    return Path(args.path or DEFAULT_PATH).expanduser()


def _served_digest(hub_url: str) -> str:
    """The digest of the skills the hub ships. NO TOKEN — `/start` is public."""
    digest = public_hub(hub_url).start().get(DIGEST_KEY)
    if not isinstance(digest, str) or not digest:
        raise HubError(
            f"{hub_url} answered the start manifest without `{DIGEST_KEY}`, "
            f"so this cannot say whether the installed copy is current.")
    return digest


def _moved(before, after) -> str:
    """What the directory WAS, said in the same breath as what it now is."""
    if before is None:
        return f"nothing installed -> digest {after[:SHOWN]}"
    if before == after:
        return f"digest {before[:SHOWN]}, unchanged"
    return f"digest {before[:SHOWN]} -> digest {after[:SHOWN]}"
