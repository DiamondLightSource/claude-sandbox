"""The shadow: what runs when a user types ``claude``, ``codex`` or ``pi``.

The three-line bash shim at ``/usr/local/bin/<agent>`` execs the root-owned
interpreter with ``-I`` and lands in ``main`` below (ADR 26). Read top to
bottom: ``run`` is the order a launch happens in, and each step is a
function just below it.

This module adds no bind and no environment to the bwrap argv; ``bwrap.py``
builds all of it. The egress jail is ``jail.py``.

Standard library only: this module is on the launch path (ADR 26).
"""

import glob
import os
import re
import shlex
import signal
import socket
import stat
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from errno import ENOENT
from types import FrameType
from typing import NoReturn

from . import jail, seccomp
from .bwrap import (
    GITCONFIG_PATH,
    SHADOW_DIR,
    bwrap_build,
    entry_points,
    inside,
    path_ahead_of_shadow,
)
from .config import (
    CONFIG_PATH,
    MODEL_PORT_ERROR,
    T3_AGENTS,
    Config,
    egress_jail_enabled,
    lines,
    model_port_ok,
    parse_config,
    resolve_workspace_root,
    with_callback_port,
    words,
)
from .errors import SandboxError
from .gitconfig import render_gitconfig
from .profiles import (
    PROFILES,
    SHARED_SKILLS_REL,
    SHIPPED_SKILLS_DIR,
    AgentProfile,
    agent_exec_argv,
    detect_agent,
    filter_chrome_args,
    serving_port,
    with_agents,
)
from .tools import (
    TOOL_PATH,
    find_tool,
    output,
    read_key,
    working_directory,
    write_atomic,
)

# The shim, byte for byte as the installer places it (ADR 26). The self-exec
# check compares the real binary against it; a test pins it to the file.
SHIM = (
    "#!/bin/bash\n"
    "# /usr/local/bin/claude (and codex, pi): hand off to the root-owned install.\n"
    "exec /usr/libexec/claude-sandbox/venv/bin/python -I -m claude_sandbox"
    ' _shadow "${0##*/}" -- "$@"\n'
)

# Where bwrap reads the seccomp filter. Any number bash leaves free.
SECCOMP_FD = "9"
# An argument `claude-sandbox verify` may pass to the battery.
_CANARY_ADDRESS = re.compile(r"(?:\d{1,3}\.){3}\d{1,3}:\d{1,5}")

ExecVE = Callable[[str, list[str], Mapping[str, str]], NoReturn]


@dataclass(frozen=True)
class Host:
    """The paths the shadow reads and writes, and how it execs.

    The defaults are the installed locations. Tests pass fixtures; nothing
    in the environment can change these.
    """

    config_path: str = CONFIG_PATH
    gitconfig_path: str = GITCONFIG_PATH
    shipped_skills_dir: str = SHIPPED_SKILLS_DIR
    profiles: Mapping[str, AgentProfile] = field(default_factory=lambda: PROFILES)
    execve: ExecVE = os.execve
    find_tool: Callable[[str], str | None] = find_tool
    mountinfo: str = "/proc/self/mountinfo"


INSTALLED = Host()


def main(argv0: str, args: list[str], host: Host = INSTALLED) -> NoReturn:
    """The shim's entry: launch, or exit with the launch's status.

    INT, TERM and HUP unwind through ``finally`` (so nothing the shadow
    created is left behind), then the process dies by that signal. A signal
    ignored on entry stays ignored.
    """
    for signum in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(signum) == signal.SIG_DFL:
            signal.signal(signum, raise_signalled)
    try:
        run(argv0, args, original_environ(), host)
    except SandboxError as e:
        _refuse(str(e))
    except KeyboardInterrupt:
        die_by(signal.SIGINT)
    except Signalled as e:
        die_by(e.signum)


