# Threat model

The sandbox limits what Claude can reach when a mistake, or instructions
hidden in a file or web page, lead it to run commands you didn't want. The
other agents claude-sandbox runs, Codex and Pi, get the same sandbox. It
works the same whether you start Claude with `claude-sandbox` or use a
devcontainer.

## What it protects

By default the sandbox stops Claude from:

- Reading secrets from environment variables, home directories or token stores.
- Driving the host IDE or desktop through IPC, runtime or X11 sockets.
- Gaining root through setuid programs, capabilities or terminal input.
- Reaching internal services and lab devices on your network.

[Locked-down defences](../reference/locked-down-defences.md) maps the controls
to their implementation and verification checks.

You are trusted. Running Claude's own program directly, rather than through
claude-sandbox, or changing the container's configuration bypasses the
sandbox. The sandbox cannot contain kernel or driver exploits, so keep the
host patched.

## What remains accessible

Claude can read and change its workspace, use its own login and any
GitHub or GitLab tokens you give it, and reach the internet. Tool caches,
shared skills and the paths, services and devices you allow are also
exposed. See [Deliberately exposed](../reference/deliberately-exposed.md)
for the path list.

A compromised session can change its own settings and skills. Skills in
`~/.agents/skills` are shared with other agents and projects, so a change
there carries over to them. Review those files after a session you don't
trust.

Custom mounts and tools can introduce credentials outside the masked paths.
Claude can read `~/.local/share` and `~/.cache`, so don't store
credentials there. Check anything you add to the container.

## What a session leaves behind

The sandbox contains Claude while it runs, not the files it leaves
behind. Packages in the venv, Git hooks, `.git/config`, Makefiles, test
fixtures and editor tasks can all run later, outside the sandbox, when you
run `uv run`, `pytest`, `make`, `git commit` or a VS Code task. Treat a
session's changes like an unreviewed contribution. Review them before you
run project code outside the sandbox, and check `.git/hooks`, which never
shows in a diff.

If you use a devcontainer, put the project venv after the system
directories on `PATH`, as `claude-sandbox` does (`PATH=$PATH:/opt/venv/bin`).
If the venv comes first, a program Claude left there can replace a system
command in your own terminals. See
{ref}`ADR 28 <adr-review-what-a-session-leaves>`.

## Keep secrets out of the project

A `.env` file or credential in the project is readable by Claude. The
sandbox cannot hide project contents while allowing Claude to work on them.

Read-only mounts prevent edits, not disclosure. Enabling `--peers` makes
sibling checkouts readable too, including any secrets they contain.

## GitHub and GitLab tokens

Claude can use a GitHub or GitLab token for anything its permissions
allow. The sandbox cannot distinguish an intended push from an unwanted
one.

Use a short-lived token restricted to the project, with only the permissions
needed. Omit workflow and administrative permissions unless the task requires
them. The login helpers keep tokens out of shell history but do not
enforce their scope.

If a project needs no GitHub or GitLab access, add `no-forge` to
`/etc/claude-sandbox.conf`. Edit it from `claude-sandbox shell` or a
devcontainer terminal. See
[Log in to GitHub or GitLab](../how-to/authenticate-with-forges.md) for token
permissions and the no-push setup.

## The egress jail and the native sandbox

By default the sandbox blocks private and link-local addresses, including
cloud metadata services, so Claude cannot reach machines on your local
network. It can still reach the gateway, DNS, and any address you add with
`allow-ip`. The sandbox checks these rules before Claude starts and
refuses to launch if they are wrong. A loopback relay opens the whole
service on its port, not just one endpoint.

Claude can also open only ordinary network and local sockets, so it
cannot reach devices over CAN, Bluetooth or raw packets
({ref}`adr-socket-filter`).

This limits lateral movement to internal hosts and lab devices. It does not
filter internet domains or prevent uploading readable data to the internet.
If that is required, apply an egress policy at the container boundary.
Claude Code's native domain controls are a separate layer; they do not replace
this sandbox's credential isolation or IP-based lab-device access rules.

If the tools it needs are missing, the sandbox refuses to start rather
than run without these rules. `CLAUDE_SANDBOX_EGRESS_JAIL=0` turns the
network rules off. `claude-sandbox shell` and devcontainer terminals are not
restricted. See
[Allow access to machines and devices](../how-to/network-egress-jail.md).

## Device access

No devices are passed in by default. `--device` gives every process in
Claude's session access to that device, including downloaded tools and
project scripts. The sandbox does not protect against driver bugs, a device
being overloaded, or what the device does. A raw disk device gets round the
file restrictions entirely.

Enable only the devices the workload needs. See
[Devices](../how-to/use-the-container-image.md#devices).
