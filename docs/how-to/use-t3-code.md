# Use T3 Code

[T3 Code](https://github.com/pingdotgg/t3code) is a graphical front end for
Claude Code. It has two parts. A server starts Claude, terminals, project
scripts and git; a window shows them. The server has no sandbox of its own, so
claude-sandbox runs the whole server in the jail, and everything it starts
inherits the jail. The window stays outside, with no X11 access for the agent.

```{warning}
Experimental. It is in the beta releases only, so name the version, as below.
```

## Install the server

The published image has T3 Code from 5.4.0-beta.1. A launcher uses the image of
its own version:

```bash
uvx claude-sandbox@5.4.0b2 t3
```

If `CLAUDE_SANDBOX_IMAGE` is set, the launcher uses that image instead, so unset
it. The commands below leave out `uvx` and the version.

You can also build the image from a clone, where `T3_VERSION` pins a release:

```bash
podman build --target claude-sandbox --build-arg WITH_T3=1 -t claude-sandbox:t3 .
export CLAUDE_SANDBOX_IMAGE=localhost/claude-sandbox:t3
```

T3 Code does nothing there until you run `claude-sandbox t3`. If the project
already has a container, recreate it once. That drops its forge logins:

```bash
claude-sandbox --recreate t3
```

In your own devcontainer T3 Code is opt-in:

```bash
WITH_T3=1 uvx claude-sandbox@5.4.0b2 install
```

## Start it

From your project on the host:

```bash
claude-sandbox t3
```

This starts the server on `127.0.0.1:3773`, and opens its window once it is
ready. The server prints a pairing code: type it in the window the first time.
T3 Code opens with the folder you started from as a project.

Closing the window leaves the server running. To open it again, run
`claude-sandbox t3-browser` from the project's folder in another terminal.
Stopping the server with Ctrl-C closes the window, however it was opened. To
start the server alone, use `claude-sandbox t3 --no-browser`. It also runs
alone, and says so, where there is no local display or Chromium-based browser.

```{warning}
T3 Code offers the home folder for new projects. In the jail that is temporary:
a project made there is deleted when the server stops. Work in the project that
is already listed. For another one, start a server in its folder.
```

One container runs one server. The launcher gives each project its own
container, so a second project needs only another port; in a devcontainer that
holds several projects, stop one server before starting the next. The server
refuses a port that is in use:

```bash
claude-sandbox t3 --port 3774
```

It needs the launcher's default host networking: with `--bridge` the port is the
container's own, and the browser cannot reach it.

## Codex and Pi

T3 Code runs Claude only, until you name the others in `claude-sandbox.conf`:

```ini
t3-agent = codex
t3-agent = pi
```

- **With the host launcher,** that is `~/.config/claude-sandbox.conf`. Run
  `claude-sandbox --recreate t3` afterwards: a container takes a new file only
  when it is created. Your threads are kept, but forge logins must be re-done.
  The file replaces the image's settings, so
  [keep the defaults you need](use-the-container-image.md#configure-the-sandbox).
- **In your own devcontainer,** it is `/etc/claude-sandbox.conf`; see
  [how to keep it across rebuilds](sandbox-a-team-devcontainer.md). Then restart
  `t3`.

Sign in first with `claude-sandbox codex` or `claude-sandbox pi`: a sign-in that
returns to a local port cannot finish from T3 Code's window.

```{warning}
Agents in one T3 Code server share one jail. Each can read and change the
others' logins, settings and history, and send them to the open internet. On
their own, `claude-sandbox claude`, `codex` and `pi` see only their own.
```

- T3 Code greys out or hides an agent that is off. In its terminal, `codex` and `pi` then
  refuse, with the line to add.
- With Codex on, T3 Code also uses it for thread titles and commit messages, in
  Claude's threads too. **Text generation model** in its settings changes that;
  source control has a setting of its own.
- Pi is also off in T3 Code's own settings: turn it on under **Settings →
  Providers**.
- In every mode but Full access, Codex wraps each command in a sandbox of its
  own, with no network. So that it can start, T3 Code's jail runs as uid 1000
  when Codex is on, though its name is still `root`. That holds for Claude's
  threads too.
- Some hosts refuse a sandbox inside the jail, Ubuntu 26.04 among them. Codex's
  commands then fail: set its threads to **Full access**, which is still inside
  the jail. `claude-sandbox verify --agent t3` says `refused` at check 26 there.
- Pi has no Auto mode. Unless you choose another, its threads start in
  **Supervised**, which asks before each action.

## Permissions

New threads start in **Auto**: the agent's own auto mode approves routine
actions, and may ask you about others. T3 Code's own default, **Full access**,
asks about nothing. The jail is the same in both. (In 5.4.0-beta.2 threads start
in Full access when Codex is on, and Codex works in no other mode.)

- For one thread, click the mode under the message box or, once the thread has
  started, the model's name and then the mode. Ctrl+Shift+A opens either.
- For new threads, change **Permissions** under **Settings → Threads → New
  threads**.

Where Claude's settings or the model do not allow auto mode, T3 Code asks about
each action instead.

## Why a separate window

The agent controls what the page shows, and a normal browser can reach your
internal network: an image link is enough to send a request to a lab device.
The window is Chrome, Chromium or Edge in a network namespace that holds
only the server's port. `claude-sandbox` checks the namespace before each
launch and opens nothing if the check fails. Each project has a browser profile
of its own, so your cookies and passwords, and other projects', are not in it.

- Links to other sites do not open in it. It shows the whole address in a window
  of its own, and opens it in your normal browser only if you agree. The agent
  can write any link, or have the page follow one by itself, so read the address
  first. The warning about internal addresses is only a hint: a public-looking
  name can lead to an internal one. Each time you cancel, links do
  nothing for a while: 3 seconds at first, a minute at most.
- Links that start another program, such as `mailto:`, do nothing.
- It saves no downloads: a page could otherwise put a file in your home without
  asking. Have the agent write the file in the project instead.
- Set `CLAUDE_SANDBOX_BROWSER` to choose the browser. Firefox is not supported.
- It opens only on the server that this project's container runs, so run
  `t3-browser` from the same folder. For a server in your own devcontainer, add
  `--any-server`, after checking that the port is that server's.
- It needs unprivileged user namespaces. Ubuntu 24.04 refuses them to most
  programs by default, though podman works there. An administrator can allow them
  with `sysctl kernel.apparmor_restrict_unprivileged_userns=0`, which lifts that
  protection for every program on the machine. Without it, the server runs
  alone.
- The display must be local. An X11 display forwarded over SSH is a network
  connection, which the namespace does not have.

```{warning}
Nothing stops you opening `http://127.0.0.1:3773` in your normal browser, or
in T3 Code's desktop app. Both can reach your internal network on the page's
behalf. A normal browser also sends a page on one `127.0.0.1` port the cookies
of the others, so one project's agent could take over another's T3 Code server,
or a notebook server you are logged in to.
```

## Where it works

T3 Code finds its own processes by number, so its jail needs a `/proc` of its
own. The kernel refuses one inside a container whose `/proc` is partly masked,
which is podman's default. So `claude-sandbox t3` creates the project's container
without those masks, and the jail applies them itself, to every agent in that
container. A container made by another command keeps podman's masks, so
`claude-sandbox t3` stops there and asks for `claude-sandbox --recreate t3`.

In your own devcontainer, with podman, add this to `runArgs`:

```json
"--security-opt=unmask=/proc/*"
```

It is tested on Ubuntu 24.04 and WSL 2 with rootless podman. Docker is not
supported on the host.

## What the policy turns off

`/etc/t3code/policy.json` is owned by root and read-only in the jail. It turns
off T3 Connect, LAN and Tailscale access, linked environments, the preview
tunnel, webhooks, telemetry, self-update, agent browser tools, and every agent
but Claude and those that [`t3-agent` names](#codex-and-pi). Each can run only as
the sandbox installed it. The server does not start without a policy file. If an
administrator already has a policy there, the installer leaves it and warns, and
it decides which agents T3 Code offers.

## What is kept

Claude's login is the shared one. T3 Code's own threads, settings and worktrees
are in `~/.t3`. `claude-sandbox t3` keeps that folder on a volume of the
project's own, so it survives `--recreate`. The host's `~/.t3` is never used, and
other projects' sandboxes cannot read the volume. To work on several
repositories with one list of threads, start T3 Code in the folder that holds
them.

Worktrees that T3 Code makes are in `~/.t3` too, so git on the host cannot see
their files and lists them as prunable. Do not run `git worktree prune` there
while you want them. `git gc` also drops the entry of a worktree left unused for
three months; `git config gc.worktreePruneExpire never` in the project stops that.

An agent can change `~/.t3`, as it can change `~/.claude`, so a bad session can
affect later ones in the same project, still inside the jail. To start afresh:

```bash
claude-sandbox --reset-t3 t3
```

```{warning}
That also deletes uncommitted work in worktrees that T3 Code made, because
their files are in `~/.t3`. Commits are safe in the project's own `.git`. Run
`git worktree prune` afterwards, to free the branches they had checked out.
```

`claude-sandbox clean` removes the container and keeps the volume. It lists the
volumes whose container is gone, with the command that deletes each.

In your own devcontainer, mount a volume at `/root/.t3` to keep it across a
rebuild.

## On Windows

Run `claude-sandbox t3` inside WSL 2, as on any Linux machine: the window opens on
the Windows desktop through WSLg, on its Wayland display because windows on its
X11 one may not resize. Install Chrome or Edge inside WSL; the
launcher cannot confine a Windows browser. WSL normally forwards its loopback ports
to Windows, so the warning above covers Windows browsers too.