def run(
    argv0: str, args: Sequence[str], env: Mapping[str, str], host: Host = INSTALLED
) -> NoReturn:
    """One launch, in order. Ends in an exec or an exit."""
    env = dict(env)
    profile = host.profiles[detect_agent(argv0, env.get("CLAUDE_SANDBOX_AGENT", ""))]
    args, verify = _sandbox_verify(args)
    if env.get("IS_SANDBOX") == "1":
        _nested_launch(profile, env, args, verify, host)

    term = Terminal()
    invoked = argv0.rpartition("/")[2]
    if not env.get("CLAUDE_SANDBOX_AGENT") and invoked not in host.profiles:
        term.warn(
            f"invoked as '{invoked}', which names no known agent"
            f" — assuming {profile.label}. Set CLAUDE_SANDBOX_AGENT to choose"
            " explicitly."
        )
    _check_real_binary(profile)
    if profile.own_proc:
        _check_own_proc(profile, env, host)
    check_entry_points(env)

    # configure_launch: the conf (env wins over it), then the git identity.
    try:
        env = parse_config(host.config_path, env)
    except OSError as e:
        _refuse(f"claude-sandbox: {host.config_path}: {e.strerror}")
    port = 0 if verify else serving_port(profile, args)
    if port:
        _check_port_free(port, profile.label)
        env = with_callback_port(env, port)
    config = Config.from_env(env)
    profile = with_agents(host.profiles, profile, words(config.t3_agents))
    _check_local_model_port(config)
    write_gitconfig(host, env, no_forge=config.no_forge)
    if not verify:
        check_config_persistence(profile, env, term, host.mountinfo)
    prepare_home(profile, env, config, term, host.shipped_skills_dir)

    # Stage the jail's resolver before the argv is built: bwrap.py binds the
    # file CLAUDE_SANDBOX_JAIL_RESOLV names over /etc/resolv.conf. jail.launch
    # removes it on exit; the finally removes it if the launch never starts
    # (a refusal, or Ctrl-C at the pause).
    jailed = egress_jail_enabled(config)
    resolv = None
    try:
        if jailed:
            staged = jail.stage_dns()
            for warning in staged.warnings:
                term.warn(warning)
            resolv = staged.path
            if resolv is None:
                env.pop(jail.JAIL_RESOLV, None)
            else:
                env[jail.JAIL_RESOLV] = resolv
        workspace = resolve_workspace_root(config, working_directory(env))
        argv = bwrap_build(
            profile,
            config,
            env,
            workspace,
            profile.real,
            args,
            verify=verify,
            shipped_skills_dir=host.shipped_skills_dir,
            gitconfig_path=host.gitconfig_path,
        )
        check_automounts(lines(config.allow_write), host.mountinfo)
        terminal, launch_env = terminal_command(argv, env, host)
        term.pause(verify)
        if jailed:
            jail.launch(config, launch_env, terminal, serving=port)
    finally:
        if resolv is not None:
            with suppress(OSError):
                os.remove(resolv)
    _exec(host, terminal[0], terminal, launch_env)


# --- the steps, in order ----------------------------------------------------


def original_environ(path: str = "/proc/self/environ") -> dict[str, str]:
    """The environment the shim exec'd the interpreter with.

    Python coerces a C or POSIX locale (PEP 538) by setting LC_CTYPE in its
    own environment, even under ``-I``; the bwrap argv forwards LC_CTYPE, so
    ``os.environ`` would put a value in the jail that the user never set.
    ``/proc/self/environ`` holds the block the kernel was given.
    """
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return dict(os.environ)
    env: dict[str, str] = {}
    for entry in raw.split(b"\0"):
        name, eq, value = entry.partition(b"=")
        if eq and name:
            env.setdefault(os.fsdecode(name), os.fsdecode(value))
    return env


