"""`hammerola skill` and `skill update` — the verb that tells stale instructions.

The hub serves a SET of skills, one directory each, and the client keeps them
side by side in the directory Claude Code reads skills from, among skills that
are somebody else's. What is worth pinning here, in the order it would hurt to
get wrong:

  * that nothing which is not ours is ever written, digested or removed — the
    directory the skills sit in is the agent's own, and a `hammerola-kicad` or
    a symlink there may be somebody's;
  * the COMPARISON, because a wrong answer to it is silent in both directions —
    "up to date" about a stale file teaches yesterday for another month, and
    "out of date" about a current one sends somebody to overwrite what they
    have. Neither fails anything anywhere else;
  * that a refusal is complete BEFORE the first write: this verb also removes,
    so one that failed halfway would take a working skill away;
  * that `update` writes where it was told, in BOTH argument orders. The flag
    sits on two parsers and argparse quietly prefers the inner one's default,
    which would put somebody's file in a place they did not name.

Nothing here touches the developer's `~/.claude`, held that way twice over.
Nearly every test passes `--path` into `tmp_path`, because the default is a real
directory on the machine running the suite. But a flag is discipline, so this
directory's conftest also substitutes HOME — and the one test below that runs
the default path on purpose is what proves the substitution is doing its job.

The hub is the REAL one over a real socket, like the rest of this directory —
the two halves of this contract are a route and a client.
"""

import io
import shutil
import tarfile
from pathlib import Path

import pytest
from harness import TOKEN, is_skill_document, one_text, skill_files

from src import onboarding
from hammerola import config, skill, sources
from hammerola import hub as hub_module
from hammerola.cli import main


@pytest.fixture
def installed(tmp_path):
    """The DIRECTORY these tests pretend the agent's skills live in. NEVER `~/.claude`.

    Not created, because that is the state a fresh machine is in and `update`
    has to make it.
    """
    return tmp_path / "skills"


def document(name: str) -> str:
    """The entry document of a skill called `name`."""
    return f"---\nname: {name}\ndescription: x\n---\n\nbody\n"


