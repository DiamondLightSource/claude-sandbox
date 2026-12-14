# Give the sandbox access to extra folders

An agent can **read** everything the container can see, except your home
directory. The sandbox replaces that with an empty one and brings back only
the agent's own state, tool caches and forge tokens (listed in
[Deliberately exposed](../reference/deliberately-exposed.md)). Apart from
those, it can **write** only to the folder it starts in, plus any
`allow-write` paths in `/etc/claude-sandbox.conf`.

So mounting a folder into the container is itself a grant: once it is
there, every agent can read it. Mount only what the project needs.

## With the prebuilt container

Add folders from the host, in the project folder:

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

`--mount-rw` makes the folder writable in the container and in the sandbox;
the launcher adds the `allow-write` entry itself, so you do not edit the
config.

`--peers` mounts the project's parent folder, so you can enter sibling
projects from `claude-sandbox shell` and start agents there. Each agent can
read the siblings, including their secrets, but can write only where it
starts. The parent mount is skipped when it would expose your home directory.
Peers are off by default. Containers created by 4.4.0 keep its old default
parent mount until recreated; `--no-peers` explicitly selects the new
default.

Mounts are fixed when the container is created, so changing them needs
`--recreate`. Recreating removes packages you installed in the container,
your GitHub or GitLab logins and your edits to `/etc/claude-sandbox.conf`;
project files, agent settings and cached
downloads are kept.

### Automounted trees

Agents refuse to start when an automount point (an `autofs` mount, such as
`/dls` or `/dls_sw` at DLS) is visible inside the sandbox. A share the
automounter mounts there later arrives writable, even through a read-only
bind, so `--mount /dls` would let the agent write to beamline storage.
Instead, mount the subfolder you need rather than a folder above the
automount points:

```bash
claude-sandbox --recreate --mount /dls/i15/data/2026    # not --mount /dls
```

If the automount point is your project's parent, mounted by `--peers`,
recreate with `--no-peers`.

An automount point that is mounted read-write, at or under a `--mount-rw` (or
`allow-write`) path, is allowed: you asked for that tree to be writable. The
project directory does not count.

## In your own devcontainer

Mount the folder in `devcontainer.json` as you normally would, outside the
container's home directory (which the sandbox hides); agents can then read
it. To make it writable, add an `allow-write` line to
`/etc/claude-sandbox.conf` from a VS Code terminal (outside the agent), and
start a new agent:

```ini
allow-write = /workspaces/sibling-project
```

Paths must be absolute and already exist in the container; missing paths are
skipped. The edit lasts until the devcontainer is rebuilt; to keep it, use
your [team setup](sandbox-a-team-devcontainer.md).

## Widen the writable root

`workspace-root = /workspaces` in `/etc/claude-sandbox.conf` makes the
whole folder writable instead of only the one the agent starts in.

:::{warning}
This lets every agent write to every project under that folder, including
their Git hooks and settings. Prefer one `allow-write` line per folder you
need. With the prebuilt container it can only widen within paths the
container already has writable.
:::

## Sockets grant access to services

An `allow-write` path can be a Unix socket. Exposing a socket grants the
agent access to the API behind it, not just the socket file.

**Do not expose the host's Podman or Docker socket.** It lets the agent
create containers with host mounts and escape the sandbox's restrictions.
If a container engine is essential, use a dedicated disposable engine whose
account and data hold nothing sensitive. Bind only its socket, not its whole
runtime directory, which may also contain SSH or keyring sockets.

A client may also need an environment variable such as `DOCKER_HOST`;
see [Pass environment variables](pass-environment-variables.md).

See [Configuration](../reference/configuration.md) for the complete key list.
