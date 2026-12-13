# t3-sandbox: design

Date: 2026-12-13. Status: proposed. A prototype has shown that the main idea works.

## Summary

`t3-sandbox` runs T3 Code, with Claude, in a sandbox that has the project's own
tools. One command starts the project's devcontainer, adds the sandbox to it
without editing any project file, starts T3 Code inside the jail, and opens its
window. VS Code is not needed.

It is a new project with its own launcher and image. It does not copy
`claude-sandbox`'s jail: it installs a pinned release of it.

## Why

`claude-sandbox t3` already runs T3 Code away from VS Code, but in a published
image that often lacks the tools a project needs to build and test. Installing
the sandbox in a devcontainer gives the tools, but today that means editing the
project and starting the container with VS Code.

Doing this inside `claude-sandbox` would make a deliberately simple tool
complicated. A separate project lets each stay good at one thing.

## Decisions

| | Decision | State |
|---|---|---|
| 1 | A separate project, for T3 Code first; Claude alone is the main case, in Auto mode | Agreed |
| 2 | Rootless podman, and Debian or Ubuntu containers, only | Agreed |
| 3 | Add what the sandbox needs at launch; never edit the project | Agreed |
| 4 | Nothing new for the user to install on the host | Agreed |
| 5 | An image of its own, for projects with no devcontainer or when the user prefers it | Agreed |
| 6 | Reuse `claude-sandbox`'s jail as a pinned dependency; do not fork it | Agreed |
| 7 | Refuse devcontainers that do not run as root, and Docker Compose ones, at first | **To confirm** |
| 8 | Ask before using a devcontainer that is new or has changed | **To confirm** |

### Why not fork the jail (decision 6)

The jail's four core files are about 2,400 lines, and the jail code had 62
commits in the last 90 days. In a fork, every security fix has to be made,
tested and reviewed twice, and the copy that falls behind still looks safe.

The cost is that a change to what T3 Code needs from the jail waits for a
`claude-sandbox` release. If that happens often, we can still fork later. Merging
two jails that have drifted apart would be much harder.

## How it is used

```bash
uvx t3-sandbox              # in the project's folder
uvx t3-sandbox --image      # ignore the devcontainer, use our image
uvx t3-sandbox --recreate   # rebuild the container, keep the threads
```

| The project has | Default | With `--image` |
|---|---|---|
| a devcontainer | that devcontainer | our image |
| no devcontainer | our image | our image |

The launcher always says which one it chose.

**Answering no uses our image.** When the launcher asks about a new or changed
devcontainer and the user declines, it starts our image instead of stopping.
Nothing from the declined devcontainer is used: no host command, mount or option.
It remembers the answer until that devcontainer changes, and says how to choose
again. If it must refuse a devcontainer itself, it says why and offers our image in
the same way. With no terminal to ask on, it stops.

The host needs uv, rootless podman, and Chrome, Chromium or Edge for the window.

### A shell, not only T3 Code

Decided 2026-12-13. A launch ends in the user's usual shell, if the container has
it, or bash. It is in the project's container, **outside the jail**, where the user can install packages or log in to GitHub.
`claude`, `codex`, `pi` and `t3` each start jailed from there. The launch says that
it is not jailed, as whatever the user runs there, a test the agent edited
included, has the container's rights.

`t3` runs in the background and prints its pairing code and where its log is. The
launcher, on the host, watches the port and opens the window. Closing the window
leaves T3 Code running, and `t3` opens it again. That is the one thing the
container can ask of the host: the launcher follows a file there, which the jail
cannot write, and ignores what it says. T3 Code stops when the shell ends, after
asking, so that nothing runs on unseen. A second launch opens a second shell in
the same container.

Packages installed by hand last until the container is rebuilt.

T3 Code always has Codex and Pi as well as Claude, where `claude-sandbox` has them
off unless asked. The cost is that the three share one jail, so each can read and
change the others' logins and settings.

## How a launch works

1. **Read** the project's `devcontainer.json` with the devcontainer CLI, which
   handles comments and fills in local variables.
