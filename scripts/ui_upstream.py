#!/usr/bin/env python3
"""Keep our own screens (frontend/src/v2) in step with upstream's frontend. See docs/our-screens.md.

    uv run python scripts/ui_upstream.py check                    # part of check.sh static
    uv run python scripts/ui_upstream.py carry [--ref origin/main] # after merging upstream

Upstream's files stay as upstream has them, so a pull merges cleanly. Our app uses most of them
directly. Those we need to look different are copied to an `adapted` folder, at the same path.
frontend/src/v2/upstream.json records:

- pulled: the upstream commit our tree and our copies hold;
- reviewed: the upstream commit up to which every change was decided;
- stands_for: each of our own screens, and the upstream files it stands in for;
- decisions: by commit id, {"decision": "carried|not_needed|waiting", "reason": "..."}, where waiting
  is a visual change the user has yet to choose;
- changed: the upstream files we still change, with the number of lines, which may only go down.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORD = Path("frontend/src/v2/upstream.json")
SRC = "frontend/src/"
E2E = "frontend/e2e/"
# Where our copies of the files under each folder are.
COPIES = {SRC: "frontend/src/v2/adapted/", E2E: "frontend/e2e/v2/adapted/"}
OURS = ("frontend/src/v2/", "frontend/e2e/v2/", "frontend/vitest.adapted.config.ts")
# Our browser tests use these in place of upstream's.
OUR_FIXTURES = {f"{E2E}{name}": f"{E2E}v2/{name}" for name in ("fixtures", "uiChecks")}
# Written by a command, so its lines say nothing about how much we change.
GENERATED = "frontend/src/api/schema.d.ts"
ORIGINAL_APP = f"{SRC}App.tsx"
OUR_APP = "frontend/src/v2/adapted/App.tsx"
DECISIONS = ("carried", "not_needed", "waiting")

_RELATIVE = re.compile(r"""(["'])(\.\.?/[^"'\n]*)\1""")
_ERASED = re.compile(
    r"""\b(?:import|export)\s+(?:type\s[^;"']*?|\{(?:\s*type\s+[^,}]+,?)+\s*\}\s*)from\s*["'][^"']+["']"""
)
_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)["'](\.[^"']+)["']""")


@dataclass(frozen=True)
class Commit:
    id: str
    title: str
    files: tuple[str, ...]


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def _git_ok(root: Path, *args: str) -> bool:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=False).returncode == 0


def _is_test(path: str) -> bool:
    return path.startswith(E2E) or ".test." in path or path.startswith(f"{SRC}test/")


def commits_between(root: Path, old: str, new: str) -> list[Commit]:
    """Upstream's commits after `old` up to `new` that touch the frontend, oldest first."""
    out = _git(
        root, "log", "--reverse", "--no-merges", "--no-renames", "--name-only",
        "--format=%x00%H%x09%s", f"{old}..{new}", "--", "frontend",
    )
    found = []
    for block in out.split("\0")[1:]:
        head, *files = [line for line in block.splitlines() if line]
        commit_id, title = head.split("\t", 1)
        found.append(Commit(commit_id, title, tuple(files)))
    return found


def copies(root: Path) -> dict[str, str]:
    """Upstream's path of each file we have a copy of, and the path of our copy."""
    return {
        theirs + str(path.relative_to(root / ours)): str(path.relative_to(root))
        for theirs, ours in COPIES.items()
        for path in sorted((root / ours).rglob("*"))
        if path.is_file()
    }


def relocate(text: str, path: str, copied: dict[str, str]) -> str:
    """Upstream's `path` as it reads in our copies' folder: its imports lead to the same files, or
    to our copies of them."""
    here = os.path.dirname(copied[path])

    def moved(match: re.Match[str]) -> str:
        quote, name = match.groups()
        target = os.path.normpath(os.path.join(os.path.dirname(path), name))
        target = OUR_FIXTURES.get(target, target)
        for ending in ("", ".ts", ".tsx"):
            if target + ending in copied:
                target = copied[target + ending].removesuffix(ending) if ending else copied[target]
                break
        new = os.path.relpath(target, here)
        return f"{quote}{new if new.startswith('.') else './' + new}{quote}"

    return _RELATIVE.sub(moved, text)


def _show(root: Path, commit: str, path: str) -> str | None:
    done = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=root, capture_output=True, check=False)
    return done.stdout.decode("utf-8") if done.returncode == 0 else None


