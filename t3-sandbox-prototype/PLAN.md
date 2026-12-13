# t3-sandbox: build plan

Date: 2026-12-13. Status: draft for review. The reasons are in [DESIGN.md](DESIGN.md).

## What we are building

A new repository, `t3-sandbox`, with:

- **a new Python package**, run as `uvx t3-sandbox` in a project's folder;
- **a new container image**, for projects with no devcontainer, or with `--image`;
- its own tests, documentation, versions and releases.

It replaces `claude-sandbox t3`, which has only been in beta releases.

## How separate it is

One thing is shared: the jail. `t3-sandbox` installs a pinned `claude-sandbox`
release **inside the container** and otherwise does not know about it.

| | Separate? |
|---|---|
| Repository, package, CI, docs, releases | Yes |
| Image | Yes: built from the DLS base image, not from `claude-sandbox`'s |
| Containers, volumes, labels, state folders | Yes: all have `t3-sandbox` names |
| Window and link code (about 1,000 lines) | Yes: moved here. It uses only the standard library |
| `claude-sandbox` on the host | Not needed, called or imported |
| The jail, its T3 Code profile and T3 Code's installer | **Shared**, as a pinned release |
| The Claude login, in `~/.config/terminal-config` | **Shared** by default, so that you log in once |

`t3-sandbox` may rely on only these parts of `claude-sandbox`:

1. `WITH_T3=1 T3_VERSION=… uvx claude-sandbox@VERSION install`, in the container.
2. The `t3` command that this installs, which starts the server in the jail.
3. `claude-sandbox verify --agent t3`, which checks the jail.
4. What the container must provide: the tun device, an unmasked `/proc`, SELinux
   labels off, and the two mounts at `/user-terminal-config` and `/root/.t3`.

A test in `t3-sandbox` covers each one, so that a new `claude-sandbox` release
that breaks them fails there before we move the pin.

Going further means a copy of the jail: 2,400 lines in its four core files, and
more around them. Every security fix would then be needed twice. I advise against
it.

## Main choices

**Our image is just a default devcontainer.** When the project has none, the
launcher writes a small `devcontainer.json` that names our image, and starts it
the same way as any other. There is one way to start a container, not two.

**The window always goes through `podman unshare`.** We require podman anyway, and
it needs no root on Ubuntu. One route is simpler to test than two. If it does not
work on WSL 2 or RHEL 8, we go back to trying the direct route first.

**The package can have dependencies.** `claude-sandbox` allows none because its
code is the jail. This code runs on the host and starts containers, so it can
depend on the PyPI build of Node that the devcontainer CLI needs.

**Versions move together.** Each release pins one tested set: `claude-sandbox`,
T3 Code, the devcontainer CLI, Node and our image. Nothing uses `latest`.

## The package

```
t3-sandbox/
  src/t3_sandbox/
    cli.py            options and messages
    config.py         read devcontainer.json, refuse, add our needs
    approval.py       show what would touch the host, ask, remember
    container.py      start, check and rebuild; install the pinned sandbox
    t3-background     `t3` in the container's shells: start, stop, reopen the window
    window.py         the confined browser     (from t3_browser.py)
    links.py          links to other sites     (from t3_links.py)
    versions.py       every pin, in one place
    default/          the devcontainer.json for our image
  image/Dockerfile
  tests/
  docs/
```

The launcher is written again from what `launch.py` taught us. The window and
link code, and their 900 lines of tests, are moved and adapted.

Commands: `t3-sandbox`, which opens a shell in the container, with `--image`, `--recreate`, `--port` and
`--no-browser`; `t3-sandbox window` to reopen the window; and `t3-sandbox clean`,
which keeps threads unless told otherwise.

## The image

DLS's `ubuntu-devcontainer:noble`, plus the pinned sandbox and T3 Code, plus
Python and Node for projects that bring no tools. Codex and Pi are in it too, since
the shell offers them. It has no launcher code in it.

To settle in phase 1: `claude-sandbox`'s installer has a mode for image builds,
and steps its own image repeats when a container starts (the login links and a
namespace check). We have not shown that the published package offers both to
somebody else's image. If not, `claude-sandbox` needs a small change.

## Phases

### 0. Prove the risky parts, with the prototype

