# Allow access to machines on your network

Agents cannot reach machines on your local network by default. The network
jail blocks private, link-local and connected networks, and the cloud
metadata addresses, while allowing internet access and DNS. Routes your host
or VPN adds for internal networks are not carried into the jail. Ordinary
container shells are not jailed; only agents are.

To let agents reach one machine, allow its IP address. The steps are the same
for the prebuilt container and your own devcontainer.

## Allow a machine's IP address

1. Open a shell outside the agent. With the prebuilt container, run
   `claude-sandbox shell` in the project folder. In your own devcontainer,
   open an ordinary VS Code terminal.
2. Open the config in an editor, for example `vim /etc/claude-sandbox.conf`,
   and add one line per machine, with a bare IP address (no `/24` or other
   range):

   ```ini
   allow-ip = 172.23.1.3
   ```

3. Start a new agent. Running agents keep the access they started with.

The agent cannot change this file itself: it is read-only inside the sandbox.

Your edit lasts until the container is recreated: with the prebuilt
container, by `claude-sandbox --recreate` or `claude-sandbox clean`; with your
own devcontainer, by a rebuild. Then the file returns to the shipped
defaults, and you add the line again if the project still needs it.

:::{warning}
An `allow-ip` line opens the whole machine to the agent, not just one
service on it. Allow only the machines the project needs, and review the list
when you recreate the container.
:::

:::{note} DLS: Diamond GitLab
The shipped config includes `allow-ip = 172.23.143.237` for Diamond GitLab.
Keep that line if you replace the config and need forge access.
Authentication alone does not make a blocked internal IP reachable.
:::

### The same setting for every project (advanced)

With the prebuilt container you can instead keep the config in
`~/.config/claude-sandbox.conf` on the host. The launcher mounts it read-only
at `/etc/claude-sandbox.conf` in **every** project container, so it is a
baseline for all your projects. Set `CLAUDE_SANDBOX_CONF` on the host to use
a different file.

The file replaces the image's defaults. The easiest start is a copy of the
container's `/etc/claude-sandbox.conf`. Keep at least the shipped lines you
need:

```ini
allow-write = /cache
allow-ip = 172.23.143.237   # Diamond GitLab
local-model-port = 1920
```

While it is mounted, `/etc/claude-sandbox.conf` is read-only in the container
too, and edits from `claude-sandbox shell` fail: use one route or the other.
Anything you add there is open in every project, so add to it sparingly.

Recreate existing containers after creating the file. Later edits apply on
the next agent launch; recreate if your editor replaces the mounted file.
See [Configuration](../reference/configuration.md) for all keys.

## Reach services on the host's loopback

Use a relay port for services on `127.0.0.1`; `allow-ip` does not route
loopback into the jail:

```ini
local-port = 5432
```

The shipped `local-model-port = 1920` relays lllm2's API for every agent
and enables Pi's model discovery. Other ports use repeatable `local-port`
lines. Every relayed port exposes the whole service behind it.

The outer container must share the service's network namespace. The PyPI
launcher uses host networking by default; `--bridge` prevents its loopback
from reaching host-local services. A custom devcontainer needs host networking
when the service runs on the host.

## Let a browser login reach the agent

A callback relay lets a host browser reach a login server inside the agent's
private loopback. Enable only the fixed ports you need:

```ini
callback-port = 53692   # Pi's Claude subscription login
callback-port = 1455    # Codex browser login
```

The shipped examples are commented out. Ports cannot overlap
`local-port` or `local-model-port`. If a host port is already occupied,
the session warns and skips that relay; use the provider's paste-code,
callback-URL or device-login alternative where available.

The browser must reach the outer container's loopback. For a remote machine,
forward the port through your editor or SSH. Claude Code's variable callback
port uses its code-paste flow instead of a fixed relay.

## A note on Channel Access for Claude

:::{warning} DLS: Channel Access needs unicast
LAN broadcast discovery does not cross the agent's private network namespace.
Set `EPICS_CA_ADDR_LIST` to the device IPs, forward it with
[pass-env](pass-environment-variables.md), and allow each IP with `allow-ip`.
Ordinary shells in a host-network container retain broadcast access.
:::

## Set up the jail in your own devcontainer

The prebuilt container needs none of this. The PyPI launcher supplies
`/dev/net/tun` automatically. For your own devcontainer, add this run
argument and rebuild:

```json
"runArgs": ["--device=/dev/net/tun"]
```

Missing tun, pasta or namespace support makes agent launch fail closed.
The install, the published image's start and `claude-sandbox doctor` warn
about a missing `/dev/net/tun` earlier, while the jail is on.
Use rootless Podman: rootful Docker cannot host the default jail.

The devcontainer's base image must also have `passt` 0.0~git20230908 or
later. Debian 12's (0.0~git20230309, in `node:22-slim` and other bookworm
images) fails twice. It installs `pasta` as a symlink to `passt`, so on a
host that enforces AppArmor, as Ubuntu hosts do, the profile for `passt`
confines it, and it cannot attach to the agent's namespace. Where it does
attach, it sets up a broadcast route that the jail's route check refuses.
bookworm-backports has no newer `passt`. Ubuntu 24.04 (0.0~git20240220)
and Debian 13 (0.0~git20250503) images work, for example
`node:22-trixie-slim` in place of `node:22-slim`. The install and
`claude-sandbox doctor` warn about an older `passt` while the jail is on,
and the launch refuses and names the cause.

See [Configuration](../reference/configuration.md) for all keys and overrides,
and the [threat model](../explanations/threat-model.md#the-egress-jail-and-the-native-sandbox)
for what the jail does and does not protect.
