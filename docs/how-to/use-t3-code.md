# Use T3 Code

[T3 Code](https://github.com/pingdotgg/t3code) is a graphical front end for
Claude Code. It has two parts. A server starts Claude, terminals, project
scripts and git; a browser page shows them. The server has no sandbox of its own, so
claude-sandbox runs the whole server in the jail, and everything it starts
inherits the jail. The page is opened outside, with no X11 access for the agent.

```{warning}
Experimental. The published image has T3 Code from 5.4.0-beta.1; until a full
release, name that image yourself, as below.
```

## Install the server

The host launcher needs an image that has T3 Code:

```bash
export CLAUDE_SANDBOX_IMAGE=ghcr.io/diamondlightsource/claude-sandbox:5.4.0-beta.1
```

or build one from a clone, where `T3_VERSION` pins a release:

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
WITH_T3=1 uvx claude-sandbox install
```

## Start it

From your project on the host:

```bash
claude-sandbox t3
```

This starts the server on `127.0.0.1:3773` and prints a pairing code. Open
`http://127.0.0.1:3773` in a browser and type the code in the first time.
T3 Code opens with the folder you started from as a project. Ctrl-C stops the
server.

```{warning}
The agent controls what the page shows, and a normal browser will do what the
page asks. It can reach your internal network: an image link is enough to send
a request to a lab device. It also sends a page on one `127.0.0.1` port the
cookies of the others, so one project's agent could take over another project's
T3 Code server, or a notebook server you are logged in to. Use a separate
browser profile for each project, with nothing else open in it. The network
part holds for T3 Code's desktop app too.
```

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
but Claude. The server does not start without a policy file. If an
administrator already has a policy there, the installer leaves it and warns.

## What is kept

Claude's login is the shared one. T3 Code's own threads, settings and worktrees
are in `~/.t3` in the project's container, and are lost with `--recreate`. An
agent can change them, as it can change `~/.claude`, so a bad session can
affect later ones in the same project, still inside the jail.

## On Windows

Run `claude-sandbox t3` inside WSL 2, as on any Linux machine. WSL normally
forwards its loopback ports to Windows, so a Windows browser can open the page,
with the warning above.
