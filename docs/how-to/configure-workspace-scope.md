# Give the sandbox access to extra folders

Claude can **read** anything in the container except its home directory. It
can **write** only to the folder it starts in and to any `allow-write`
paths. Additional folders you mount into the container are readable by
Claude, so mount only what the project needs.

## If you start Claude with `claude-sandbox`

Run these in a normal terminal on your workstation, in the project
folder:

```bash
claude-sandbox --recreate --mount ~/src/shared-lib       # read-only
claude-sandbox --recreate --mount-rw ~/src/other-repo    # writable
claude-sandbox --recreate --peers                        # the project's parent
```

Each `--recreate` starts from the options you give it, so pass every mount
you need in one command:

```bash
claude-sandbox --recreate --mount ~/src/shared-lib --mount-rw ~/src/other-repo
```

`--mount-rw` makes the folder writable in the container and in the
sandbox. You don't need to add an `allow-write` line yourself.

`--peers` mounts the project's parent folder, so you can enter sibling
projects from `claude-sandbox shell` and start Claude there. Claude can
read the siblings, including their secrets, but can write only where it
starts. The parent mount is skipped when it would expose your home directory.
Peers are off by default. If an older container still mounts the
parent, `claude-sandbox` warns you; recreate it to drop the mount.

Mounts are fixed when the container is created, so changing them needs
`--recreate`. Recreating loses anything you installed in the container,
your GitHub or GitLab logins and your edits to `/etc/claude-sandbox.conf`.
Your project files, Claude settings and cached downloads are kept.

### Mount part of an automounted tree

Claude refuses to start when an automount point (an `autofs` mount, such as
`/dls` or `/dls_sw` at DLS) is visible inside the sandbox. A share the
automounter mounts there later arrives writable, even through a read-only
bind, so `--mount /dls` would let Claude write to beamline storage.
Mount the subfolder you need instead:

```bash
claude-sandbox --recreate --mount /dls/i15/data/2026    # not --mount /dls
```

If the automount point is your project's parent, mounted by `--peers`,
recreate with `--no-peers`.

An automount point under a `--mount-rw` or `allow-write` path is
allowed if it is mounted read-write, because you asked for that tree to be
writable.

## If you use a devcontainer

Mount the folder in `devcontainer.json` as usual, but not under the
container's home directory, which the sandbox hides. Claude can then read
it. To make it writable, add an `allow-write` line to
`/etc/claude-sandbox.conf` from an ordinary VS Code terminal, then start
Claude again:

```ini
allow-write = /workspaces/sibling-project
```

Use absolute paths that already exist in the container. Missing paths
are skipped. The edit lasts until the devcontainer is rebuilt or the
sandbox is reinstalled. To keep it, put it in your [team setup](sandbox-a-team-devcontainer.md).

## Widen the writable root

To make a whole folder of projects writable, not just the one Claude
starts in, add this to `/etc/claude-sandbox.conf` from
`claude-sandbox shell` or a VS Code terminal, then start Claude again:

```ini
workspace-root = /workspaces
```

:::{warning}
This lets Claude write to every project under that folder, including
their Git hooks and settings. Prefer one `allow-write` line per folder you
need. If you start Claude with `claude-sandbox`, the folder must already be
mounted writable, for example with `--mount-rw` or `--peers`.
:::

## Expose a Unix socket

An `allow-write` path can be a Unix socket. Exposing a socket gives
Claude access to the API behind it, not just the socket file.

**Do not expose the host's Podman or Docker socket.** It lets Claude
start containers that mount the host, which escapes the sandbox.
If a container engine is essential, use a dedicated disposable engine whose
account and data hold nothing sensitive. Bind only its socket, not its whole
runtime directory, which may also contain SSH or keyring sockets.

A client may also need an environment variable such as `DOCKER_HOST`;
see [Pass environment variables](pass-environment-variables.md).

See [Configuration](../reference/configuration.md) for the complete key list.
