"""Agent profiles: everything that differs between the wrapped agents.

One shadow wraps several agents (ADR 18, Invariant 0) and picks the profile
from the name it was invoked as. All agents share the same filesystem,
network and terminal isolation; a profile selects only the binary, the
persistent state and the injected flags. Add an agent by adding a profile
here, never by touching the argv builder.

Standard library only: this module is on the launch path (ADR 26).
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from .config import T3_AGENTS
from .errors import SandboxError

LIBEXEC = "/usr/libexec/claude-sandbox"

# Shipped skills: the repo's top-level skills/ tree, placed by the installer
# under /usr/libexec next to the runtime helpers (root-owned, ro in-session).
# The argv builder binds each one read-only onto the agent's own skills
# directory INSIDE the sandbox, so the user's host ~/.claude (or ~/.codex,
# ~/.pi) is never written to and the skill's scripts cannot be rewritten by
# a compromised session. A constant, not an env seam: tests pass the
# builder a fixture; nothing outside the jail's trust boundary can choose a
# bind source.
SHIPPED_SKILLS_DIR = f"{LIBEXEC}/skills"

# Shared user skills (issue #52, ADR 25): $HOME-relative, bound READ-WRITE
# into EVERY agent's session, unlike the per-agent config dirs. Codex and Pi
# discover skills here natively; Claude reaches one only through a symlink
# the user places in ~/.claude/skills. Only this one directory is shared —
# never the rest of ~/.agents, whose contents are whatever third-party tools
# decide to write there (Codex already reads ~/.agents/plugins).
SHARED_SKILLS_REL = ".agents/skills"

# The in-sandbox integrity battery, run by `claude-sandbox verify` through the
# same profile and isolation instead of the agent.
VERIFY_BATTERY = f"{LIBEXEC}/verify-sandbox-battery.sh"


# T3 Code's managed policy, where it looks for it, and the installer's copies:
# one per set of agents, since T3 uses any agent its policy allows, for such
# things as commit messages, whether or not that agent can start.
T3_POLICY = "/etc/t3code/policy.json"
T3_POLICIES = f"{LIBEXEC}/t3-policies"


# The accounts inside a jail that runs as JAIL_UID: root's name and home on it.
JAIL_PASSWD = f"{LIBEXEC}/t3-passwd"
JAIL_UID = 1000
# The installer's copy of bwrap, to start that jail with. Ubuntu 26.04 has an
# AppArmor profile for /usr/bin/bwrap, by its path, under which nothing that
# bwrap starts can make a sandbox of its own (ADR 32).
JAIL_BWRAP = f"{LIBEXEC}/bwrap"


def t3_policy_for(names: Iterable[str]) -> str:
    """The copy that allows Claude and the agents in ``names``."""
    return f"{T3_POLICIES}/{'-'.join(('claude', *names))}.json"


@dataclass(frozen=True, slots=True)
class AgentProfile:
    """One agent's knobs. ``$HOME``-relative paths carry no leading slash."""

    name: str  # stamped into IS_SANDBOX_AGENT
    real: str  # real binary on the host, off the user's PATH
    inner_rel: str  # conventional path inside the sandbox (bind_back only)
    bind_back: bool  # bind ``real`` to ``$HOME/inner_rel`` and exec that
    home_dirs: tuple[str, ...]  # dirs bound rw (config + login state)
    home_files: tuple[str, ...]  # files bound rw
    home_tmpfs: tuple[str, ...]  # tmpfs masks over sub-paths of home_dirs
    skills_rel: str  # dir the agent discovers skills in
    inject: tuple[str, ...]  # args injected ahead of the user's
    filter_chrome: bool  # strip a user-supplied --chrome
    setenv: tuple[tuple[str, str], ...]  # env the sandbox sets for itself
    label: str  # human name for messages
    exec_via: str = ""  # launcher exec'd with ``real`` as its argument
    tmpdir: str = ""  # container-local temp root bound rw, or empty
    # Env vars pointed at ``tmpdir`` when it is bound.
    tmpdir_env: tuple[str, ...] = ("TMPDIR",)
    # Other agents this one starts inside its own jail: (real binary, path
    # under $HOME), each bound read-only where the recursion guard execs it.
    nested: tuple[tuple[str, str], ...] = ()
    # Agents it may also start once the user names them (``with_agents``).
    optional: tuple[str, ...] = ()
    # Skills dirs of those agents, beside its own.
    more_skills: tuple[str, ...] = ()
    # A file bound over T3_POLICY, unless an administrator wrote that one.
    policy: str = ""
    # A server: the loopback port it listens on unless --port says otherwise,
    # relayed to the outer loopback for its client (0: not a server).
    serve_port: int = 0
    # A /proc of the jail's own PID namespace, for an agent that looks its own
    # processes up there. The others see the container's, read-only.
    own_proc: bool = False
    # Run as JAIL_UID where it would be root, for an agent that puts commands
    # in a sandbox of its own. The kernel lets a root without capabilities
    # give none of its namespaces a uid map. Needs own_proc: the map is a file
    # there. Set by ``with_agents`` only.
    as_user: bool = False