def _sandbox_verify(args: Sequence[str]) -> tuple[list[str], bool]:
    """``--sandbox-verify``: run the battery in place of the agent.

    The helper CLI's ``verify`` runs it through the same profile and
    isolation, without starting a model or asking for input. It passes the
    ADDRESS:PORT of listeners the battery must not reach.
    """
    if not args or args[0] != "--sandbox-verify":
        return list(args), False
    if not all(_CANARY_ADDRESS.fullmatch(arg) for arg in args[1:]):
        _refuse("claude-sandbox: --sandbox-verify takes only test addresses", 2)
    return list(args[1:]), True


def _nested_launch(
    profile: AgentProfile,
    env: Mapping[str, str],
    args: Sequence[str],
    verify: bool,
    host: Host,
) -> NoReturn:
    """The recursion guard: already inside the sandbox, so don't nest bwrap.

    A hook or skill spawned the agent. Claude's real binary is bound at its
    conventional path in here, so exec that; the --chrome strip applies
    here too, so a nested spawn can't re-enable the browser-extension
    channel.
    """
    outer = host.profiles.get(env.get("IS_SANDBOX_AGENT", ""))
    if (
        outer
        and profile.name in outer.optional
        and profile.name not in words(env.get(T3_AGENTS, ""))
    ):
        # Its folder is not in this jail: a login made here would be lost.
        _refuse(
            f"claude-sandbox: {profile.label} is off in {outer.label}. To turn it on,"
            f" put `t3-agent = {profile.name}` in claude-sandbox.conf, then"
            f" restart {outer.label}."
        )
    user = filter_chrome_args(args) if profile.filter_chrome else list(args)
    command = agent_exec_argv(profile, env.get("HOME") or "/root", verify=verify)
    _exec(host, command[0], [*command, *user], env)


def _check_real_binary(profile: AgentProfile) -> None:
    """Refuse a missing real binary, or one that is a copy of the shim.

    The shim is installed for every agent whether or not that agent's
    binary was fetched (it must own the name before the vendor's installer
    can claim it), so this is the message a user sees running an agent that
    was never installed. A copy of the shim as the real binary would exec
    itself forever through the recursion guard: turn the hang into an error.
    """
    if not os.access(profile.real, os.X_OK):
        # A --minimal install (#101) leaves Codex and Pi out on purpose.
        if profile.name == "t3":
            _refuse(
                "claude-sandbox: T3 Code is not installed.\n"
                "  It is opt-in: re-run `./install` with WITH_T3=1."
            )
        minimal = (
            ""
            if profile.name == "claude"
            else f"\n  An `install --minimal` leaves {profile.label} out; an `install`"
            " without --minimal adds it."
        )
        _refuse(
            f"claude-sandbox: real {profile.label} binary missing at {profile.real}.\n"
            "  Re-run `./install` from a fresh clone of claude-sandbox\n"
            "  (it fetches and relocates every supported agent it can reach)." + minimal
        )
    for nested, _ in profile.nested:
        if not os.access(nested, os.X_OK):
            _refuse(
                f"claude-sandbox: {profile.label} needs {nested}, which is missing."
                " Re-run `./install`."
            )
    shim = SHIM.encode()
    try:
        with open(profile.real, "rb") as f:
            is_shim = f.read(len(shim) + 1) == shim
    except OSError:
        is_shim = False
    if is_shim:
        _refuse(
            f"claude-sandbox: {profile.real} is a copy of this shadow, not the real"
            f" {profile.label} binary.\n"
            "  Launching it would loop forever. Re-run `./install` to relocate a"
            " real one;\n"
            "  if the download is failing, the sandbox says so at the end of install."
        )


def check_entry_points(env: Mapping[str, str]) -> None:
    """Refuse when an entry-point name precedes the shadow on PATH.

    Invariant 1: a plain claude, codex, pi or claude-sandbox reaches the
    shadow. The entry-point guard in bwrap.py covers directories that exist
    at launch; this covers the rest. Only an empty mount point that guard
    left (a plain file without execute bits, which a PATH lookup passes
    over) may stand there. Nothing is removed here: the user reviews it.
    """
    for path, name in entry_point_problems(env.get("PATH", "")):
        _refuse(
            f"claude-sandbox: refusing to launch: {path} is ahead of"
            f" {SHADOW_DIR}/{name} on PATH, so a plain `{name}` may not reach"
            " the sandbox.\n"
            "  Remove it, and review the session that created it, before"
            " launching again."
        )


