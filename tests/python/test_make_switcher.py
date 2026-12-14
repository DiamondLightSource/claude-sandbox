""".github/pages/make_switcher.py, run on a simulated gh-pages branch (ADR 32)."""

import json
import subprocess
import sys
from pathlib import Path

MAKE_SWITCHER = Path(__file__).resolve().parents[2] / ".github/pages/make_switcher.py"
GIT = [
    "git",
    "-c",
    "user.name=t",
    "-c",
    "user.email=t@t",
    "-c",
    "init.defaultBranch=main",
]


def git(repo: Path, *args: str) -> None:
    subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True)


def make_switcher(repo: Path, *args: str) -> tuple[list[dict[str, object]], str]:
    out = repo / "out"
    subprocess.run(
        [
            sys.executable,
            "-I",
            str(MAKE_SWITCHER),
            *args,
            "Org/claude-sandbox",
            str(out),
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    entries = json.loads((out / "switcher.json").read_text())
    return entries, (out / "index.html").read_text()


def test_lands_on_the_newest_published_full_release(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "init")
    for tag in ["5.2.1", "5.2.2", "5.5.0-beta.1", "5.6.0"]:
        git(tmp_path, "tag", tag)
    git(tmp_path, "checkout", "-q", "--orphan", "gh-pages")
    for version in ["main", "5.2.1", "5.2.2"]:
        (tmp_path / version).mkdir()
        (tmp_path / version / "index.html").write_text("x")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "pages")

    # 5.6.0 is tagged but not published, so it is not the landing page.
    entries, index = make_switcher(
        tmp_path, "--ref", "gh-pages", "--add", "5.5.0-beta.1"
    )

    assert [e["version"] for e in entries] == ["main", "5.5.0-beta.1", "5.2.2", "5.2.1"]
    assert entries[0]["name"] == "main (unreleased)"
    assert [e["version"] for e in entries if e.get("preferred")] == ["5.2.2"]
    assert entries[2]["url"] == "https://org.github.io/claude-sandbox/5.2.2/"
    assert 'url=./5.2.2/"' in index


def test_falls_back_to_main_before_any_release(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "init")

    entries, index = make_switcher(tmp_path, "--ref", "gh-pages", "--add", "main")

    assert entries == [
        {
            "version": "main",
            "url": "https://org.github.io/claude-sandbox/main/",
            "name": "main (unreleased)",
        }
    ]
    assert 'url=./main/"' in index