PROFILES: Mapping[str, AgentProfile] = {
    "claude": AgentProfile(
        name="claude",
        real=f"{LIBEXEC}/claude",
        # Bound back to the conventional path inside the sandbox so Claude's
        # installMethod=native self-check sees what it expects (Invariant 1).
        # Read-only, so a session cannot rewrite the binary later sessions
        # run (the bash shadow bound it read-write).
        inner_rel=".local/bin/claude",
        bind_back=True,
        home_dirs=(".claude",),
        home_files=(".claude.json",),
        home_tmpfs=(),
        skills_rel=".claude/skills",
        inject=("--no-chrome",),
        filter_chrome=True,
        # Claude's updater-disable is delivered by managed-settings
        # (env.DISABLE_AUTOUPDATER), so there is nothing to add here.
        setenv=(),
        label="Claude",
        # Claude keeps its scratchpad and temp files under CLAUDE_CODE_TMPDIR
        # (default /tmp), and the jail's /tmp is a private tmpfs: files the
        # agent hands the user there are invisible from the outer shell and
        # gone when the session ends. A container-local dir keeps them per
        # project (not the /cache volume every project container shares) and
        # visible outside. Short on purpose: Claude puts AF_UNIX sockets
        # beneath it. TMPDIR too, so the tools Claude runs (mktemp, Python's
        # tempfile) write there as well.
        tmpdir="/var/tmp/claude-agent",
        tmpdir_env=("TMPDIR", "CLAUDE_CODE_TMPDIR"),
    ),
    "codex": AgentProfile(
        name="codex",
        # Codex ships as a package — the binary needs its siblings (ripgrep
        # at codex-path/rg, its own bwrap/zsh under codex-resources/). So the
        # whole release directory is relocated and we exec IN PLACE from it:
        # /usr/libexec is already visible inside the sandbox via --ro-bind / /.
        # The binary we exec is READ-ONLY in the session, so an in-session
        # self-update cannot rewrite it.
        real=f"{LIBEXEC}/codex-dist/bin/codex",
        inner_rel="",
        bind_back=False,
        # CODEX_HOME defaults to ~/.codex: config.toml, auth.json, sessions/.
        # Bound rw for the same reason ~/.claude is (Invariant 2): it is ONE
        # OpenAI login, not a repo-scoped credential like a gh/glab PAT.
        home_dirs=(".codex",),
        home_files=(),
        # The vendor installer unpacks the codex binary itself under
        # $CODEX_HOME/packages/ — INSIDE the directory bound read-write. Left
        # visible, that is a writable copy of the agent's own binary in its
        # own session, which the next launch could re-execute. Mask it.
        home_tmpfs=(".codex/packages",),
        skills_rel=".codex/skills",
        # Codex has no browser-extension RPC channel to disable and no
        # --chrome flag; injecting Claude's would abort the launch.
        inject=(),
        filter_chrome=False,
        # The in-sandbox half of the updater-disable: stops `codex update`
        # fetching a release it cannot install and half-unpacking it into
        # CODEX_HOME. /etc/codex/managed_config.toml covers the startup check.
        setenv=(("CODEX_UPDATE_DISABLED", "1"),),
        label="Codex",
        exec_via=f"{LIBEXEC}/codex-launch",
        # Claude's reason, through TMPDIR: Rust's std::env::temp_dir() and the
        # tools Codex runs read it. One dir per agent, so each owns its own.
        tmpdir="/var/tmp/codex-agent",
    ),
    "pi": AgentProfile(
        name="pi",
        # A fixed launcher checks the sandbox before starting the standalone
        # release. Both live under the read-only /usr/libexec tree.
        real=f"{LIBEXEC}/pi-run",
        inner_rel="",
        bind_back=False,
        home_dirs=(".pi",),
        home_files=(),
        home_tmpfs=(),
        skills_rel=".pi/agent/skills",
        inject=(),
        filter_chrome=False,
        setenv=(("PI_SKIP_VERSION_CHECK", "1"),),
        label="Pi",
        # Claude's reason, through TMPDIR: Node's os.tmpdir() reads it.
        tmpdir="/var/tmp/pi-agent",
    ),
    # T3 Code's server, not an agent itself: it starts Claude, terminals,
    # project scripts and git, so the whole server is jailed and all of them
    # inherit the jail. Its window runs outside, over one relayed port
    # (docs/how-to/use-t3-code.md).
    "t3": AgentProfile(
        name="t3",
        # Checks the sandbox and the managed policy, then starts t3-dist/t3.
        real=f"{LIBEXEC}/t3-run",
        inner_rel="",
        bind_back=False,
        # ~/.claude first: it holds the login, so it is what the persistence
        # check is about. ~/.t3 (threads, settings, worktrees) is on a volume
        # of the project's own (host/launcher.py), not shared with others.
        home_dirs=(".claude", ".t3"),
        home_files=(".claude.json",),
        home_tmpfs=(),
        skills_rel=".claude/skills",
        # The nested launch of Claude injects --no-chrome and strips --chrome.
        inject=(),
        filter_chrome=False,
        setenv=(),
        label="T3 Code",
        tmpdir="/var/tmp/t3-agent",
        tmpdir_env=("TMPDIR", "CLAUDE_CODE_TMPDIR"),
        nested=((f"{LIBEXEC}/claude", ".local/bin/claude"),),
        optional=("codex", "pi"),
        serve_port=3773,
        # It finds itself and what it starts by PID, and exits if it cannot.
        # A container whose /proc is masked cannot have one (use-t3-code.md).
        own_proc=True,
    ),
}