def entry_point_problems(path: str) -> list[tuple[str, str]]:
    """(path, name) for each entry-point name ahead of the shadow on ``path``
    that is anything but an empty mount point the guard left."""
    found: list[tuple[str, str]] = []
    for directory in path_ahead_of_shadow(path):
        for name in entry_points():
            entry = f"{directory}/{name}"
            try:
                mode = os.lstat(entry).st_mode
            except OSError:  # absent, or a lookup could not reach it either
                continue
            if not (stat.S_ISREG(mode) and not mode & 0o111):
                found.append((entry, name))
    return found


def write_gitconfig(host: Host, env: Mapping[str, str], *, no_forge: bool) -> None:
    """(Re)write the jail's git config from the host's current git identity.

    Called on every launch because VS Code's dev.containers.copyGitConfig
    fires AFTER postCreate, so an install-time render can have an empty
    user.name. The identity is ``git config --get``'s, with git from the
    fixed tool path: empty when unset, or with no git.
    """
    git = host.find_tool("git")

    def identity(key: str) -> str:
        return "" if git is None else output([git, "config", "--get", key], env)[1]

    text = render_gitconfig(
        identity("user.name"), identity("user.email"), no_forge=no_forge
    )
    try:
        data = text.encode("utf-8", errors="surrogateescape")
        write_atomic(host.gitconfig_path, data, 0o644)
    except OSError as e:
        _refuse(f"claude-sandbox: cannot write {host.gitconfig_path}: {e.strerror}")


def is_mountpoint(path: str, mountinfo: str = "/proc/self/mountinfo") -> bool:
    """``mountpoint -q PATH``: PATH, resolved, is a mount target."""
    try:
        target = os.path.realpath(path, strict=True)
        with open(mountinfo, "rb") as f:
            table = f.read()
    except OSError:
        return False
    for line in table.splitlines():
        fields = line.split(b" ")
        # Field 5 is the mount point, with space, tab, newline and backslash
        # written as octal escapes.
        if len(fields) > 4 and _unescape(fields[4]) == os.fsencode(target):
            return True
    return False


def _unescape(field: bytes) -> bytes:
    for code in (b"\\040", b"\\011", b"\\012", b"\\134"):
        field = field.replace(code, bytes([int(code[1:], 8)]))
    return field


def check_config_persistence(
    profile: AgentProfile, env: Mapping[str, str], term: "Terminal", mountinfo: str
) -> None:
    """Warn when the agent's config dir will not survive a rebuild.

    A symlink (link_terminal_config wired it to a host-mounted path) or a
    direct bind mount is fine; a plain container directory means memory,
    settings and login state are lost on the next devcontainer rebuild.
    """
    rel = profile.home_dirs[0]
    cfg_dir = f"{env.get('HOME') or '/root'}/{rel}"
    if os.path.islink(cfg_dir) or is_mountpoint(cfg_dir, mountinfo):
        return
    term.warn_raw(
        f"\n\033[33mWARNING\033[0m: ~/{rel} is not host-mounted.\n"
        f"{profile.label} memory, settings, and login state will be lost on"
        " devcontainer rebuild.\n"
        "See https://diamondlightsource.github.io/claude-sandbox/how-to/"
        "use-the-container-image.html#authentication-and-persistence\n\n"
    )


