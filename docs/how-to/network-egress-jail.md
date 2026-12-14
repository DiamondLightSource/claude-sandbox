# Allow access to machines and devices on your network

Agents can reach the internet, but not machines on your local network.
Ordinary shells in the container aren't restricted; only agents are.

To let agents reach one machine, allow its IP address. The steps are the same
whether you start Claude with `claude-sandbox` or use a devcontainer.

## Allow a machine's IP address

1. Open a shell outside the agent. If you start Claude with
   `claude-sandbox`, run `claude-sandbox shell` in the project folder. If you
   use a devcontainer, open an ordinary VS Code terminal.
2. Open the config in an editor, for example `vim /etc/claude-sandbox.conf`,
   and add one line per machine, with a bare IP address (no `/24` or other
   range):

   ```ini
   allow-ip = 172.23.1.3
   ```

3. Start a new agent. Running agents keep the access they started with.

The agent cannot change this file itself: it is read-only inside the sandbox.

Your edit lasts until the container is replaced: by
`claude-sandbox --recreate` or `claude-sandbox clean` if you start Claude with
`claude-sandbox`, or by a rebuild if you use a devcontainer. Then the file
goes back to its starting config, and you add the line again if the project
still needs it.

:::{warning}
An `allow-ip` line opens the whole machine to the agent, not just one
service on it. Allow only the machines the project needs, and review the list
when you recreate the container.
:::

:::{admonition} DLS: Diamond GitLab
:class: note

The shipped config includes `allow-ip = 172.23.143.237` for Diamond GitLab.
Keep that line if you replace the config and use Diamond GitLab.
Authentication alone does not make a blocked internal IP reachable.
:::

### The same setting for every project (advanced)

If you start Claude with `claude-sandbox`, you can also keep a starting config in
`~/.config/claude-sandbox.conf` on the host. Each new project container
copies it to `/etc/claude-sandbox.conf` when it is created, in place of the
image's defaults. You can still edit the copy from `claude-sandbox shell` as
above. Set `CLAUDE_SANDBOX_CONF` on the host to use a different file.

Because it replaces the defaults, the easiest start is a copy of a
container's `/etc/claude-sandbox.conf`. Keep at least the shipped lines you
need:

```ini
allow-write = /cache
allow-ip = 172.23.143.237   # Diamond GitLab
local-model-port = 1920
```

Anything you add there is open in every new project, so add to it
sparingly. Changes to the host file reach a project only when you recreate
its container.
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

:::{admonition} DLS: use a read-only CA gateway
:class: note

Channel Access finds PVs by broadcast, and broadcasts can't leave the
agent's private network. Point it at a read-only CA gateway instead, which
it reaches as a name server. Allow the gateway's IP and
[forward](pass-environment-variables.md) the CA variables:

```ini
allow-ip = 172.23.240.13
pass-env = EPICS_CA_NAMESERVERS, EPICS_CA_AUTO_ADDR_LIST
```

Then set them in the shell that starts the agent:

```bash
export EPICS_CA_NAMESERVERS=172.23.240.13
export EPICS_CA_AUTO_ADDR_LIST=NO
```

The [builder2ibek](https://github.com/epics-containers/builder2ibek)
devcontainer allows the gateway this way, in its
`.devcontainer/claude-sandbox.conf`, which `postCreate.sh` installs to
`/etc/claude-sandbox.conf`. Ordinary shells in a host-network container
still have broadcast access.
:::

See [Configuration](../reference/configuration.md) for all keys and overrides,
and the [threat model](../explanations/threat-model.md#the-egress-jail-and-the-native-sandbox)
for what the jail does and does not protect.