def plant(installed: Path, name: str, text=None, **others) -> Path:
    """A skill directory under `installed`: its entry document, plus what else lies there."""
    directory = installed / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / skill.ENTRY).write_text(
        document(name) if text is None else text, encoding="utf-8")
    for member, body in others.items():
        path = directory.joinpath(*member.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return directory


def on_disk(directory: Path) -> dict:
    """`{path: text}` of every document under `directory`, hidden ones too.

    The binaries in a skill's `bin/` are not documents and are left out."""
    return {name: path.read_text(encoding="utf-8")
            for path in directory.rglob("*") if path.is_file()
            for name in [path.relative_to(directory).as_posix()]
            if is_skill_document(name)}


def archive(files: dict) -> bytes:
    """`{member: text}` as the .tar.gz a hub would serve, for a doctored one."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return raw.getvalue()


@pytest.fixture
def configured(hub, monkeypatch):
    """A machine that knows where its hub is — and holds no token.

    The conftest here has already taken `EDIT_TOKEN` out of the environment, so
    every test in this file also states, by passing, that these two commands
    need no secret: `/start` and the file it names are public on purpose.
    """
    monkeypatch.setenv("HUB_URL", hub.url)
    return hub


def stated() -> str:
    """The digest the hub states, as `skill` prints it."""
    return onboarding.skill_digest()[:skill.SHOWN]


def test_the_default_path_is_the_one_the_skills_tell_a_reader_to_write():
    """TWO PLACES SPELL THAT PATH and they have to be the same characters: the
    directory the skills' own text names, and the default this command writes.
    If they drift, `hammerola skill` reports on a directory nobody installed
    while the real one goes stale beside it."""
    assert skill.DEFAULT_PATH == "~/.claude/skills"
    assert skill.DEFAULT_PATH + "/" in one_text(skill_files())


# -- what `hammerola skill` says ---------------------------------------------
def test_skills_that_are_not_installed_are_reported_and_are_not_a_failure(
        configured, installed, capsys):
    """The state every machine starts in. It says where they would go, so the
    answer is actionable rather than merely true."""
    plant(installed, "konnect")

    assert main(["skill", "--path", str(installed)]) == 0

    out = capsys.readouterr().out
    assert "not installed" in out
    assert config.display_path(installed) in out
    assert "hammerola skill update" in out
    assert not (installed / "hammerola").exists(), "a question made a directory"


def test_the_hubs_files_are_up_to_date_and_any_other_file_is_not(
        configured, installed, capsys):
    """The digest covers every file of every skill of ours, and nothing else.

    A `.DS_Store` Finder drops into a skill, the `__pycache__` Python writes
    beside a script imported from it, and another skill beside ours must not
    read as a change, or every such machine would be told to update forever; an
    edited reference must, since that is the change the digest exists to carry
    to a laptop.
    """
    shutil.copytree(onboarding.SKILLS_DIR, installed)
    plant(installed, "konnect", **{"references/wiring.md": "theirs\n"})
    (installed / "hammerola" / ".DS_Store").write_bytes(b"\x00")
    bytecode = installed / "hammerola" / "scripts" / "__pycache__"
    bytecode.mkdir(parents=True, exist_ok=True)
    (bytecode / "instructions.cpython-315.pyc").write_bytes(b"\x00")

    assert main(["skill", "--path", str(installed)]) == 0

    out = capsys.readouterr().out
    assert "up to date" in out
    assert f"digest {stated()} installed" in out
    assert "hammerola skill update" not in out, (
        "a current copy was told to update itself")

    reference = installed / "hammerola" / "references" / "brief.md"
    reference.write_bytes(reference.read_bytes() + b"a local edit\n")
    assert main(["skill", "--path", str(installed)]) == 0
    assert "out of date" in capsys.readouterr().out


def test_an_older_copy_is_told_exactly_what_to_run(configured, installed,
                                                   capsys):
    """The point of the whole verb: the one line somebody acts on."""
    plant(installed, "hammerola")

    assert main(["skill", "--path", str(installed)]) == 0

    out = capsys.readouterr().out
    assert "out of date" in out
    assert "hammerola skill update" in out
    assert f"digest {skill.tree_digest(installed)[:skill.SHOWN]} installed" \
        in out
    assert f"digest {stated()} served" in out


def test_a_hub_that_cannot_be_reached_still_says_what_is_installed(
        monkeypatch, installed, capsys):
    """WHY THE LOCAL LINE IS PRINTED FIRST. Half the answer needs no hub, and a
    machine on a train gets that half — the refusal lands under it rather than
    instead of it."""
    monkeypatch.setenv("HUB_URL", "http://127.0.0.1:1")
    plant(installed, "hammerola")

    assert main(["skill", "--path", str(installed)]) == 1

    captured = capsys.readouterr()
    assert f"{skill.tree_digest(installed)[:skill.SHOWN]} installed" \
        in captured.out
    assert "cannot reach" in captured.err


def test_skill_asks_through_a_password_proxy(password_proxy, installed,
                                             monkeypatch, capsys):
    """`/start` is public to the hub and not to a password proxy in front of
    it: the right `HUB_BASIC_AUTH` gets the answer, and a wrong one is named
    as the proxy's refusal rather than as a hub without the route."""
    monkeypatch.setenv("HUB_URL", password_proxy.url)
    monkeypatch.setenv("HUB_BASIC_AUTH", password_proxy.basic_auth)
    assert main(["skill", "--path", str(installed)]) == 0

    monkeypatch.setenv("HUB_BASIC_AUTH", "zlo:not-the-password")
    assert main(["skill", "--path", str(installed)]) == 1
    assert hub_module.PROXY_REFUSED in capsys.readouterr().err


def test_the_report_does_not_recommend_an_update_that_would_refuse(
        configured, installed, capsys):
    """`--path` at one skill's own directory is answered with the reason `skill
    update` would refuse with, instead of "out of date" and a command that
    fails."""
    directory = plant(installed, "hammerola")

    assert main(["skill", "--path", str(directory)]) == 0

    out = capsys.readouterr().out
    assert "will not write here" in out
    assert f"try `--path {config.display_path(installed)}`" in out
    assert "writes the hub's copy over it" not in out


# -- what `hammerola skill update` does --------------------------------------
def test_update_writes_the_three_skills_and_makes_the_directory_for_them(
        configured, installed, capsys):
    """Every document of every skill, under the paths the entry ones point at.

    The references are what each entry document SENDS A READER TO, so a copy
    that arrived without them is an install whose own links lead nowhere. An
    EMPTY directory of a skill's name is no obstacle: it is what a failed
    earlier install leaves.
    """
    (installed / "hammerola-kicad").mkdir(parents=True)

    assert main(["skill", "update", "--path", str(installed)]) == 0

    assert sorted(path.name for path in installed.iterdir()) == [
        "hammerola", "hammerola-kicad", "hammerola-scan"]
    assert on_disk(installed) == skill_files()
    assert skill.tree_digest(installed) == onboarding.skill_digest()
    out = capsys.readouterr().out
    assert config.display_path(installed) in out
    assert f"nothing installed -> digest {stated()}" in out


def test_update_from_the_old_single_directory_moves_what_moved_out(
        configured, installed, capsys):
    """THE UPGRADE EVERY EXISTING MACHINE MAKES: one `hammerola/` holding what
    now lives in the two new skills.

    What the archive no longer puts in `hammerola/` goes, so the board
    references and the scan tools are not read from two places. A directory the
    archive writes nothing under any more (`pcl/`) goes whole, its hidden build
    output with it: that is a stale binary of a tool that lives elsewhere now.
    Where the archive still writes, the bytecode of a script stays.
    """
    old = plant(installed, "hammerola", **{
        "references/kicad.md": "board rules\n",
        "references/brief.md": "an older brief\n",
        "scripts/bq.py": "board query\n",
        "scripts/__pycache__/bq.pyc": "bytecode\n",
        "pcl/Cargo.toml": "scan tool\n",
        "pcl/.target/release/pcl": "a build\n"})

    assert main(["skill", "update", "--path", str(installed)]) == 0

    for gone in ("references/kicad.md", "scripts/bq.py", "pcl"):
        assert not (old / gone).exists(), gone
    assert (old / "scripts" / "__pycache__" / "bq.pyc").is_file()
    assert (old / "references" / "brief.md").read_text(encoding="utf-8") == (
        onboarding.SKILLS_DIR / "hammerola" / "references" / "brief.md"
    ).read_text(encoding="utf-8")
    assert (installed / "hammerola-kicad" / "scripts" / "bq.py").is_file()
    assert skill.tree_digest(installed) == onboarding.skill_digest()
    out = capsys.readouterr().out
    assert "hammerola/references/kicad.md" in out
    assert "hammerola/scripts/bq.py" in out
    assert "hammerola/pcl/" in out


def test_an_update_keeps_the_build_a_skill_still_ships_the_tool_for(
        configured, installed):
    """`hammerola-scan/pcl/.target` is the owner's cargo build of a tool the
    archive still writes into `pcl/`, and it takes minutes to make."""
    build = plant(installed, "hammerola-scan", **{
        "pcl/.target/release/pcl": "a build\n"}) / "pcl" / ".target"

    assert main(["skill", "update", "--path", str(installed)]) == 0

    assert (build / "release" / "pcl").read_text(encoding="utf-8") == "a build\n"
    assert (installed / "hammerola-scan" / "pcl").is_dir()
    assert skill.tree_digest(installed) == onboarding.skill_digest()


def test_update_removes_a_skill_the_hub_withdrew_and_nothing_else(
        configured, installed, capsys):
    """A directory of ours the archive no longer carries goes whole, hidden
    files included; everything beside it is left exactly as it was.

    "Ours" is the name AND the directory it is in: a `hammerola-y` whose entry
    document names another skill is somebody's, whatever it is called.
    """
    plant(installed, "hammerola-x", **{"references/old.md": "old\n",
                                       "pcl/.target/build": "a build\n"})
    plant(installed, "hammerola-y", document("something-else"))
    plant(installed, "konnect", **{"references/wiring.md": "theirs\n"})
    (installed / "notes.txt").write_text("mine\n", encoding="utf-8")
    kept = on_disk(installed / "konnect"), on_disk(installed / "hammerola-y")

    assert main(["skill", "update", "--path", str(installed)]) == 0

    assert not (installed / "hammerola-x").exists()
    assert "hammerola-x/" in capsys.readouterr().out
    assert (on_disk(installed / "konnect"),
            on_disk(installed / "hammerola-y")) == kept
    assert (installed / "notes.txt").read_text(encoding="utf-8") == "mine\n"
    assert skill.tree_digest(installed) == onboarding.skill_digest()


def test_update_over_a_foreign_directory_of_a_skills_name_refuses_everything(
        configured, installed, capsys):
    """`hammerola-kicad/` holding somebody's `SKILL.md` stops the whole update.

    Writing there gains nothing AND would make the directory look like ours to
    the next run, which would then sweep their files — so the refusal is what
    keeps the second run out, and the second run is asserted rather than
    assumed. Nothing else is written either: the ours-already `hammerola/`
    keeps its old file, because a half-done update is the worse accident.
    """
    theirs = document("konnect")
    plant(installed, "hammerola-kicad", theirs, **{"wiring.md": "theirs\n"})
    plant(installed, "hammerola", **{"references/mine.md": "kept\n"})
    before = on_disk(installed)

    for run in ("first", "second"):
        assert main(["skill", "update", "--path", str(installed)]) == 1, \
            f"the {run} run did not refuse"
        error = capsys.readouterr().err
        assert "hammerola-kicad" in error and "Nothing was written." in error
        assert on_disk(installed) == before
        assert not (installed / "hammerola-scan").exists()


def test_update_over_a_directory_that_is_not_a_skill_lists_what_it_found(
        configured, installed, capsys):
    """Somebody's folder of the same name is refused BEFORE the first write.

    The refusal LISTS what it found, because the surprising case is one `ls`
    shows as empty — a `.DS_Store` Finder left.
    """
    folder = installed / "hammerola-scan"
    folder.mkdir(parents=True)
    (folder / ".DS_Store").write_bytes(b"\x00")
    (folder / "notes.txt").write_text("somebody's\n", encoding="utf-8")

    assert main(["skill", "update", "--path", str(installed)]) == 1

    error = capsys.readouterr().err
    assert ".DS_Store" in error and "notes.txt" in error
    assert "holds no SKILL.md" in error and "does not name" not in error
    assert (folder / "notes.txt").exists()
    assert not (installed / "hammerola").exists()


def test_update_never_writes_through_a_symlink(configured, installed, capsys):
    """`~/.claude/skills/hammerola` may be a link into a checkout of the skill.

    It is refused, not followed: writing through it would overwrite the
    owner's working copy and the sweep would delete what is not in the archive.
    """
    checkout = plant(installed.parent / "checkout", "hammerola",
                     **{"references/mine.md": "a work in progress\n"})
    installed.mkdir()
    (installed / "hammerola").symlink_to(checkout)
    before = on_disk(checkout)

    assert main(["skill", "update", "--path", str(installed)]) == 1

    error = capsys.readouterr().err
    assert "is a symlink" in error and "not what it points at" in error
    assert "does not name" not in error
    assert on_disk(checkout) == before
    assert not (installed / "hammerola-kicad").exists()


def test_update_over_a_file_of_a_skills_name_says_it_is_a_file(
        configured, installed, capsys):
    installed.mkdir()
    (installed / "hammerola-scan").write_text("mine\n", encoding="utf-8")

    assert main(["skill", "update", "--path", str(installed)]) == 1

    error = capsys.readouterr().err
    assert "is a file" in error and "does not name" not in error
    assert (installed / "hammerola-scan").read_text(encoding="utf-8") == "mine\n"
    assert not (installed / "hammerola").exists()


def test_the_report_does_not_recommend_an_update_the_places_would_refuse(
        configured, installed, capsys):
    """`skill` runs the place check `skill update` runs, over the skills the
    hub serves, before it recommends anything: a link where one of them goes,
    and somebody's non-empty directory of a skill's name, are each answered
    with the reason instead of "installs them" or "writes the hub's copy"."""
    installed.mkdir()
    (installed / "hammerola").symlink_to(installed.parent)
    assert main(["skill", "--path", str(installed)]) == 0
    out = capsys.readouterr().out
    assert "will not write here" in out and "is a symlink" in out
    assert "installs them" not in out
    (installed / "hammerola").unlink()

    plant(installed, "hammerola")
    plant(installed, "hammerola-kicad", document("konnect"),
          **{"wiring.md": "theirs\n"})
    assert main(["skill", "--path", str(installed)]) == 0
    out = capsys.readouterr().out
    assert "will not write here" in out and "hammerola-kicad" in out
    assert "writes the hub's copy" not in out


def test_path_at_one_skills_directory_is_refused_with_its_parent_named(
        configured, installed, capsys):
    """`--path ~/.claude/skills/hammerola` is what the single-directory install
    taught. Taken as given it would put the skills inside a skill, where
    nothing reads them, and the run after it would find them there."""
    directory = plant(installed, "hammerola")
    before = on_disk(installed)

    assert main(["skill", "update", "--path", str(directory)]) == 1

    error = capsys.readouterr().err
    assert f"try `--path {config.display_path(installed)}`" in error
    assert error.rstrip().endswith("Nothing was written.")
    assert on_disk(installed) == before


def test_update_over_a_current_set_says_it_was_unchanged(configured,
                                                         installed, capsys):
    """It writes anyway — the verb is "make this the hub's copy", not "apply a
    difference" — and the output says the digest did not move, so a re-run
    does not read like it fixed something."""
    shutil.copytree(onboarding.SKILLS_DIR, installed)

    assert main(["skill", "update", "--path", str(installed)]) == 0

    assert on_disk(installed) == skill_files()
    assert f"digest {stated()}, unchanged" in capsys.readouterr().out


def test_update_with_no_path_writes_where_the_default_points(configured,
                                                             tmp_path, capsys):
    """THE ONE TEST THAT LETS THE DEFAULT RUN, and it is two things at once.

    It covers the branch every other test here steps around: `_path` falls back
    to `DEFAULT_PATH` and expands the `~`, and with a flag always present that
    line was never executed by anything.

    And it is the standing proof that the home substitution in this directory's
    conftest works. Without it this call would write over the instructions of
    whoever is running the suite — quietly, with a green run — which is exactly
    the accident a forgotten `--path` in some future test would cause.
    """
    home = Path.home()
    assert home.is_relative_to(tmp_path), (
        "HOME is not the one this directory's conftest substitutes, so "
        "`skill update` is about to write over a real ~/.claude")

    assert main(["skill", "update"]) == 0

    written = Path(skill.DEFAULT_PATH).expanduser()
    # Spelled out as well as expanded, so a DEFAULT_PATH that moved somewhere
    # else under the same home would still be caught here.
    assert written == home / ".claude" / "skills"
    assert skill.tree_digest(written) == onboarding.skill_digest()
    assert (written / "hammerola" / skill.ENTRY).is_file()
    assert config.display_path(written) in capsys.readouterr().out


@pytest.mark.parametrize("argv", [
    ["skill", "update", "--path", "{path}"],
    ["skill", "--path", "{path}", "update"],
])
def test_the_path_is_honoured_whichever_side_of_the_subcommand_it_is_on(
        configured, installed, argv):
    """ARGPARSE COPIES A SUBPARSER'S DEFAULTS OVER THE PARENT'S VALUES, so the
    second form quietly wrote to `~/.claude` while accepting the flag. The fix
    is `default=argparse.SUPPRESS` on the inner one (`cli.build_parser`), and
    this is what holds it: the failure has no other symptom, since the
    directory it lands in is a real one on the machine running the suite."""
    assert main([part.format(path=installed) for part in argv]) == 0
    assert (installed / "hammerola" / skill.ENTRY).is_file()


@pytest.mark.parametrize("served,said", [
    (b"<html>hello\n", "not a readable .tar.gz"),
    (lambda: archive({"SKILL.md": document("hammerola")}),
     "outside any skill directory"),
    (lambda: archive({"hammerola/references/brief.md": "a rule\n"}),
     "no hammerola/SKILL.md"),
    (lambda: archive({"hammerola/SKILL.md": document("konnect")}),
     "names `konnect` in hammerola/SKILL.md"),
    (lambda: archive({"konnect/SKILL.md": document("konnect")}),
     "names `konnect` in konnect/SKILL.md"),
    (lambda: archive({"hammerola/SKILL.md": document("hammerola"),
                      "hammerola-kicad/SKILL.md": document("hammerola")}),
     "names `hammerola` in hammerola-kicad/SKILL.md"),
])
def test_update_refuses_what_is_not_a_set_of_our_skills(
        served, said, configured, installed, monkeypatch, capsys):
    """CHECKED BEFORE ANYTHING IS WRITTEN. Any of these would otherwise land on
    disk AS the agent's instructions, or as directories the next run could not
    tell from somebody else's.

    That nothing was written is the whole claim, and what was there before is
    still there, untouched: this verb also REMOVES, so a refusal that pruned
    first would take a working skill away and put nothing in its place.

    Only the ARCHIVE route is doctored: the manifest still answers, so what is
    under test is the client's reading of what came back rather than a hub that
    is down.
    """
    monkeypatch.setattr(onboarding, "skill_bytes",
                        served if callable(served) else lambda: served)
    assert configured.get("/start").status_code == 200, (
        "the premise is gone: the manifest went down with the archive, so this "
        "no longer reaches the client's reading of the archive")
    plant(installed, "hammerola", **{"references/mine.md": "kept\n"})
    before = on_disk(installed)

    assert main(["skill", "update", "--path", str(installed)]) == 1

    error = capsys.readouterr().err
    assert said in error
    assert not callable(served) or "Nothing was written." in error
    assert on_disk(installed) == before


def test_neither_verb_presents_a_secret(configured, installed, monkeypatch):
    """NO TOKEN GOES OUT, which is what lets the reader of the instructions
    fetch them before anybody has handed them the hub's password.

    Asserted on the token the commands construct their `Hub` with, and not by
    watching the hub answer: `/start` and the file it names are public, so a
    request carrying a secret would be answered exactly the same way and the
    experiment would prove nothing. A wrong value is put in the environment so
    that "never read" is what passes rather than "there was nothing to read".

    Watched where the handle is BUILT, which is `sources.public_hub` — both
    verbs reach it through that one factory, and a token creeping into it would
    be a secret presented by `create` and `update` as well.
    """
    presented = []
    real = sources.Hub

    class Watched(real):
        def __init__(self, url, token, **kw):
            presented.append(token)
            super().__init__(url, token, **kw)

    monkeypatch.setattr(sources, "Hub", Watched)
    monkeypatch.setenv("EDIT_TOKEN", "not-" + TOKEN)

    assert main(["skill", "update", "--path", str(installed)]) == 0
    assert main(["skill", "--path", str(installed)]) == 0
    assert presented == ["", ""]
