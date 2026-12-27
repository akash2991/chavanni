"""scripts/ui_upstream.py: which upstream frontend commits our own screens must be checked against."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import ui_upstream  # noqa: E402

PAGE = "frontend/src/pages/OverviewPage.tsx"
HERO = "frontend/src/components/overview/OverviewHero.tsx"
NOTICE = "frontend/src/components/overview/UpdateNotice.tsx"


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.start = self.commit("start", "README.md")
        self.record: dict = {
            "reviewed": self.start,
            "beside": {
                "v2/Summary.tsx": ["pages/OverviewPage.tsx", "components/overview/"],
                "v2/Headline.tsx": ["components/overview/OverviewHero.tsx"],
            },
            "shared": ["lib/", "components/overview/UpdateNotice.tsx"],
            "decisions": {},
        }

    def git(self, *args: str) -> str:
        who = ("-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
        done = subprocess.run(
            ["git", *who, *args], cwd=self.root, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def commit(self, title: str, *files: str) -> str:
        for name in files:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(title, encoding="utf-8")
        self.git("add", *files)
        self.git("commit", "-q", "-m", title)
        return self.git("rev-parse", "HEAD")

    def run(self) -> int:
        path = self.root / ui_upstream.RECORD
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.record), encoding="utf-8")
        return ui_upstream.main(["--ref", "main"], root=self.root)


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def test_a_commit_beside_our_screen_waits_for_a_decision(repo: Repo, capsys) -> None:
    changed = repo.commit("New hero", HERO, "frontend/src/lib/a.ts")
    assert repo.run() == 1
    out = capsys.readouterr().out
    assert f"{changed} New hero" in out
    # The closest entry names our file, not the whole folder's.
    assert "compare with v2/Headline.tsx\n" in out

    repo.record["decisions"][changed] = {"decision": "adapt", "reason": "Took the new wording"}
    assert repo.run() == 0
    assert "adapt: Took the new wording" in capsys.readouterr().out


def test_shared_and_unrelated_commits_need_nothing(repo: Repo, capsys) -> None:
    repo.commit("Shared fix", "frontend/src/lib/a.ts", NOTICE)
    repo.commit("Tax page", "frontend/src/pages/TaxPage.tsx")
    repo.commit("Only a test", "frontend/src/pages/OverviewPage.test.tsx")
    repo.commit("Backend", "src/app.py")
    assert repo.run() == 0
    out = capsys.readouterr().out
    assert "3 upstream frontend commits" in out
    assert "arrives by itself: 1" in out
    assert "Other: 2" in out


def test_a_new_or_deleted_file_in_a_watched_folder_counts(repo: Repo) -> None:
    repo.commit("New card", "frontend/src/components/overview/NewCard.tsx")
    assert repo.run() == 1
    repo.record["reviewed"] = repo.git("rev-parse", "HEAD")
    assert repo.run() == 0
    repo.git("rm", "-q", "frontend/src/components/overview/NewCard.tsx")
    repo.git("commit", "-q", "-m", "Remove card")
    assert repo.run() == 1


@pytest.mark.parametrize(
    "entry", [{"decision": "maybe", "reason": "x"}, {"decision": "skip", "reason": " "}, {}]
)
def test_a_decision_needs_a_known_word_and_a_reason(repo: Repo, entry: dict) -> None:
    repo.record["decisions"][repo.commit("Page", PAGE)] = entry
    assert repo.run() == 1


def test_a_decision_for_an_unknown_commit_fails(repo: Repo) -> None:
    repo.record["decisions"]["abc"] = {"decision": "skip", "reason": "Typo"}
    assert repo.run() == 1


def test_the_real_record_names_files_that_exist() -> None:
    record = json.loads((ROOT / ui_upstream.RECORD).read_text(encoding="utf-8"))
    src = ROOT / ui_upstream.SRC
    assert set(record) == {"reviewed", "beside", "shared", "decisions"}
    for ours, theirs in record["beside"].items():
        for name in (ours, *theirs):
            assert (src / name).exists(), name
    for name in record["shared"]:
        assert (src / name).exists(), name


def test_our_summary_is_the_one_the_size_check_measures() -> None:
    script = (ROOT / "scripts" / "check_frontend_size.mjs").read_text(encoding="utf-8")
    assert "src/v2/pages/SummaryV2.tsx" in script
    assert (ROOT / "frontend/src/v2/pages/SummaryV2.tsx").is_file()
