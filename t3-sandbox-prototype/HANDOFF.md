# Handoff: build t3-sandbox

Written 2026-12-13 for an agent working in `DiamondLightSource/t3-sandbox`.

`t3-sandbox` starts a project's own devcontainer without VS Code and opens a shell
in it, from which `claude`, `codex`, `pi` and `t3` (T3 Code) each run in
`claude-sandbox`'s jail. A prototype works. Your job is the real package.

## Read first

All in `claude-sandbox`, branch `proto/t3-sandbox`. Started by the prototype, you
have the user's checkout to read at `/workspaces/claude-sandbox`, with changes that
may not be committed. Elsewhere, clone that branch somewhere temporary. Do not
change it either way.

- `t3-sandbox-prototype/PLAN.md`: what to build, in which order. Start at phase 2.
- `t3-sandbox-prototype/DESIGN.md`: the decisions, and why.
- `t3-sandbox-prototype/launch.py`, `t3-background`, `setup.sh`: the prototype.
- `src/claude_sandbox/host/t3_browser.py` and `t3_links.py`, with
  `tests/python/test_t3_browser.py` and `test_t3_links.py`: the window, to move here.
- `docs/how-to/use-t3-code.md`: what users are told today.

## Decided

- A separate repository and package, `t3-sandbox`, and later an image of its own.
- The jail is shared, as a pinned `claude-sandbox` release installed inside the
  container. Do not copy or import it. Pin 5.4.0b4 now. Pin T3 Code too.
- Betas only. Nothing may reach current `claude-sandbox` users: its `main` publishes
  their image, so leave that alone.
- No root on the host. Rootless podman only.
- A launch opens the user's usual shell, outside the jail. `t3` runs in the
  background, with Codex and Pi on. Exiting asks before it stops T3 Code.
- No to a project's devcontainer will mean our image (phase 3). Until then it stops.
- A binary that the agent plants and the user later runs outside the jail cannot be
  prevented. Document the risk; do not add hardening for single cases.

## Works, tried by the user

Ubuntu (ws03) and RHEL 8, on `claude-sandbox` and `ibek`: window, pairing, typing,
Codex and Pi, background T3 Code, and threads kept across `--recreate`.

## Learned the hard way

- Ubuntu 24.04 and later refuse a network namespace to most programs. Start the
  window through `podman unshare`, then map back to the user's uid, as Chrome will
  not run as root. `/usr/bin/unshare` working proves nothing.
- On RHEL 8 the window took no typing until GTK's and X's input methods were turned
  off for it (`OWN_KEYS` in `t3_browser.py`).
- `claude-sandbox` refuses to launch while another `t3`, `claude`, `codex` or `pi`
  is ahead of its own on `PATH`. Hence `t3-background` and a shell function.
- RHEL 8's `python3` is 3.6, and uv's Python does not find RHEL's certificates: set
  `SSL_CERT_FILE` to `/etc/pki/tls/certs/ca-bundle.crt` for any download.
- When a terminal closes, podman leaves what ran in the container running. The
  launcher has to end it.
- Once, on ws03, the devcontainer CLI waited for ever for a container's start event.
  Not explained, and not seen again. Do not wait without a limit.
- Chrome shows a bar about `--host-resolver-rules`. Keep that flag: it stops name
  lookups leaving the window. Whether `--test-type` hides the bar safely is unknown.
- Inside the jail there is no podman, and `/proc` does not show your own processes.
  Tests of the window, and of `t3-background`, need a session on the host. They have
  a way to fail rather than skip: `JAIL_NETNS_REQUIRE=1`.

## Not tested

Devcontainers with features, the new window on WSL 2, Docker, and our own image. The
automated test of `t3-background` has passed only in the jail, without its `/proc`
check.

## First pull request

The repository's skeleton, and the window with its tests:

1. The minimal `.devcontainer` that is there already, uncommitted, and
   `pyproject.toml` (uv, hatch-vcs, ruff, strict pyright, pytest), a licence and CI.
   `claude-sandbox` is Apache-2.0, and its settings are a good start. Its ban on
   dependencies does not apply here.
2. `window.py` and `links.py`, moved with their tests. CI must run the isolation
   tests with rootless podman, and fail if they skip.
3. A README that says what it is, that it is a beta, and that it is not from T3
   Code's authors.

Then the launcher, in a second pull request. Agree the plan with the user first.
