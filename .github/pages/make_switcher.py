"""Write switcher.json and the root index.html for the versioned docs site.

Adapted from python-copier-template's make_switcher.py. Each version of the
docs is a top-level directory on the gh-pages branch. This script lists them,
adds the one being published, and writes two files into OUTPUT_DIR:

- switcher.json: the pydata theme's version switcher. main comes first,
  labelled unreleased, then the tags newest first. The newest full release
  (a tag with no '-', so no alpha, beta or rc) is marked preferred, which
  drives the theme's banner on every other version.
- index.html: the site root, redirecting readers to that release, or to
  main if no release has been published yet.
"""

import json
import logging
from argparse import ArgumentParser
from pathlib import Path
from subprocess import CalledProcessError, check_output

DEV_VERSION = "main"

INDEX_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Redirecting to {version}</title>
  <meta http-equiv="refresh" content="0; url=./{version}/">
  <link rel="canonical" href="./{version}/">
</head>
<body>
  <p>Redirecting to <a href="./{version}/">the {version} documentation</a>.</p>
</body>
</html>
"""


def git_lines(*args: str) -> list[str]:
    """Run git and return its output lines."""
    return check_output(["git", *args], text=True).splitlines()


def published_versions(ref: str) -> set[str]:
    """The top-level directories on the gh-pages branch."""
    try:
        return set(git_lines("ls-tree", "-d", "--name-only", ref))
    except CalledProcessError:
        logging.warning("Cannot read %s: assuming nothing is published yet", ref)
        return set()


def sorted_tags() -> list[str]:
    """Tags newest first, with a pre-release sorted below its release."""
    return git_lines("-c", "versionsort.suffix=-", "tag", "--list", "--sort=-v:refname")


def order_versions(builds: set[str], tags: list[str]) -> list[str]:
    """main first, then tags newest first, then anything else by name."""
    ordered = [v for v in [DEV_VERSION, *tags] if v in builds]
    return ordered + sorted(builds - set(ordered))


def latest_release(versions: list[str], tags: list[str]) -> str | None:
    """The newest published tag without a '-' in it."""
    return next((v for v in versions if v in tags and "-" not in v), None)


def switcher(
    versions: list[str], latest: str | None, base_url: str
) -> list[dict[str, str | bool]]:
    """The switcher.json entries."""
    entries: list[dict[str, str | bool]] = []
    for version in versions:
        entry: dict[str, str | bool] = {
            "version": version,
            "url": f"{base_url}{version}/",
        }
        if version == DEV_VERSION:
            entry["name"] = f"{version} (unreleased)"
        elif version == latest:
            entry["name"] = f"{version} (latest release)"
            entry["preferred"] = True
        entries.append(entry)
    return entries


def main(args: list[str] | None = None) -> None:
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--add", help="the version being published now")
    parser.add_argument(
        "--ref", default="origin/gh-pages", help="the published branch to list"
    )
    parser.add_argument("repository", help="ORG/REPO on GitHub")
    parser.add_argument("output_dir", type=Path, help="where to write the files")
    parsed = parser.parse_args(args)

    builds = published_versions(parsed.ref)
    if parsed.add:
        builds.add(parsed.add)
    tags = sorted_tags()
    versions = order_versions(builds, tags)
    latest = latest_release(versions, tags)

    org, repo = parsed.repository.split("/")
    base_url = f"https://{org.lower()}.github.io/{repo}/"
    text = json.dumps(switcher(versions, latest, base_url), indent=2) + "\n"
    out: Path = parsed.output_dir
    out.mkdir(parents=True, exist_ok=True)
    (out / "switcher.json").write_text(text, encoding="utf-8")
    landing = latest or DEV_VERSION
    (out / "index.html").write_text(INDEX_HTML.format(version=landing), "utf-8")
    print(f"switcher.json:\n{text}index.html redirects to {landing}/")


if __name__ == "__main__":
    main()