def carry(root: Path, record: dict, ref: str) -> int:
    """Merge upstream's changes since `pulled` into our copies, and record the new commit."""
    old, new = record["pulled"], _git(root, "rev-parse", f"{ref}^{{commit}}").strip()
    merged = [head for head in ("HEAD", "MERGE_HEAD") if _git_ok(root, "merge-base", "--is-ancestor", new, head)]
    if not merged:
        print(f"ERROR: {ref} isn't in this branch yet; merge it first", file=sys.stderr)
        return 1
    copied = copies(root)
    conflicts = 0
    for path, ours in copied.items():
        before, after = _show(root, old, path), _show(root, new, path)
        if before == after:
            continue
        if before is None or after is None:
            print(f"  {ours}: upstream {'added' if before is None else 'removed'} {path}; settle it by hand")
            conflicts += 1
            continue
        with tempfile.TemporaryDirectory() as folder:
            names = []
            for name, text in (("before", before), ("after", after)):
                names.append(str(Path(folder, name)))
                Path(names[-1]).write_text(relocate(text, path, copied), encoding="utf-8")
            done = subprocess.run(
                ["git", "merge-file", "-L", "ours", "-L", "before", "-L", "upstream", ours, *names],
                cwd=root, capture_output=True, text=True, check=False,
            )
        if done.returncode < 0 or done.returncode > 127:
            raise SystemExit(f"git merge-file {ours} failed: {done.stderr.strip()}")
        conflicts += done.returncode
        print(f"  {ours}: {f'{done.returncode} conflict(s) to settle' if done.returncode else 'merged'}")
    known = {c.id for c in commits_between(root, record["reviewed"], old)}
    if known <= set(record["decisions"]) and old != new:
        # All decided, so only what still waits for the user is kept.
        record["reviewed"] = old
        record["decisions"] = {
            key: entry for key, entry in record["decisions"].items() if entry["decision"] == "waiting"
        }
    record["pulled"] = new
    (root / RECORD).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Our copies now hold upstream {new[:10]}. Next: run the check and record a decision for each change.")
    return 1 if conflicts else 0


def _imports(root: Path, path: str) -> set[str]:
    """The files `path` brings with it when it runs; an import of types alone brings none."""
    text = _ERASED.sub("", (root / path).read_text(encoding="utf-8"))
    found = set()
    for name in _IMPORT.findall(text):
        base = os.path.normpath(os.path.join(os.path.dirname(path), name))
        for ending in ("", ".ts", ".tsx", "/index.ts", "/index.tsx"):
            if (root / (base + ending)).is_file():
                found.add(base + ending)
                break
    return found


def used_by(root: Path, entry: str) -> set[str]:
    """Every file under src/ that `entry` uses, itself included."""
    seen, queue = {entry}, [entry]
    while queue:
        path = queue.pop()
        if not path.endswith((".ts", ".tsx")):
            continue
        new = _imports(root, path) - seen
        seen |= new
        queue.extend(new)
    return seen


def unpaired(root: Path, record: dict, ours: set[str]) -> list[str]:
    """Upstream's files that our app neither uses nor has an answer to, such as a new page."""
    paired = {SRC + name for names in record["stands_for"].values() for name in names} | set(copies(root))
    return sorted(used_by(root, ORIGINAL_APP) - ours - paired)


def pairing_problems(root: Path, record: dict, ours: set[str]) -> list[str]:
    problems = [
        f"{path}: upstream's app uses it and ours doesn't. Use it in our app, or list it under stands_for"
        for path in unpaired(root, record, ours)
    ]
    for screen, names in record["stands_for"].items():
        problems += [
            f"stands_for names {name}, which isn't there"
            for name in (screen, *names)
            if not (root / SRC / name).is_file()
        ]
        problems += [f"stands_for names {n}, but our app uses it itself" for n in names if SRC + n in ours]
    for path in copies(root).values():
        if "\n<<<<<<< " in "\n" + (root / path).read_text(encoding="utf-8"):
            problems.append(f"{path}: a conflict isn't settled")
    return problems


def changed_lines(root: Path, pulled: str) -> dict[str, int]:
    """Upstream's frontend files that differ from `pulled`, with the lines added and removed."""
    out = _git(root, "diff", "--numstat", "--no-renames", "--diff-filter=MDT", pulled, "--", "frontend")
    rows = (line.split("\t") for line in out.splitlines())
    return {path: int(a) + int(b) if a != "-" else 1 for a, b, path in rows if path != GENERATED}