def prepare_home(
    profile: AgentProfile,
    env: Mapping[str, str],
    config: Config,
    term: "Terminal",
    shipped_skills_dir: str,
) -> None:
    """Create what the argv builder binds, so its --bind finds a source.

    The forge credential dirs (unless no-forge), the agent's config dirs and
    files (else the agent's OAuth token writes into the in-sandbox tmpfs and
    vanishes on exit), the agent's skills dir, and the shared skills dir.
    """
    home = env.get("HOME") or "/root"
    try:
        if not config.no_forge:
            os.makedirs(f"{home}/.config/gh", exist_ok=True)
            os.makedirs(f"{home}/.config/glab-cli", exist_ok=True)
        for rel in profile.home_dirs:
            os.makedirs(f"{home}/{rel}", exist_ok=True)
        for rel in profile.home_files:
            _touch(f"{home}/{rel}")
        prepare_shipped_skills(profile, home, term, shipped_skills_dir)
    except OSError as e:
        _refuse(f"claude-sandbox: cannot create {e.filename}: {e.strerror}")
    # Each agent's temp root is private (Claude refuses one it does not own).
    if profile.tmpdir:
        try:
            os.makedirs(profile.tmpdir, mode=0o700, exist_ok=True)
        except OSError:
            term.warn(
                f"cannot create {profile.tmpdir}; temp files stay in the"
                " session's private /tmp."
            )
    # A dangling symlink (a shared store that has gone away) makes this
    # fail; launch without the share rather than abort.
    try:
        os.makedirs(f"{home}/{SHARED_SKILLS_REL}", exist_ok=True)
    except OSError:
        term.warn(
            f"cannot create ~/{SHARED_SKILLS_REL}; shared skills are unavailable"
            " this session."
        )


def _touch(path: str) -> None:
    """``touch PATH``: create it, or update its times."""
    try:
        os.utime(path)
    except FileNotFoundError:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOCTTY, 0o666))


def prepare_shipped_skills(
    profile: AgentProfile, home: str, term: "Terminal", shipped_skills_dir: str
) -> None:
    """Create the agent's skills dir when anything ships; warn per mask.

    The shipped-skill binds land inside that dir, one per skill. Creating
    it here, the one deliberate host write, stops bwrap from making it on
    the host bind. bwrap still leaves an empty mount point per shipped skill
    on the host, and an empty dir masks nothing, so only a non-empty one, or
    a non-directory, warns.
    """
    # `*/` matches directories and links to them, never dot-directories.
    skills = sorted(glob.glob(glob.escape(shipped_skills_dir) + "/*/"))
    for rel in (profile.skills_rel, *profile.more_skills):
        for skill in skills:
            name = skill.removesuffix("/").rpartition("/")[2]
            os.makedirs(f"{home}/{rel}", exist_ok=True)
            host_skill = f"{home}/{rel}/{name}"
            if (
                os.path.islink(host_skill)
                or (os.path.exists(host_skill) and not os.path.isdir(host_skill))
                or _has_entries(host_skill)
            ):
                term.warn(
                    f"~/{rel}/{name} is shadowed by the shipped skill for this session."
                )


def _has_entries(path: str) -> bool:
    try:
        with os.scandir(path) as it:
            return any(True for _ in it)
    except OSError:
        return False


def _check_own_proc(profile: AgentProfile, env: Mapping[str, str], host: Host) -> None:
    """Refuse, saying why, where the kernel will not mount a /proc in here.
    bwrap would refuse too, with only "Can't mount proc"."""
    # fmt: off
    probe = [
        _tool(host, "bwrap"), "--unshare-user", "--unshare-pid",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--proc", "/proc", "--", "/usr/bin/true",
    ]
    # fmt: on
    if output(probe, env)[0] != 0:
        _refuse(
            f"claude-sandbox: {profile.label} needs a /proc of its own, and the kernel"
            " refuses one here.\n  It does that where the container engine masks parts"
            " of /proc, as podman and docker\n  do by default. `claude-sandbox t3`"
            " on the host makes a podman container without\n  those masks. If another"
            " command made this one, run this once on the host:\n\n"
            "    claude-sandbox --recreate t3\n\n"
            "  (forge logins must be re-done). In your own devcontainer, add\n"
            '  "--security-opt=unmask=/proc/*" to runArgs. The jail applies the masks'
            " itself."
        )


