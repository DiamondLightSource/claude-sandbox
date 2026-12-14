(adr-versioned-docs)=

# 32. Versioned docs: readers land on the latest release

Date: 2026-12-14

## Status

Accepted.

## Context

claude-sandbox is now a major project at DLS. Until now every merge to
`main` deployed straight to the public site through the GitHub Actions Pages
deploy. A docs change reached every reader as soon as it merged, before it
had been through a release. There was one version of the docs, and it
described `main`, not the release most users had installed.

Links to the site are baked into released code and text: installer
warnings, the shipped skills, the README, `CLAUDE.md` and bookmarks. They
have no version in them, for example
`/claude-sandbox/how-to/upgrade.html`.

The DLS python-copier-template already publishes versioned docs: one
directory per branch or tag on a `gh-pages` branch, a version switcher fed
by `switcher.json`, and a root page that redirects to `main`.

## Decision

Adopt the copier template's versioned docs, with these changes:

- **Publish per version.** The docs workflow builds every push and pull
  request with `-W`. A push to `main` publishes `/main/` and a tag
  publishes `/<tag>/`, pre-releases included, to the `gh-pages` branch.
  Pull requests upload the built HTML as an artifact and never publish.
- **Land on the latest release.** The root `index.html` redirects to the
  newest published tag without a `-` (so no alpha, beta or rc), or to
  `main` if there is no release yet. `.github/pages/make_switcher.py`
  writes it with `switcher.json` on each publish.
- **Keep old links working.** A root `404.html` redirects a path with no
  version to the same path under the latest release. A path that already
  starts with a version is a missing page and shows "page not found", so
  it cannot loop. Links in the source tree stay unversioned.
- **Mark unreleased docs.** `switcher.json` marks the latest release as
  preferred. The pydata theme then shows its version banner on every other
  version, with a link to the same page in the latest release. `main` is
  listed as "main (unreleased)".
- **Serialise publishing.** A release pushes a tag and its `main` commit
  together. The publish job runs in one concurrency group, so each run
  reads `gh-pages` after the previous one has pushed. The template sleeps
  60 seconds instead, which only makes the race less likely.
- **Backfill by hand.** The workflow takes an optional tag on a manual run.
  It builds that tag's docs with the current `docs/conf.py` and
  `docs/requirements.txt`, so older releases get the switcher and banner
  too.
- `docs/conf.py` stays stdlib-only and does not fetch `switcher.json` at
  build time (`check_switcher` is off). Local and pull-request builds pass
  `-W` before the site exists.

## Consequences

- A docs change reaches readers only when it is released. A fix that
  readers need sooner needs a release.
- Pages deploys from the `gh-pages` branch, not from GitHub Actions. The
  owner switched it over once, with a one-off script after this change
  merged.
- The publish job needs `contents: write` to push `gh-pages`. The build
  job keeps `contents: read`.
- `keep_files` keeps pages that a version no longer builds, so a renamed
  page stays reachable at its old path within a version. Delete it from
  `gh-pages` by hand if that matters.
- If more than two publishes queue at once, GitHub cancels the older
  pending one. Re-run it, or run the workflow by hand for that tag.