def change_problems(root: Path, record: dict) -> list[str]:
    found, allowed = changed_lines(root, record["pulled"]), record["changed"]
    problems = []
    for path in sorted(found.keys() | allowed.keys()):
        now, limit = found.get(path, 0), allowed.get(path, 0)
        if now > limit:
            problems.append(
                f"{path}: {now} lines differ from upstream's, {limit} allowed. Make the change in "
                "frontend/src/v2, or in a copy there. If you have just merged upstream, run `carry`"
            )
        elif now < limit:
            problems.append(f"{path}: {now} lines differ from upstream's now; lower the {limit} in {RECORD}")
    added = _git(root, "diff", "--name-only", "--no-renames", "--diff-filter=A", record["pulled"], "--", "frontend")
    new = _git(root, "ls-files", "--others", "--exclude-standard", "--", "frontend")
    problems += [
        f"{path}: a new file of ours belongs in frontend/src/v2 or frontend/e2e/v2"
        for path in sorted({*added.splitlines(), *new.splitlines()})
        if not path.startswith(OURS)
    ]
    total, least = sum(allowed.values()), sum(allowed.values())
    for commit in _git(root, "log", "--format=%H", "--", str(RECORD)).split():
        old = json.loads(_show(root, commit, str(RECORD)) or "{}")
        if "changed" in old:
            least = min(least, sum(old["changed"].values()))
    if total > least:
        problems.append(f"{RECORD}: {total} changed lines allowed, but it was {least} before and may only go down")
    return problems


def decision_problems(root: Path, record: dict, ours: set[str]) -> list[str]:
    """Print upstream's commits since `reviewed`, and say which still need a decision."""
    copied = copies(root)
    beside = {SRC + name: screen for screen, names in record["stands_for"].items() for name in names}
    commits = commits_between(root, record["reviewed"], record["pulled"])
    problems = []
    print(f"{len(commits)} upstream frontend commits after {record['reviewed'][:10]}, up to {record['pulled'][:10]}")
    for commit in commits:
        places = set()
        for path in commit.files:
            if path in copied:
                places.add(copied[path])
            elif not _is_test(path) and path in beside:
                places.add(SRC + beside[path])
            elif not _is_test(path) and path.startswith(SRC) and path not in ours and not (root / path).is_file():
                places.add(f"{path} (removed)")
        # A commit that only changes tests changes nothing on screen.
        needs = places and not all(_is_test(path) for path in commit.files)
        entry = record["decisions"].get(commit.id)
        state = f"{entry.get('decision')}: {entry.get('reason')}" if entry else (
            "NEEDS A DECISION" if needs else "arrives by itself"
        )
        print(f"  {commit.id[:10]} {commit.title}\n    {state}")
        if needs and not entry:
            problems.append(f"{commit.id} needs a decision in {RECORD}: {commit.title}. See {', '.join(sorted(places))}")
    known = {c.id for c in commits}
    for commit_id, entry in record["decisions"].items():
        if entry.get("decision") not in DECISIONS or not str(entry.get("reason", "")).strip():
            problems.append(f"{commit_id[:10]}: give a decision ({', '.join(DECISIONS)}) and a reason")
        elif commit_id not in known and entry["decision"] != "waiting":
            problems.append(f"{commit_id[:10]}: not one of the commits after `reviewed`; use the full id")
    waiting = [e["reason"] for e in record["decisions"].values() if e.get("decision") == "waiting"]
    if waiting:
        print("Waiting for the user to choose:\n" + "\n".join(f"  {reason}" for reason in waiting))
    return problems


def check(root: Path, record: dict) -> int:
    ours = used_by(root, OUR_APP)
    problems = pairing_problems(root, record, ours)
    if all(_git_ok(root, "cat-file", "-e", record[key]) for key in ("pulled", "reviewed")):
        problems += change_problems(root, record) + decision_problems(root, record, ours)
    elif _git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        print("Not compared with upstream: this clone has no history. `git fetch --unshallow` gets it.")
    else:
        problems.append(f"upstream's commits in {RECORD} aren't in this repository; run `git fetch origin`")
    lines = sum(record["changed"].values())
    print(f"{len(copies(root))} adapted copies; {len(record['changed'])} upstream files changed, by {lines} lines")
    for problem in problems:
        print(f"ERROR: {problem}", file=sys.stderr)
    return 1 if problems else 0


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("check", "carry"))
    parser.add_argument("--ref", default="origin/main", help="upstream's branch, for carry")
    args = parser.parse_args(argv)
    record = json.loads((root / RECORD).read_text(encoding="utf-8"))
    return carry(root, record, args.ref) if args.action == "carry" else check(root, record)


if __name__ == "__main__":
    raise SystemExit(main())