def _check_port_free(port: int, label: str) -> None:
    """Refuse a server's port that something already listens on. The relay
    only warns, and the user's client would then open whatever is there:
    another project's server, or another user's."""
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError as e:
            _refuse(
                f"claude-sandbox: {label} cannot use 127.0.0.1:{port}: {e.strerror}.\n"
                "  If that is this container's own server, use it: one container"
                " runs one.\n  If it is another project's, add --port N."
            )


def _check_local_model_port(config: Config) -> None:
    """Refuse a bad local-model-port before it reaches the argv, which
    forwards it into the jail with --setenv, jailed or not."""
    if not model_port_ok(config.local_model_port):
        _refuse(MODEL_PORT_ERROR)


def check_automounts(allow_write: Sequence[str], mountinfo: str) -> None:
    """Refuse when the jail would see an automount point it cannot write.

    bwrap's ro-binds cover the mounts that exist at launch. A share the
    automounter mounts later, under an autofs point, arrives with its own
    rw flags, even through a read-only bind (a non-recursive ro; podman's
    recursive rro needs kernel 5.12), so a session could write to it. Every
    autofs mount in the shadow's namespace counts: the jail ro-binds / and
    /proc recursively, so it sees them all. A container's fresh /proc has
    no systemd binfmt_misc autofs; a host install (refused by default) may,
    and is refused too.

    Left alone: an autofs point mounted rw AND at or under an allow-write
    path (the operator asked for that tree writable). Not the workspace:
    it is wherever the agent starts, and on kernel 4.18 an autofs nested
    under a read-only podman bind still shows rw. Called after bwrap_build,
    which has refused a relative allow-write entry. Fails closed: without
    the mount table the shadow cannot tell whether the read-only view holds.
    """
    roots = [os.path.realpath(path) for path in allow_write]
    try:
        found = automount_points(mountinfo)
    except OSError as e:
        _refuse(f"claude-sandbox: refusing to launch: {mountinfo}: {e.strerror}")
    exposed = [p for p, rw in found if not (rw and inside(p, roots))]
    if exposed:
        _refuse(
            "claude-sandbox: refusing to launch: automount point(s) visible in the"
            f" sandbox: {', '.join(exposed)}\n"
            "  A share mounted there later would be writable inside the sandbox,"
            " read-only bind or not.\n"
            "  Mount the subfolder you need, not a folder above the automount"
            " points\n"
            "  (e.g. --mount /dls/i15/data/2026, not --mount /dls). If it is"
            " your project's parent (--peers),\n"
            "  recreate with --no-peers."
        )


def automount_points(mountinfo: str) -> list[tuple[str, bool]]:
    """(mount point, mounted rw) for every autofs mount in ``mountinfo``."""
    with open(mountinfo, "rb") as f:
        table = f.read()
    points: list[tuple[str, bool]] = []
    for line in table.splitlines():
        # Optional fields end at " - "; the filesystem type follows it.
        # Field 6 is the per-mount options, rw or ro first.
        before, sep, after = line.partition(b" - ")
        fields = before.split(b" ")
        if sep and len(fields) > 5 and after.split(b" ")[0] == b"autofs":
            rw = fields[5].split(b",")[0] == b"rw"
            points.append((os.fsdecode(_unescape(fields[4])), rw))
    return points