def detect_agent(argv0: str, override: str = "") -> str:
    """Name the agent this invocation wraps.

    ``override`` (CLAUDE_SANDBOX_AGENT) exists for tests and for reaching a
    shadow through a differently-named symlink. It is matched against a
    CLOSED set and can only ever select a hard-coded profile — it can never
    name an arbitrary binary for the sandbox to launch. An unrecognised
    ``argv0`` falls back to claude.
    """
    if override:
        if override in PROFILES:
            return override
        raise SandboxError(
            f"claude-sandbox: unknown CLAUDE_SANDBOX_AGENT '{override}'"
            f" (expected: {', '.join(PROFILES)})."
        )
    base = argv0.rpartition("/")[2]
    return base if base in PROFILES else "claude"


def with_agents(
    profiles: Mapping[str, AgentProfile], profile: AgentProfile, names: Sequence[str]
) -> AgentProfile:
    """``profile`` with the folders, masks and environment of the optional
    agents in ``names``, so that it can start them in its own jail.

    Only on request: everything in one jail can read every login in it.
    """
    if not profile.optional or not names:
        return profile
    if unknown := [name for name in names if name not in profile.optional]:
        raise SandboxError(
            f"claude-sandbox: t3-agent = {unknown[0]}: {profile.label} can be given"
            f" {' and '.join(profile.optional)}; it always has Claude."
        )
    # In the profile's order, each once, however the user wrote them.
    chosen = [profiles[name] for name in profile.optional if name in names]
    return replace(
        profile,
        home_dirs=(*profile.home_dirs, *(d for p in chosen for d in p.home_dirs)),
        home_files=(*profile.home_files, *(f for p in chosen for f in p.home_files)),
        home_tmpfs=(*profile.home_tmpfs, *(t for p in chosen for t in p.home_tmpfs)),
        more_skills=tuple(p.skills_rel for p in chosen),
        policy=t3_policy_for(p.name for p in chosen),
        as_user="codex" in names,
        setenv=(
            *profile.setenv,
            *(pair for p in chosen for pair in p.setenv),
            (T3_AGENTS, " ".join(p.name for p in chosen)),
        ),
    )


def serving_port(profile: AgentProfile, args: Sequence[str]) -> int:
    """The port a server profile will listen on, or 0 when this launch does
    not serve (another profile, or a subcommand such as ``t3 policy show``).

    t3-run makes the same choice: no arguments, ``serve``, ``start`` or
    options first mean serve, and it refuses a folder, which T3 would serve. A
    port that is not a number is left for T3 to refuse.
    """
    if not profile.serve_port or (
        args and args[0] not in ("serve", "start") and not args[0].startswith("-")
    ):
        return 0
    port = str(profile.serve_port)
    for i, arg in enumerate(args):
        if arg == "--port" and i + 1 < len(args):
            port = args[i + 1]
        elif arg.startswith("--port="):
            port = arg.removeprefix("--port=")
    ok = re.fullmatch(r"[0-9]{1,5}", port) and 1 <= int(port) <= 65535
    return int(port) if ok else 0


def filter_chrome_args(args: Iterable[str]) -> list[str]:
    """``args`` with every ``--chrome`` removed.

    Stripping it stops a user-supplied flag from overriding the --no-chrome
    injection (the browser-extension native-messaging RPC channel is outside
    the threat model). Both the recursion guard and the argv builder strip
    through this one helper so the two paths can never diverge.
    """
    return [arg for arg in args if arg != "--chrome"]


def agent_exec_argv(
    profile: AgentProfile, home: str, *, verify: bool = False
) -> list[str]:
    """The command for fresh and nested launches, before the user's args."""
    if verify:
        return ["/bin/bash", VERIFY_BATTERY]
    if profile.exec_via:
        command = [profile.exec_via, profile.real]
    elif profile.bind_back:
        command = [f"{home}/{profile.inner_rel}"]
    else:
        command = [profile.real]
    return [*command, *profile.inject]