- The real window through `podman unshare`, on ws03 and on WSL 2: pairing, links,
  and closing when the server stops.
- **A RHEL 8 host at DLS.** Stop and rethink if this cannot work.
- A devcontainer with features, and a rebuild that keeps its threads.

*Done when* you have done a real piece of work through the window on ws03, in a
project other than `claude-sandbox`.

### 1. Make `claude-sandbox` ready, in betas only

Current `claude-sandbox` users must see no change until `t3-sandbox` has had a lot
of live use. So the T3 work stays **off `main`**: every push to `main`, and a
weekly rebuild, publishes the `latest` image that the launcher uses by default. A
beta version number alone would not protect them.

- Keep the jail's T3 support on `feat/t3`, and tag betas from there as now. A
  beta does not become `latest`, and neither `uvx claude-sandbox` nor the
  installer picks one unless asked.
- Merge `main` into that branch regularly, above all for security fixes, and tag a
  beta each time. Stable releases carry on from `main`.
- Copy the window and link code to the new repository, then remove the T3
  launcher, window, links and image layer from the branch. What is left is the
  jail's T3 profile, `t3-run`, the managed policy, the `WITH_T3` installer and
  their tests.
- Add what the image needs, if anything (see above).

*Done when* a beta has only the jail half, its 27 checks pass for T3, and
`t3-sandbox` can pin it.

### 2. The package, for projects with a devcontainer

- Create the repository, with CI, PyPI publishing and the tests for the contract.
- Move the window and links. Write the launcher.
- Check the container itself, not only its config, for privileges, engine sockets
  and host mounts. The prototype does not do this.
- Check for podman, a browser, a display and the window's namespace **before**
  starting anything, and say plainly what is missing.
- Choose a free port and remember it for the project.

*Done when* a beta from PyPI works on ws03 on the DLS Python template, with
nothing installed but uv, podman and Chrome.

### 3. The image

- Build and publish it, for amd64 and arm64, with the checks run in CI.
- Use it when there is no devcontainer, when the user says no to the project's, and
  for `--image`. Until this phase, no stops the launch, as in the prototype.

*Done when* an empty folder, a project whose devcontainer the user declines, and one
whose devcontainer the launcher refuses all work.

### 4. First release, as a beta

- User documentation and a threat model, which covers the new risk: a
  devcontainer that the agent changed can act on the host.
- A fresh security review of approval and the container checks.
- End the `claude-sandbox t3` betas, and say how to move. Threads are in a volume
  that the new launcher will not find; offer a copy if you want yours kept.

### 5. After a lot of live use

You decide when. Only then merge the jail half to `main`, for a stable
`claude-sandbox` release, and pin that in a stable `t3-sandbox`.

## Not in the first release

Devcontainers that do not run as root, Docker Compose, Docker in place of podman,
and macOS.

## For you to decide

| | Question | My advice | Needed by |
|---|---|---|---|
| 1 | Share the jail as a pinned release, or copy it? | **Decided: share it** | |
| 2 | Which GitHub organisation, and which name? | **Decided: a separate repository, `DiamondLightSource/t3-sandbox`.** Ask T3 Code's authors before a stable release, and say that it is unofficial | |
| 3 | Is `t3-sandbox` still the right name, now that it serves every agent? | **Decided: yes** | |
| 4 | Share the Claude login with `claude-sandbox`? | Yes, with an option for a separate folder | Phase 2 |
| 5 | Refuse devcontainers that do not run as root? | Yes at first; `--image` still works for them | Phase 2 |

## Next step

Phase 0 is done. The prototype works on ws03 (Ubuntu) and on a RHEL 8 host at DLS,
window included, with no root, for `claude-sandbox` and for `ibek`, whose
devcontainer does not have the sandbox: the launcher installed it. Threads survive
a rebuild. On hold: WSL 2 with the new window, and a devcontainer with features.

**Phase 2 comes next, before phase 1.** The prototype runs on the published
`claude-sandbox` 5.4.0b4 with no change to the jail, so the package can pin that.
Trimming `feat/t3` can wait until the new repository has the window code. Pin
T3 Code's version too: the prototype installs the latest, and a newer one could
refuse the beta's managed policy.
