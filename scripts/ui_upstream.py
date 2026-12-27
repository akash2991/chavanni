#!/usr/bin/env python3
"""List upstream's frontend changes that our own screens (frontend/src/v2) haven't been checked against.

    uv run python scripts/ui_upstream.py [--ref origin/main]

Run it after `git fetch`. Each commit since `reviewed` in frontend/src/v2/upstream.json is one of:

- shared: our screens use these files too, so the change arrives by itself;
- beside: it changes a file that one of our screens replaces, so it needs a decision;
- other: our screens have nothing to do with it.

Write a decision under `decisions`, by commit id: {"decision": "accept|adapt|skip", "reason": "..."}.
Exits 1 while a commit is undecided. Once all are decided, `reviewed` can move to the newest commit
and the decisions before it can go.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORD = Path("frontend/src/v2/upstream.json")
SRC = "frontend/src/"
DECISIONS = ("accept", "adapt", "skip")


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


def commits_since(root: Path, reviewed: str, ref: str) -> list[Commit]:
    """Upstream's commits after `reviewed` that touch the frontend, oldest first."""
    out = _git(
        root, "log", "--reverse", "--no-merges", "--no-renames", "--name-only",
        "--format=%x00%H%x09%s", f"{reviewed}..{ref}", "--", "frontend",
    )
    found = []
    for block in out.split("\0")[1:]:
        head, *files = [line for line in block.splitlines() if line]
        commit_id, title = head.split("\t", 1)
        found.append(Commit(commit_id, title, tuple(files)))
    return found


def _longest(path: str, prefixes: list[str]) -> int:
    """Length of the longest of `prefixes` that covers `path`: a file, or a folder ending in /."""
    return max(
        (len(p) for p in prefixes if path == p or (p.endswith("/") and path.startswith(p))), default=0
    )


def our_files_beside(path: str, record: dict) -> list[str]:
    """Our files that replace this upstream file. The closest entry wins over a whole folder."""
    # A test or story changes nothing by itself.
    if not path.startswith(SRC) or ".test." in path:
        return []
    name = path.removeprefix(SRC)
    lengths = {ours: _longest(name, theirs) for ours, theirs in record["beside"].items()}
    best = max(lengths.values(), default=0)
    if best == 0 or _longest(name, record["shared"]) > best:
        return []
    return [ours for ours, length in lengths.items() if length == best]


def problems_in(record: dict, commits: list[Commit]) -> list[str]:
    """What is wrong with the record itself."""
    known = {c.id for c in commits}
    problems = []
    for commit_id, entry in record["decisions"].items():
        if entry.get("decision") not in DECISIONS or not str(entry.get("reason", "")).strip():
            problems.append(f"{commit_id[:10]}: give a decision ({', '.join(DECISIONS)}) and a reason")
        if commit_id not in known:
            problems.append(f"{commit_id[:10]}: not one of the commits since `reviewed`; use the full id")
    return problems


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ref", default="origin/main", help="upstream's branch (default: origin/main)")
    args = parser.parse_args(argv)
    record = json.loads((root / RECORD).read_text(encoding="utf-8"))
    commits = commits_since(root, record["reviewed"], args.ref)

    shared: list[Commit] = []
    other: list[Commit] = []
    beside: list[tuple[Commit, list[str]]] = []
    for commit in commits:
        ours = sorted({o for f in commit.files for o in our_files_beside(f, record)})
        if ours:
            beside.append((commit, ours))
        elif any(_longest(f.removeprefix(SRC), record["shared"]) for f in commit.files):
            shared.append(commit)
        else:
            other.append(commit)

    print(f"{len(commits)} upstream frontend commits since {record['reviewed'][:10]}, up to {args.ref}")
    for name, group in (("Shared, arrives by itself", shared), ("Other", other)):
        print(f"\n{name}: {len(group)}")
        for commit in group:
            print(f"  {commit.id[:10]} {commit.title}")
    undecided = 0
    print(f"\nBeside one of our screens: {len(beside)}")
    for commit, ours in beside:
        entry = record["decisions"].get(commit.id)
        undecided += entry is None
        state = f"{entry.get('decision')}: {entry.get('reason')}" if entry else "NEEDS A DECISION"
        print(f"  {commit.id} {commit.title}\n    compare with {', '.join(ours)}\n    {state}")

    problems = problems_in(record, commits)
    for problem in problems:
        print(f"ERROR: {problem}", file=sys.stderr)
    if undecided:
        print(f"\n{undecided} to decide in {RECORD}", file=sys.stderr)
    return 1 if undecided or problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