2. **Refuse** what cannot be supported or would defeat the sandbox.
3. **Ask** the user, if the devcontainer is new or has changed. No means our image.
4. **Add** the sandbox's needs, and write the result to a private folder outside
   the project.
5. **Start** the container from that file, under our own label.
6. **Check** the container that resulted, then **install** the pinned sandbox if
   it is not there, with the documented `uvx claude-sandbox@VERSION install`. If
   the container has no uv, copy in the host's.
7. **Open a shell** in the container. When the user runs `t3` there, open its
   window once the server answers. The window closes when the server stops.

Step 4 adds:

| Added | Why |
|---|---|
| `--network=host` | the window reaches the server on the host's loopback |
| `--device=/dev/net/tun` | the jail's network needs it |
| `--security-opt=label=disable` | SELinux would block the project's files |
| `--security-opt=unmask=/proc/*` | T3 Code needs a `/proc` of its own; the jail puts the masks back |
| the shared login folder at `/user-terminal-config` | one Claude login for every project; replaces the project's own mount there |
| a volume at `/root/.t3` | threads, settings and worktrees survive a rebuild |
| the user's git name and email | VS Code copies these in, the CLI does not; without them commits fail |

Our own label keeps the container apart from VS Code's. VS Code does not find
ours, and we do not reuse its.

### Node

The devcontainer CLI needs Node 22.12 or later. We depend on the
`nodejs-wheel-binaries` package from PyPI (58 MB) and bundle the CLI (2 MB, MIT,
no dependencies), both pinned. uv keeps them in its cache, so nothing is
installed on the host. The Node package is an unofficial build; the CLI's own
install script, which fetches a private Node, is the fallback.

## What lives where

| `claude-sandbox` | `t3-sandbox` |
|---|---|
| The jail, network rules, installer and battery | Starting and rebuilding devcontainers |
| Claude, Codex and Pi in a terminal | The approval step |
| T3 Code's profile, `t3-run` and managed policy | T3 Code's window and links (`t3_browser.py`, `t3_links.py`: about 1,000 lines, moved) |
| Installing T3 Code (`WITH_T3`, `T3_VERSION`) | Which T3 Code release to install |
| Its image, without T3 Code | Its image: the DLS base image, the pinned sandbox and T3 Code |

The T3 profile stays with the jail because it says what the jail allows, and is
reviewed with it. The managed policy stays too, but T3 Code stops if the policy
has a key it does not know. So each `t3-sandbox` release pins a tested **pair**
of `claude-sandbox` and T3 Code versions, and never installs `latest`.

`claude-sandbox`'s image is 2.49 GB, of which T3 Code is about 530 MB.

None of the T3 work is in `claude-sandbox`'s `main` yet. This is the cheapest
time to split it.

## Security

The jail is the boundary, as in `claude-sandbox`. A separate container adds a
second layer: VS Code's server, its extensions and the sockets and logins it
forwards are no longer on the other side of the jail.

It does not protect the project's files, which the agent can change and the user
may later run. `claude-sandbox` accepts that risk, and so does this. The bar is
that nothing escapes **during** a session.

### The devcontainer can act on the host

This is the new risk. The agent can edit `.devcontainer`, and a devcontainer can
run a command on the host (`initializeCommand`), mount host folders and pass
options to podman. Our launcher would run it without the user looking at it,
which turns a file left behind into an escape. So:

- **Ask** when the devcontainer is new or has changed, showing what would run on
  the host, be mounted from it, or be passed to podman. Approvals are kept
  outside the project, where the jail cannot write.
- **Refuse** a privileged container, and any container engine's socket. No
  approval overrides these.
- **Check the container itself**, not only the config. Features and the base
  image can add privileges and mounts that `devcontainer.json` does not show. The
  prototype does not do this yet, and the real version must.
- **Never give the jail** podman, its socket or the devcontainer CLI. An agent
  that needs a rebuild asks the user for one.

