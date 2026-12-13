(adr-codex-own-sandbox)=

# 32. Let Codex's own sandbox run in T3 Code's jail

Date: 2026-12-13

## Status

Accepted. Extends {ref}`ADR 31 <adr-socket-filter>`.

## Context

In every mode but Full access, Codex runs each command under a bwrap of its own.
The jail runs as root without capabilities, and the kernel does not let such a
root map itself into a new user namespace, so that bwrap failed. T3 Code has one
default mode for all agents, so Codex kept Claude's threads out of Auto as well.

## Decision

When `t3-agent` names Codex, T3 Code's jail runs as uid 1000 instead of 0. It is
the same user outside. Nothing else starts this way: not T3 Code with Claude or
Pi alone, nor any agent on its own.

- Only the uid changes. The group stays 0, and a passwd file bound over
  `/etc/passwd` gives uid 1000 the name `root` and root's home, because ssh and
  others look the home up there.
- That jail starts from a copy of bwrap, `/usr/libexec/claude-sandbox/bwrap`,
  which the installer makes. Ubuntu 26.04 has an AppArmor profile for
  `/usr/bin/bwrap`, by its path. It takes every capability from what bwrap
  starts, so a sandbox inside the jail fails there. The host's administrator
  could loosen the profile, but that needs root and affects every bwrap.
- The seccomp filter of every jail refuses the kernel's key calls. Keys belong to
  the user and not to a namespace, and a sandbox inside the jail can mount a
  `/proc` that lists them.

## Consequences

- Auto is T3 Code's default for new threads whichever agents are on.
- On Ubuntu 26.04 that jail goes without the profile, a layer that the sandbox
  never relied on: Ubuntu 24.04 does not load it by default. Codex still
  runs `/usr/bin/bwrap` for its commands, so they are under it. All other jails
  keep it.
- The copy is as old as the installation. Rebuild the image, or run the installer
  again, after an update of bwrap.
- A host that allows no user namespaces at all inside a container still refuses.
  Codex then needs Full access.
- Programs in that jail that insist on uid 0 fail.
- A command can now start a working sandbox of its own. It cannot change the
  jail's mounts or routes from there: battery check 26 tries.
- `claude-sandbox codex` still runs as root, so its own sandbox still cannot
  start there. Its `/proc` is the container's, which would have to change too.
- Programs that use kernel keys do not work in a session, such as Kerberos with
  a `KEYRING:` cache.
