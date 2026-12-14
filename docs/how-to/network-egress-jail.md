# Allow access to machines and devices on your network

Claude can reach the internet, but not machines on your local network.
Your own terminals in the container are not restricted. Only Claude, and
the other agents claude-sandbox runs (Codex and Pi), are.

To let Claude reach a machine, allow its IP address. The steps are the
same whether you start Claude with `claude-sandbox` or use a devcontainer.

## Allow a machine's IP address

1. Open a terminal outside Claude's sandbox. If you start Claude with
   `claude-sandbox`, run `claude-sandbox shell` in the project folder. If
   you use a devcontainer, open a VS Code terminal.
2. Open the config in an editor, for example `vim /etc/claude-sandbox.conf`,
   and add one line per machine. Give a single IP address, not a range
   such as `/24`:

   ```ini
   allow-ip = 172.23.1.3
   ```

3. Start Claude again. A running Claude keeps the access it started with.

Claude can't change this file, because it is read-only inside the sandbox.

Your edit lasts until the container is replaced. If you start Claude with
`claude-sandbox`, that happens on `claude-sandbox --recreate` or
`claude-sandbox clean`. If you use a devcontainer, it happens on a rebuild.
The file then goes back to its starting config, so add the line again if
the project still needs it.

:::{warning}
An `allow-ip` line opens the whole machine to Claude, not just one
service on it. Allow only the machines the project needs, and review the list
when you recreate the container.
:::

:::{admonition} DLS: Diamond GitLab
:class: note

The shipped config already allows Diamond GitLab
(`allow-ip = 172.23.143.237`). If you write your own starting config
(below), keep that line. Logging in to GitLab does not open its IP.
:::

### The same setting for every project (advanced)

If you start Claude with `claude-sandbox`, you can also keep a starting config in
`~/.config/claude-sandbox.conf` on the host. Each new project container
copies it to `/etc/claude-sandbox.conf` when it is created, in place of the
image's defaults. You can still edit the copy from `claude-sandbox shell` as
above. Set `CLAUDE_SANDBOX_CONF` on the host to use a different file.

It replaces the defaults, so start with the shipped lines you still need
and add yours below them:

```ini
allow-write = /cache
allow-ip = 172.23.143.237   # Diamond GitLab
local-model-port = 1920
```

Anything you add there is open in every new project, so add to it
sparingly. Changes to the host file reach a project only when you recreate
its container.

## Reach services on the host's loopback

A service that listens only on `127.0.0.1` needs a `local-port` line,
not `allow-ip`:

```ini
local-port = 5432
```

Claude then reaches it on its own `127.0.0.1:5432`. Add one line per
port. The whole service on that port is open to Claude.

The shipped config already has `local-model-port = 1920`, for a local
model served by lllm2 (see
[Run Pi against a local model](pi-with-a-local-model.md)).

This works only when the container shares the host's network. Containers
made by `claude-sandbox` do, unless you created them with `--bridge`. A
devcontainer needs `--net=host` in its `runArgs` when the service runs on
the host.

## Let a browser login reach the agent

Claude Code's own login doesn't need this, because it gives you a code to
paste. Pi's and Codex's browser logins send the browser back to a fixed
port inside the sandbox. To let that through, enable only the ports you
need:

```ini
callback-port = 53692   # Pi's Claude subscription login
callback-port = 1455    # Codex browser login
```

The shipped config has these lines commented out. A port can't also be a
`local-port` or `local-model-port`. If the port is already in use, the
session warns and skips it. Use the tool's paste-code or device-login
option instead.

The browser must reach the container's `127.0.0.1`. If the container runs
on another machine, forward the port with VS Code or SSH.

## Reach EPICS Channel Access

:::{admonition} DLS: use a read-only CA gateway
:class: note

Channel Access finds PVs by broadcast, and broadcasts can't leave
Claude's private network. Point it at a read-only CA gateway instead, which
it reaches as a name server. Allow the gateway's IP and
[forward](pass-environment-variables.md) the CA variables:

```ini
allow-ip = 172.23.240.13
pass-env = EPICS_CA_NAME_SERVERS, EPICS_CA_AUTO_ADDR_LIST
```

Then set them in the terminal where you start Claude (for example
`claude-sandbox shell`):

```bash
export EPICS_CA_NAME_SERVERS=172.23.240.13
export EPICS_CA_AUTO_ADDR_LIST=NO
```

For a worked example, see the
[builder2ibek](https://github.com/epics-containers/builder2ibek)
devcontainer's `.devcontainer/claude-sandbox.conf`. Your own terminals in
the container still use broadcast as normal.
:::

See [Configuration](../reference/configuration.md) for all keys and overrides,
and the [threat model](../explanations/threat-model.md#the-egress-jail-and-the-native-sandbox)
for what these network limits do and do not protect.