The prototype's check covers the config, the `.devcontainer` folder and the
Dockerfile. A script elsewhere in the project that `initializeCommand` runs is
not covered. The simplest safe rule is to ask every time when
`initializeCommand` refers to a project file outside `.devcontainer`.

### Shared between projects

- Many DLS devcontainers mount the project's **parent** folder and a **cache**
  that all projects use. The jail limits what the agent can write, but the
  containers are not fully separate.
- With host networking, each running project needs a port of its own. The
  launcher should choose a free one and remember it, because the window's
  pairing is kept per port.

## What the prototype showed

| Project | Sandbox checks | T3 server | The project's tools in the jail |
|---|---|---|---|
| DLS Python template, unmodified | 27 of 27 | Answers | Tests and lint pass |
| `claude-sandbox` | 27 of 27 | Answers | Run; 13 tests of about 760 fail |
| Microsoft Python sample, changed to root | 27 of 27 | Answers | Python and Flask work |
| Microsoft Python sample, unmodified | Refused: it runs as `vscode` | | |

The first launch took 37 to 91 seconds, with some images already cached. The
`claude-sandbox` failures are not explained: its suite also fails outside the
jail in that container (15 failures, 19 errors).

The user has since run it on `claude-sandbox`, with the real window and an
existing container.

It also taught us that:

- `uvx claude-sandbox install` is enough. On bare `debian:trixie-slim`, with no
  uv, git, curl or Python, copying in the host's uv and running it took 40
  seconds, and all 27 checks passed.
- Dockerfile paths still resolve against the project when the config is replaced.
- The CLI puts a terminal in raw mode during setup, which garbles the log. Giving
  it no input fixes that, but setup scripts then cannot ask questions.
- The container has no git name or email unless the launcher copies them in;
  without them one sandbox check fails.
- A non-root user set by the image shows only after the container has started and
  its setup has run. The check must come earlier.

### The window on native Ubuntu

Ubuntu 24.04 and later stop an ordinary user's programs from setting up a
network namespace, so `claude-sandbox t3-browser` refuses to open there. The
prototype calls it, so it has the same fault. WSL 2 did not show this.

Podman is exempt, and we need it anyway. A test on ws03 (Ubuntu, podman 5.7.0,
2026-12-13) ran as an ordinary user with the restriction on: start through
`podman unshare`, make the network namespace inside it, then map back to the
user's own uid, because Chrome will not run as root. The host's loopback was out
of reach, and headless Chrome ran with its own sandbox on.

So the window should always start through podman, with the same confinement check
as now. The code on this branch does. The user has run the prototype this way on
ws03, on `claude-sandbox` itself, with Claude, Codex and Pi, and it worked well.

### RHEL 8

On 2026-12-13 `claude-sandbox t3` 5.4.0-beta.4 ran on a RHEL 8 host, server and
window, but the window took no typing; pasting with the mouse worked. Turning the
desktop's input method off for the browser fixed it, and this branch now does so.
The user then ran the prototype there on `claude-sandbox` itself, with the window
through `podman unshare`, and all of it worked.

### A launch that hung, unexplained

On ws03, on 2026-12-13, the first launch stopped after "Container started". The
devcontainer CLI was still waiting for podman's start event, which podman had
logged. The CLI has no timeout there. It did not happen again in ten runs of the
CLI on a smaller project, so the cause is unknown. If it returns, launch with
`--recreate --trace`, which shows whether the CLI received the event. A real
launcher should not wait for ever.

## Not yet proven

1. **Features**, and devcontainers that set their own entrypoint or user.
2. **The new window on WSL 2.** The first prototype ran there.
3. **Our own image**, and `--image`.

## Plan

See [PLAN.md](PLAN.md).

## Questions to settle

1. Is root-only acceptable for the first release? It suits DLS's template, but
   Microsoft's images use an ordinary user by default.
2. Should threads be shared between the devcontainer and our image? The project
   is at a different path in each, so this design keeps them apart.
3. Which organisation owns it? `t3-sandbox` was free on PyPI on 2026-12-13. "T3"
   is another project's name, so check that its authors do not mind.
