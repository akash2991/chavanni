"""scripts/ui_upstream.py: upstream's frontend changes reach our own screens, or wait for a decision."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import ui_upstream  # noqa: E402

SRC = ui_upstream.SRC
HERO = f"{SRC}pages/Hero.tsx"
TAX = f"{SRC}pages/Tax.tsx"
OUR_TAX = f"{SRC}v2/adapted/pages/Tax.tsx"
SHARED = f"{SRC}lib/money.ts"
TAX_TEXT = 'import { inr } from "../lib/money";\n\nconst a = 1;\n\nconst b = 2;\n\nconst c = 3;\n\nexport const Tax = inr;\n'


class Repo:
    """Upstream on `main`, and our branch with a copy of Tax and our own page in place of Hero."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.start = self.commit(
            "start",
            {
                ui_upstream.ORIGINAL_APP: 'import { Hero } from "./pages/Hero";\nimport { Tax } from "./pages/Tax";\n',
                HERO: "export const Hero = 1;\n",
                TAX: TAX_TEXT,
                SHARED: "export const inr = 1;\n",
            },
        )
        self.git("checkout", "-q", "-b", "ours")
        self.record: dict = {
            "pulled": self.start,
            "reviewed": self.start,
            "stands_for": {"v2/pages/Summary.tsx": ["pages/Hero.tsx"]},
            "decisions": {},
            "changed": {},
        }
        self.save()
        self.commit(
            "our app",
            {
                ui_upstream.OUR_APP: (
                    'import type { Hero } from "../../pages/Hero";\n'
                    'import { Tax } from "./pages/Tax";\nimport { Summary } from "../pages/Summary";\n'
                ),
                f"{SRC}v2/pages/Summary.tsx": 'import { inr } from "../../lib/money";\n',
                OUR_TAX: TAX_TEXT.replace("../lib", "../../../lib").replace("a = 1", "a = 10"),
            },
        )

    def git(self, *args: str) -> str:
        who = ("-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
        done = subprocess.run(
            ["git", *who, *args], cwd=self.root, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def commit(self, title: str, files: dict[str, str]) -> str:
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", title)
        return self.git("rev-parse", "HEAD")

    def upstream(self, title: str, files: dict[str, str]) -> str:
        """A commit of upstream's, merged into our branch."""
        self.git("checkout", "-q", "main")
        commit = self.commit(title, files)
        self.git("checkout", "-q", "ours")
        self.git("merge", "-q", "--no-edit", "main")
        return commit

    def save(self) -> None:
        self.write({str(ui_upstream.RECORD): json.dumps(self.record)})

    def run(self, action: str = "check") -> int:
        code = ui_upstream.main([action, "--ref", "main"], root=self.root)
        self.record = json.loads((self.root / ui_upstream.RECORD).read_text(encoding="utf-8"))
        return code


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    made = Repo(tmp_path)
    assert made.run() == 0
    return made


def test_a_shared_file_reaches_our_app_by_itself(repo: Repo, capsys) -> None:
    repo.upstream("Round better", {SHARED: "export const inr = 2;\n"})
    assert repo.run() == 1  # not carried yet
    assert repo.run("carry") == 0
    assert repo.run() == 0
    assert "Round better\n    arrives by itself" in capsys.readouterr().out


def test_a_change_to_a_copied_file_is_merged_into_our_copy_and_waits_for_a_decision(
    repo: Repo, capsys
) -> None:
    commit = repo.upstream(
        "Fix tax",
        {
            SHARED: "export const inr = 2;\n",
            TAX: TAX_TEXT.replace("c = 3", "c = 30").replace("money", "money2"),
            f"{SRC}lib/money2.ts": "export const inr = 1;\n",
        },
    )
    assert repo.run() == 1
    assert "run `carry`" in capsys.readouterr().err
    assert repo.run("carry") == 0
    ours = (repo.root / OUR_TAX).read_text(encoding="utf-8")
    assert "a = 10" in ours and "c = 30" in ours and '"../../../lib/money2"' in ours
    assert repo.run() == 1
    assert f"{commit} needs a decision" in capsys.readouterr().err
    repo.record["decisions"][commit] = {"decision": "carried", "reason": "The fix is in our copy"}
    repo.save()
    assert repo.run() == 0


def test_a_clash_with_our_copy_must_be_settled(repo: Repo, capsys) -> None:
    commit = repo.upstream("Same line", {TAX: TAX_TEXT.replace("a = 1", "a = 5")})
    assert repo.run("carry") == 1
    repo.record["decisions"][commit] = {"decision": "carried", "reason": "Settled"}
    repo.save()
    assert repo.run() == 1
    assert "a conflict isn't settled" in capsys.readouterr().err


def test_a_page_we_replaced_and_a_new_page_need_an_answer(repo: Repo, capsys) -> None:
    app = (repo.root / ui_upstream.ORIGINAL_APP).read_text(encoding="utf-8")
    commit = repo.upstream(
        "New hero and a new page",
        {
            HERO: "export const Hero = 2;\n",
            f"{SRC}pages/Loans.tsx": "export const Loans = 1;\n",
            ui_upstream.ORIGINAL_APP: app + 'const L = import("./pages/Loans");\n',
        },
    )
    # Both apps changed the end of their imports, so the new route clashes with ours.
    assert repo.run("carry") == 1
    assert "./pages/Loans" in (repo.root / ui_upstream.OUR_APP).read_text(encoding="utf-8")
    capsys.readouterr()
    assert repo.run() == 1
    assert f"{commit} needs a decision" in capsys.readouterr().err
    # Left out of our app, it has to be listed.
    ours = repo.root / ui_upstream.OUR_APP
    ours.write_text(
        "\n".join(
            x
            for x in ours.read_text(encoding="utf-8").splitlines()
            if "Loans" not in x and x[:7] not in {"<<<<<<<", "|||||||", "=======", ">>>>>>>"}
        ),
        encoding="utf-8",
    )
    assert repo.run() == 1
    assert "pages/Loans.tsx: upstream's app uses it and ours doesn't" in capsys.readouterr().err


def test_a_change_of_ours_to_an_upstream_file_is_limited_and_only_goes_down(
    repo: Repo, capsys
) -> None:
    repo.write({SHARED: "export const inr = 1;\nexport const usd = 1;\n"})
    assert repo.run() == 1
    assert "1 lines differ from upstream's, 0 allowed" in capsys.readouterr().err
    # Allowing more than before fails too.
    repo.record["changed"] = {SHARED: 1}
    repo.save()
    assert repo.run() == 1
    assert "may only go down" in capsys.readouterr().err


def test_a_new_file_of_ours_belongs_in_our_folder(repo: Repo, capsys) -> None:
    repo.write({f"{SRC}lib/ours.ts": "export const x = 1;\n"})
    assert repo.run() == 1
    assert "a new file of ours belongs in" in capsys.readouterr().err


@pytest.mark.parametrize(
    "entry", [{"decision": "maybe", "reason": "x"}, {"decision": "carried", "reason": " "}, {}]
)
def test_a_decision_needs_a_known_word_and_a_reason(repo: Repo, entry: dict) -> None:
    repo.record["decisions"]["abc"] = entry
    repo.save()
    assert repo.run() == 1


def test_only_what_waits_for_the_user_is_kept_after_the_next_pull(repo: Repo, capsys) -> None:
    first = repo.upstream("Tax words", {TAX: TAX_TEXT.replace("c = 3", "c = 30")})
    look = repo.upstream("Tax colours", {TAX: TAX_TEXT.replace("c = 3", "c = 31")})
    repo.run("carry")
    repo.record["decisions"] = {
        first: {"decision": "carried", "reason": "In our copy"},
        look: {"decision": "waiting", "reason": "Brighter tax card"},
    }
    repo.save()
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "Carried")
    assert repo.run() == 0
    repo.upstream("Shared again", {SHARED: "export const inr = 3;\n"})
    assert repo.run("carry") == 0
    assert list(repo.record["decisions"]) == [look]
    assert repo.run() == 0
    assert "Brighter tax card" in capsys.readouterr().out


def test_an_unmerged_pull_is_refused(repo: Repo) -> None:
    repo.git("checkout", "-q", "main")
    repo.commit("Later", {SHARED: "export const inr = 4;\n"})
    repo.git("checkout", "-q", "ours")
    assert repo.run("carry") == 1
    assert repo.record["pulled"] == repo.start


def test_a_copys_imports_lead_to_the_same_files() -> None:
    copied = {
        f"{SRC}pages/Tax.tsx": OUR_TAX,
        f"{SRC}pages/Row.tsx": f"{SRC}v2/adapted/pages/Row.tsx",
    }
    text = 'import a from "../lib/a";\nimport { Row } from "./Row";\nconst x = "./Row.tsx is a file";\n'
    moved = ui_upstream.relocate(text, f"{SRC}pages/Tax.tsx", copied)
    assert 'from "../../../lib/a"' in moved and 'from "./Row"' in moved


def test_the_real_record_is_paired_with_the_real_files() -> None:
    record = json.loads((ROOT / ui_upstream.RECORD).read_text(encoding="utf-8"))
    assert set(record) == {"pulled", "reviewed", "stands_for", "decisions", "changed"}
    ours = ui_upstream.used_by(ROOT, ui_upstream.OUR_APP)
    assert ui_upstream.pairing_problems(ROOT, record, ours) == []


def test_the_size_check_measures_both_apps() -> None:
    script = (ROOT / "scripts" / "check_ui_sizes.mjs").read_text(encoding="utf-8")
    for name in (
        "v2/adapted/App.tsx",
        "v2/pages/SummaryV2.tsx",
        "v2/OriginalApp.tsx",
        "pages/OverviewPage.tsx",
    ):
        assert f"src/{name}" in script
        assert (ROOT / SRC / name).is_file()
