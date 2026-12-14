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


def site(repo: Path, tags: list[str], published: list[str]) -> None:
    """A repo with TAGS and a gh-pages branch holding PUBLISHED versions,
    plus a root copy's directories, which are not versions."""
    git(repo, "init", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    for tag in tags:
        git(repo, "tag", tag)
    git(repo, "checkout", "-q", "--orphan", "gh-pages")
    for name in [*published, "how-to", "_static"]:
        (repo / name).mkdir()
        (repo / name / "index.html").write_text(name)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "pages")
    git(repo, "checkout", "-q", "main")


def make_switcher(
    repo: Path, add: str, planted: tuple[str, ...] = ()
) -> tuple[list[dict[str, object]], set[str]]:
    """Run it as the publish job does, with ADD's build in out/ADD/, plus
    PLANTED files in that build. Return the switcher entries and what it
    wrote at the site root."""
    out = repo / "out"
    (out / add / "how-to").mkdir(parents=True)
    for name in planted:
        (out / add / name).write_text("planted")
    (out / add / "index.html").write_text(f"{add} home")
    (out / add / "how-to" / "upgrade.html").write_text(f"{add} upgrade")
    subprocess.run(
        [
            sys.executable,
            "-I",
            str(MAKE_SWITCHER),
            "--ref",
            "gh-pages",
            "--add",
            add,
            "Org/claude-sandbox",
            str(out),
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    entries = json.loads((out / "switcher.json").read_text())
    return entries, {p.name for p in out.iterdir()} - {add}


def preferred(entries: list[dict[str, object]]) -> list[object]:
    return [e["version"] for e in entries if e.get("preferred")]


def test_newest_release_is_copied_to_the_root(tmp_path: Path) -> None:
    site(
        tmp_path, ["5.2.2", "5.5.0-beta.1", "5.5.0"], ["main", "5.2.2", "5.5.0-beta.1"]
    )

    entries, root = make_switcher(tmp_path, "5.5.0")

    versions = ["main", "5.5.0", "5.5.0-beta.1", "5.2.2"]
    assert [e["version"] for e in entries] == versions
    assert entries[0]["name"] == "main (unreleased)"
    assert entries[1]["name"] == "5.5.0 (latest release)"
    assert entries[1]["url"] == "https://org.github.io/claude-sandbox/5.5.0/"
    assert preferred(entries) == ["5.5.0"]
    assert root == {"switcher.json", "index.html", "how-to"}
    assert (tmp_path / "out/index.html").read_text() == "5.5.0 home"
    assert (tmp_path / "out/how-to/upgrade.html").read_text() == "5.5.0 upgrade"


def test_pre_release_leaves_the_root_alone(tmp_path: Path) -> None:
    site(tmp_path, ["5.5.0", "5.6.0-beta.1"], ["main", "5.5.0"])

    entries, root = make_switcher(tmp_path, "5.6.0-beta.1")

    assert preferred(entries) == ["5.5.0"]
    assert root == {"switcher.json"}


def test_older_hotfix_leaves_the_root_alone(tmp_path: Path) -> None:
    site(tmp_path, ["5.2.2", "5.5.0", "5.2.3"], ["main", "5.2.2", "5.5.0"])

    entries, root = make_switcher(tmp_path, "5.2.3")

    assert [e["version"] for e in entries] == ["main", "5.5.0", "5.2.3", "5.2.2"]
    assert preferred(entries) == ["5.5.0"]
    assert root == {"switcher.json"}


def test_root_redirects_to_main_before_any_release(tmp_path: Path) -> None:
    site(tmp_path, ["5.5.0-beta.1"], [])

    entries, root = make_switcher(tmp_path, "main")

    assert [e["version"] for e in entries] == ["main"]
    assert preferred(entries) == []
    assert root == {"switcher.json", "index.html"}
    assert 'url=./main/"' in (tmp_path / "out/index.html").read_text()


def test_root_follows_preferred_when_the_newest_tag_never_published(
    tmp_path: Path,
) -> None:
    # 5.6.0's docs run failed, so 5.5.0 is preferred; hotfix 5.5.1 replaces it.
    site(tmp_path, ["5.5.0", "5.6.0", "5.5.1"], ["main", "5.5.0"])

    entries, root = make_switcher(tmp_path, "5.5.1")

    assert preferred(entries) == ["5.5.1"]
    assert root == {"switcher.json", "index.html", "how-to"}


def test_root_copy_never_replaces_versions_or_site_files(tmp_path: Path) -> None:
    site(tmp_path, ["5.2.2"], ["main"])

    planted = ("main", "5.2.2", "switcher.json", "404.html")
    entries, root = make_switcher(tmp_path, "5.2.2", planted)

    assert root == {"switcher.json", "index.html", "how-to"}
    assert preferred(entries) == ["5.2.2"]
