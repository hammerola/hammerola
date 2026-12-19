# Publishing: what a push makes, variants, versions, a failed build

Read when publishing goes past the plain cycle in `SKILL.md`: what exactly a push
builds, a variant, a version, a change made on the hub's page, a rejected push, a
build that failed.

## What a push publishes

`git push hammerola-<pid> main` makes a version exist: the hub builds the newest
pushed commit that touched the project's directory, names the revision by that
commit, keeps its log, moves `latest`, and the project gets its card. A commit
of exactly the tree your last `build` of that branch published is not built
again: that build becomes the revision, its log included (not when the `build`
was `--force` and the push is not). A commit that touched only another
directory of the repository builds nothing.
A person with no account on the project opens a revision's URL only while Guest
view is on in the project's Access window; otherwise it says "not found".

It pushes the local branch `main` from any worktree: there is no need to switch
to it. `main` is the project's default variant, and its addresses are the
project's own.

## Variants

**A variant of the project is a git branch** — a ceiling and a wall version of
one case. Each has its own history, `latest`, draft and documents; the page
switches between them by the project's title.

* Make one with `git switch -c <name>`, label it with `"variant": "Ceiling
  case"` in its `project.json` (without the key the switcher shows the branch
  name), publish it with `git push hammerola-<pid> <name>`. Its `latest` is
  `/project/<pid>/v/<name>/latest/`.
* A pushed branch is a variant, visible to everyone who can see the project,
  until it is deleted. **Never push a working branch that is not a variant.**
* `git push --delete hammerola-<pid> <name>` removes the variant: its draft and
  every revision no other variant has, whose links stop resolving. Only on
  the owner's word for that variant. `main` cannot be removed this way;
  `hammerola rm` removes the whole project.
* `build` writes the draft of the branch checked out, from a worktree too:
  `/project/<pid>/v/<branch>/dev/`, the address it prints, and `/dev/` is
  `main`'s alone. A branch name is letters, digits, `-` and `_` — no `/`: the
  hub refuses `feat/x`, its draft included, and `build` refuses a detached HEAD.
* A change every variant needs (the board, a datasheet, the shared case code)
  goes into each branch: `git merge` or `git cherry-pick`.

## A change made on the hub's page

**A change made on the hub's page comes back as a commit.** Renaming the
project, a variant, a view or a document there makes the hub commit the new
name into `project.json` on that branch: `title`, `variant`, a document's
`title`, or `"views": {"<view id>": "<name>"}`, which names a view in place of
the name `model.py` gives it. The Files window commits files the same way:
what it writes, deletes or moves, in one commit by `hammerola hub`, once the
build of that commit has passed. The hub's branch is then ahead of yours:
`build` fast-forwards it first and stops when the two have diverged, and
before `git push` run `git pull --no-rebase hammerola-<pid> <branch>`.

## Versions

**A revision's version is what `version.py` returns.** A project may keep
`version.py` beside `project.json` with `version()` returning a string; every
build runs it in the build process, with the project directory as the working
directory, and the result becomes the revision's version. The revision where
the version changes is a tag, and "Tags only" in the revision picker lists
the tags alone. Read the version where the project already keeps it, so nobody
has to remember to set it — a Wiren Board `ChangeLog`, for instance:

```python
import re

def version():
    text = open("ChangeLog", encoding="utf-8").read()
    return re.search(r"^\s*\*\s*version:\s*(\S+)", text, re.M).group(1)
```

The file it reads must be inside the project directory: the build sees nothing
else. An exception in `version()`, or anything but a string, fails the build.

## A rejected push

**Rejected without the hook refusing** (`! [remote rejected]`, or `rejected
(fetch first)`): somebody published in between. `git pull --no-rebase
hammerola-<pid> main`, then push again. The flag is required: a bare `git pull`
on diverged branches refuses, and `--rebase` gives your commit a new sha, so its
published build drops out of the history and is built again. A push that broke
off and was then rejected on retry: first `git ls-remote hammerola-<pid> main`
— if your commit is there, the version is published.

## Another directory

**`-C DIR` (`--directory`) goes BEFORE the verb** —
`hammerola -C ../bracket build` — and is exit 2 after it; the verb then runs as
if started in that directory.

## When a build fails

The log `build` and `git push` print is the whole account; `SKILL.md` says to
read it from the top.

```sh
hammerola log            # the newest revision's log
hammerola log <revision> # that one
hammerola log dev        # the last build's, committed or not
hammerola status         # latest, whether dev is occupied, the revisions (-n/--limit)
```

**Never rebuild to read a log you already have**: `log dev` serves it, its
header naming the push, and jobs are kept forever.

* `build failed: ...` — your model or a gate said no; what it names is in `model.py`.
* a traceback — `model.py` raised; the bottom frame is yours.
* `timeout` / `cpu_exhausted` — past a ceiling; usually a boolean out of hand.
* a refusal with no log — the push itself was refused before any build: a
  branch other than `main`, a forced push, no `project.json` with this id, a
  symlink (rule 1).

**When what is wrong is your own `checks()`, `--force` publishes anyway.** It
skips `checks()` and nothing else: every gate of the hub still refuses. The log
says `checks: not run`, and the metrics record the count as unknown, not zero.
Use it for a check that is wrong, slow or asserting a known falsehood — never
to get past a right one.