def terminal_command(
    argv: Sequence[str], env: Mapping[str, str], host: Host = INSTALLED
) -> tuple[list[str], dict[str, str]]:
    """Wrap the bwrap argv in script(1): (command, environment).

    The sandbox runs inside a freshly allocated pseudo-terminal. SIGWINCH
    propagates, job control works, and TIOCSTI is defanged: an ioctl inside
    the sandbox lands in script's pty, which script reads and writes back as
    bytes, not keystrokes, to the host terminal. --return keeps the agent's
    exit status. script runs ``$SHELL -c COMMAND``, so SHELL is bash and the
    argv is quoted for it with shlex.

    Both script and bwrap come from the fixed tool path as absolute paths,
    so neither this process nor the inner shell looks anything up in PATH
    (ADR 26). bwrap_build gives the path itself where it wants another bwrap.
    """
    script = _tool(host, "script")
    bwrap = argv[0] if argv[0].startswith("/") else _tool(host, "bwrap")
    # The filter and the descriptor bwrap reads it from go in together.
    # exec -c gives bwrap an empty environment. --clearenv clears only the
    # agent's: bwrap itself keeps running as the session's PID 1, as the same
    # user, so the agent can read /proc/PID/environ of it, and that holds
    # whatever bwrap was started with.
    command = "exec -c "
    command += shlex.join([bwrap, "--seccomp", SECCOMP_FD, *argv[1:]])
    command += f" {seccomp.shell_redirect(int(SECCOMP_FD))}"
    return (
        [script, "--return", "-q", "-E", "never", "-c", command, "/dev/null"],
        {**env, "SHELL": "/bin/bash"},
    )


def _tool(host: Host, name: str) -> str:
    path = host.find_tool(name)
    if path is None:
        _refuse(
            f"claude-sandbox: {name} not found in {':'.join(TOOL_PATH)};"
            " the sandbox needs it installed there.",
            127,
        )
    return path


def _exec(host: Host, path: str, argv: list[str], env: Mapping[str, str]) -> NoReturn:
    """Replace this process. Python ignores SIGPIPE and SIGXFSZ at start-up,
    and an ignored signal stays ignored across exec, so put them back."""
    sys.stdout.flush()
    sys.stderr.flush()
    for signum in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(signum, signal.SIG_DFL)
    try:
        host.execve(path, argv, env)
    except OSError as e:
        # A shell's statuses for a command it cannot run.
        _refuse(
            f"claude-sandbox: {path}: {e.strerror}", 127 if e.errno == ENOENT else 126
        )


# --- the terminal -------------------------------------------------------------


class Terminal:
    """Warnings before launch, and the pause that keeps them on screen."""

    def __init__(self) -> None:
        self.warned = False

    def warn(self, message: str) -> None:
        """A warning that does not stop the launch."""
        self.warn_raw(f"claude-sandbox: {message}\n")

    def warn_raw(self, text: str) -> None:
        sys.stderr.write(text)
        sys.stderr.flush()
        self.warned = True

    def pause(self, verify: bool) -> None:
        """Hold any warning on screen until a key press.

        An agent redraws the whole terminal as it starts, so a warning
        printed before launch would vanish at once. Skipped when no person
        is at the terminal (stdin or stderr is not a tty) and for
        --sandbox-verify, which does not redraw. Ctrl-C cancels the launch.
        """
        if not self.warned or verify or not (os.isatty(0) and os.isatty(2)):
            return
        sys.stderr.write("Press any key to continue, Ctrl-C to cancel.")
        sys.stderr.flush()
        if not read_key(0):  # end of input
            sys.exit(1)
        sys.stderr.write("\n")


# --- exits --------------------------------------------------------------------


class Signalled(BaseException):
    """TERM or HUP arrived: unwind, then die by it."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def raise_signalled(signum: int, frame: FrameType | None) -> None:
    raise Signalled(signum)


def die_by(signum: int) -> NoReturn:
    """Exit the way a process killed by ``signum`` does, so the caller's
    shell sees the signal, not a plain status."""
    sys.stderr.flush()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)
    sys.exit(128 + signum)  # not reached unless the signal is blocked


def _refuse(message: str, status: int = 1) -> NoReturn:
    sys.stderr.write(f"{message}\n")
    sys.exit(status)
