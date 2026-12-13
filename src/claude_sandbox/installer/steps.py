"""The installer's steps (ADR 26), which the bash ``install.sh`` once held.

Each ``plan_*`` function reads the filesystem and returns the actions that
bring it to the installed state; it writes nothing. Its docstring names the
bash function it replaced, the name the install summary and the docs use.

The steps that run tools rather than write files the installer owns (the
probes, apt and the three agent downloads) are in ``system``; ``install``
in ``__init__`` runs both in main()'s order.
"""

import json
import os
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path
from typing import cast

from ..profiles import (
    JAIL_BWRAP,
    JAIL_PASSWD,
    JAIL_UID,
    LIBEXEC,
    PROFILES,
    T3_POLICIES,
    T3_POLICY,
    t3_policy_for,
)
from ..tools import output
from .actions import (
    Action,
    Entry,
    MakeDirs,
    Move,
    Owner,
    Remove,
    ReplaceTree,
    Symlink,
    Touch,
    Warn,
    Write,
    scan,
)

VERSION_FILE = f"{LIBEXEC}/version"
INSTALLER_FILE = f"{LIBEXEC}/installer"
SKILLS_DIR = f"{LIBEXEC}/skills"
CONF = "/etc/claude-sandbox.conf"
MANAGED_SETTINGS = "/etc/claude-code/managed-settings.json"
CODEX_MANAGED_CONFIG = "/etc/codex/managed_config.toml"
# The real agents, off PATH, where the shadow runs them (Invariants 0 and 1).
CLAUDE_REAL = f"{LIBEXEC}/claude"
CODEX_DIST = f"{LIBEXEC}/codex-dist"
CODEX_REAL = f"{CODEX_DIST}/bin/codex"
PI_DIST = f"{LIBEXEC}/pi-dist"
T3_DIST = f"{LIBEXEC}/t3-dist"
# The policy's organization: marks the file as this installer's.
T3_POLICY_OWNER = "claude-sandbox"
CODEX_MARKER = "# Managed by claude-sandbox — do not edit by hand."
USER_STATUSLINE_COMMAND = "bash $HOME/.claude/statusline-command.sh"
# What a .claude.json this installer creates holds: Claude's own installer
# fails on an empty one (issue #103). One that exists is never rewritten.
EMPTY_JSON = b"{}"
SHARED_CONFIG = "/user-terminal-config"
# ADR 26: the installer runs as root and execs nothing found through PATH.
GIT = "/usr/bin/git"

CODEX_MANAGED_BODY = f"""{CODEX_MARKER}
#
# Root-cause removal of the update-driven sandbox bypass: a Codex self-update
# re-creates ~/.local/bin/codex, which would then resolve ahead of the shadow.
# Upgrade the image or rebuild the devcontainer to update the agent.
check_for_update_on_startup = false
"""

_SCRIPTS = ".devcontainer/claude-sandbox"
_STATUSLINE = ".claude/statusline-command.sh"

# (source relative to the tree, destination, mode). The shadow first, under
# all three names: it must own them on PATH before any vendor installer runs
# (Invariant 1). Then the helper CLI. Both are three-line shims that run the
# Python ones from the root-owned venv with -I.
SHADOW_NAMES = ("/usr/local/bin/claude", "/usr/local/bin/codex", "/usr/local/bin/pi")
SHADOW_SOURCE = f"{_SCRIPTS}/claude-shim"
CLI_SOURCE = f"{_SCRIPTS}/claude-sandbox-shim"
HELPER_FILES = (
    (f"{_SCRIPTS}/pi-run", f"{LIBEXEC}/pi-run", 0o755),
    (f"{_SCRIPTS}/pi-system.md", f"{LIBEXEC}/pi-system.md", 0o644),
    (f"{_SCRIPTS}/t3-run", f"{LIBEXEC}/t3-run", 0o755),
)
# install_runtime_scripts.
RUNTIME_FILES = (
    (f"{_SCRIPTS}/codex-launch", f"{LIBEXEC}/codex-launch", 0o755),
    (
        f"{_SCRIPTS}/verify-sandbox-battery.sh",
        f"{LIBEXEC}/verify-sandbox-battery.sh",
        0o755,
    ),
    (_STATUSLINE, f"{LIBEXEC}/statusline-command.sh", 0o755),
    (f"{_SCRIPTS}/pi-sandbox-tag.ts", f"{LIBEXEC}/pi-sandbox-tag.ts", 0o644),
    # The jail's gh, first on its PATH (bwrap.GH_SHIM_DIR; ADR 29).
    (f"{_SCRIPTS}/gh-shim", f"{LIBEXEC}/bin/gh", 0o755),
)
# What only one agent uses, left out while that agent is not wanted (T3 Code
# is opt-in). The shadow keeps the first three names either way; `t3` it takes
# only with T3 Code, since it may be a command of the user's own.
CODEX_ONLY = (f"{LIBEXEC}/codex-launch",)
PI_ONLY = (
    f"{LIBEXEC}/pi-run",
    f"{LIBEXEC}/pi-system.md",
    f"{LIBEXEC}/pi-sandbox-tag.ts",
)
T3_ONLY = (f"{LIBEXEC}/t3-run",)


class InstallError(RuntimeError):
    """A step cannot go ahead: the installer exits ``code``, as the bash
    does (1, or 2 for a usage error)."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Layout:
    """Where things come from and go to.

    ``source`` is the tree being installed (a clone, or the wheel's bundled
    copy). ``prefix`` roots every system path (``INSTALL_PREFIX``),
    ``user_home`` the user's settings (``INSTALL_USER_HOME``); ``home`` and
    ``shared`` are ``$HOME`` and the shared config store the links use,
    kept as strings because the links' targets are compared as text.
    ``owner`` is given to system files (root's in production).
    """

    source: Path
    user_home: Path
    home: str
    prefix: Path = Path("/")
    shared: str = SHARED_CONFIG
    owner: Owner = None

    def system(self, path: str) -> Path:
        return self.prefix / path.lstrip("/")


@dataclass(frozen=True)
class Options:
    """``CLAUDE_SANDBOX_VERSION`` (empty: ``git describe``, when stamped),
    ``CLAUDE_SANDBOX_INSTALLER``,
    ``STATUS=1``, ``CLAUDE_SANDBOX_SMOKE``, ``WITH_CODEX``,
    ``WITH_PI``, ``PI_VERSION`` and ``CLAUDE_SANDBOX_MINIMAL`` (the install
    shim's ``--minimal``, which implies ``WITH_CODEX=0 WITH_PI=0``),
    ``WITH_T3`` (off unless ``1``, with ``--minimal`` too) and ``T3_VERSION``;
    ``image_build`` is ``--image-build``."""

    version: str
    installer: str = ""
    force_statusline: bool = False
    image_build: bool = False
    smoke: bool = False
    with_codex: bool = True
    with_pi: bool = True
    pi_version: str = "latest"
    with_t3: bool = False
    t3_version: str = "latest"
    minimal: bool = False
    now: Callable[[], time.struct_time] = field(default=time.localtime)


def describe(source: Path) -> str:
    """What ``stamp_version`` records when no version is given."""
    argv = [GIT, "-c", "core.fsmonitor=false", "-C", str(source)]
    rc, out = output([*argv, "describe", "--tags", "--always", "--dirty"])
    return out if rc == 0 else "unknown"


def from_env(source: Path, env: Mapping[str, str]) -> tuple[Layout, Options]:
    """The layout and options ``install.sh`` derives from its environment."""
    home = env.get("HOME", "")
    layout = Layout(
        source=source,
        prefix=Path(env.get("INSTALL_PREFIX") or "/"),
        user_home=Path(env.get("INSTALL_USER_HOME") or home),
        home=home,
        shared=env.get("CLAUDE_SHARED_CONFIG") or SHARED_CONFIG,
    )
    minimal = env.get("CLAUDE_SANDBOX_MINIMAL", "0") == "1"
    options = Options(
        version=env.get("CLAUDE_SANDBOX_VERSION", ""),
        installer=env.get("CLAUDE_SANDBOX_INSTALLER", ""),
        force_statusline=env.get("STATUS", "0") == "1",
        smoke=env.get("CLAUDE_SANDBOX_SMOKE", "0") == "1",
        with_codex=not minimal and env.get("WITH_CODEX", "1") == "1",
        with_pi=not minimal and env.get("WITH_PI", "1") == "1",
        pi_version=env.get("PI_VERSION") or "latest",
        with_t3=env.get("WITH_T3", "0") == "1",
        t3_version=env.get("T3_VERSION") or "latest",
        minimal=minimal,
    )
    return layout, options


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def wants_codex(layout: Layout, options: Options) -> bool:
    """Whether Codex's files belong in this install: always in a full one;
    in a minimal one only when Codex is already installed, so that a
    minimal reinstall over a full one keeps them current."""
    return not options.minimal or _executable(layout.system(CODEX_REAL))


def wants_pi(layout: Layout, options: Options) -> bool:
    """``wants_codex``, for Pi."""
    return not options.minimal or _executable(layout.system(PI_DIST) / "pi")


def wants_t3(layout: Layout, options: Options) -> bool:
    """Opt-in, or already installed, so that a reinstall keeps it current."""
    return options.with_t3 or _executable(layout.system(T3_DIST) / "t3")


def shadow_names(layout: Layout, options: Options) -> tuple[str, ...]:
    """The commands this install puts the shadow under."""
    t3 = ("/usr/local/bin/t3",) if wants_t3(layout, options) else ()
    return SHADOW_NAMES + t3


def _agent_files(
    layout: Layout, options: Options, files: tuple[tuple[str, str, int], ...]
) -> tuple[tuple[str, str, int], ...]:
    """``files`` without what belongs to an agent this install leaves out."""
    dropped = (
        (() if wants_codex(layout, options) else CODEX_ONLY)
        + (() if wants_pi(layout, options) else PI_ONLY)
        + (() if wants_t3(layout, options) else T3_ONLY)
    )
    return tuple(f for f in files if f[1] not in dropped)


def _makedirs(path: Path) -> list[Action]:
    return [] if path.is_dir() else [MakeDirs(path)]


def _read(path: Path) -> bytes | None:
    """A regular file's bytes, or None for anything else, a symlink included:
    the installer runs as root and does not follow links where it reads."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        return f.read() if stat.S_ISREG(os.fstat(fd).st_mode) else None


def _source(layout: Layout, rel: str) -> bytes:
    path = layout.source / rel
    if not path.is_file():
        raise InstallError(f"claude-sandbox: cannot find {path}")
    return path.read_bytes()


def _place(dst: Path, data: bytes, mode: int, owner: Owner) -> list[Action]:
    """``install_file``: content-compared, so a matching file is left alone
    (mode included, as in the bash)."""
    if _read(dst) == data:
        return []
    return [Write(dst, data, mode, owner)]


def _place_all(layout: Layout, files: tuple[tuple[str, str, int], ...]) -> list[Action]:
    actions: list[Action] = []
    for src, dst, mode in files:
        actions += _place(layout.system(dst), _source(layout, src), mode, layout.owner)
    return actions


def plan_shadow(layout: Layout, options: Options) -> list[Action]:
    """main()'s ``install_file`` calls: the shadow shim, ``pi-run``, the Pi
    note and the helper CLI's shim."""
    shadow = tuple(
        (SHADOW_SOURCE, name, 0o755) for name in shadow_names(layout, options)
    )
    cli = ((CLI_SOURCE, "/usr/local/bin/claude-sandbox", 0o755),)
    # The commands on PATH are replaced as install(1) replaces them, unlink
    # then create, not by rename. In GitHub's rootless podman, renaming over
    # an image-layer file in /usr/local/bin (a directory several layers
    # write to) left no file at all, and the shadow must never be missing
    # (Invariant 1). check_shadow verifies the result.
    return [
        replace(a, in_place=True)
        if isinstance(a, Write) and a.path.parent == layout.system("/usr/local/bin")
        else a
        for a in _place_all(
            layout, shadow + _agent_files(layout, options, HELPER_FILES) + cli
        )
    ]


def check_shadow(layout: Layout, options: Options) -> None:
    """Refuse to go on unless every shadow name holds the shadow (Invariant
    1): a missing or different file would let a vendor binary run unwrapped."""
    data = _source(layout, SHADOW_SOURCE)
    for name in shadow_names(layout, options):
        if _read(layout.system(name)) != data:
            raise InstallError(
                f"claude-sandbox: {layout.system(name)} is not the shadow after"
                " placing it; refusing to continue."
            )


def plan_runtime_scripts(layout: Layout, options: Options) -> list[Action]:
    """``install_runtime_scripts``."""
    return _place_all(layout, _agent_files(layout, options, RUNTIME_FILES))


def plan_cred_dirs(layout: Layout, options: Options) -> list[Action]:
    """``ensure_cred_dirs``: what the shadow binds must exist."""
    home = layout.user_home
    actions = _makedirs(home / ".config/gh") + _makedirs(home / ".config/glab-cli")
    # A link there, even a dangling one, is left as it is.
    if not os.path.lexists(home / ".claude.json"):
        actions.append(Touch(home / ".claude.json", EMPTY_JSON))
    if wants_codex(layout, options):
        actions += _makedirs(home / ".codex")
    if wants_pi(layout, options):
        actions += _makedirs(home / ".pi/agent")
    return actions


def plan_conf(layout: Layout, options: Options) -> list[Action]:
    """``install_conf``: skipped when the tree carries no conf."""
    src = layout.source / ".devcontainer/claude-sandbox.conf"
    if not src.is_file():
        return []
    return _place(layout.system(CONF), src.read_bytes(), 0o644, layout.owner)


def plan_version(layout: Layout, options: Options) -> list[Action]:
    """``stamp_version``: ``git describe`` of the tree when no version is
    given, run only here, so the entrypoint's steps never run git."""
    version = options.version or describe(layout.source)
    data = f"{version}\n".encode()
    return _place(layout.system(VERSION_FILE), data, 0o644, layout.owner)


def plan_installer(layout: Layout, options: Options) -> list[Action]:
    """``stamp_installer``: the front door, removed after a clone install so
    the record never lies."""
    dst = layout.system(INSTALLER_FILE)
    if not options.installer:
        return [Remove(dst)] if os.path.lexists(dst) else []
    return _place(dst, f"{options.installer}\n".encode(), 0o644, layout.owner)


def plan_skills(layout: Layout, options: Options) -> list[Action]:
    """``install_shipped_skills`` (ADR 24): the tree is replaced, not merged,
    so a skill removed from the source disappears. Every directory under
    ``skills/`` with a ``SKILL.md``; files 0644, or 0755 if executable."""
    src = layout.source / "skills"
    dst = layout.system(SKILLS_DIR)
    if not src.is_dir():
        return [Remove(dst)] if os.path.lexists(dst) else []
    entries: list[Entry] = []
    for skill in sorted(os.listdir(src)):
        top = src / skill
        if skill.startswith(".") or not (top / "SKILL.md").is_file():
            continue
        entries.append(Entry(skill, 0o755))
        for e in scan(top):
            # chmod -R u=rwX,go=rX, which leaves links alone.
            mode = 0o755 if e.data is None or e.mode & 0o111 else 0o644
            mode = e.mode if e.link is not None else mode
            entries.append(Entry(f"{skill}/{e.rel}", mode, e.data, e.link))
    entries.sort(key=lambda e: e.rel)
    if dst.is_dir() and not dst.is_symlink():
        if (dst.stat().st_mode & 0o7777) == 0o755 and scan(dst) == tuple(entries):
            return []
    return [ReplaceTree(dst, 0o755, tuple(entries), layout.owner)]


def _no_constant(name: str) -> object:
    raise ValueError(f"{name} is not JSON")


def _object(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def _dump(value: object) -> bytes:
    # allow_nan=False: a float that overflows (1e400) parses to inf, and
    # json.dumps would write Infinity, which is not JSON.
    return (
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode()


def _settings(path: Path, warning: str) -> tuple[object, list[Action]]:
    """The settings file's value (``{}`` when absent), or a warning. A
    symlink is not followed: it is left alone, with a warning. So is a
    file that is not one JSON value, or is ``null`` or ``false``, or holds
    what cannot be written back (NaN, a float that overflows, a lone
    surrogate, nesting too deep)."""
    if path.is_symlink():
        return None, [Warn(f"claude-sandbox: WARNING — {path} is a symlink; skipped.")]
    data = _read(path)
    if data is None:
        return {}, []
    try:
        text = data.decode("utf-8-sig", errors="replace")
        value: object = json.loads(text, parse_constant=_no_constant)
        _dump(value)
    except (ValueError, UnicodeEncodeError, RecursionError):
        return None, [Warn(warning)]
    if value is None or value is False:
        return None, [Warn(warning)]
    return value, []


def plan_managed_settings(layout: Layout, options: Options) -> list[Action]:
    """``wire_managed_settings``: disable Claude's updater in the managed
    policy (ADR 13), keeping every other key and the administrator's hooks.
    A file that is not a JSON object is left alone with a warning, never a
    failed install. When
    this warns the updater is not disabled, and an install summary must
    not say it is."""
    path = layout.system(MANAGED_SETTINGS)

    def skipping(problem: str) -> Warn:
        return Warn(
            f"claude-sandbox: WARNING — {path}{problem}.\n"
            'Skipping the updater settings. Set "env":{"DISABLE_AUTOUPDATER":"1"}\n'
            'and "autoUpdates": false in the managed policy.'
        )

    warning = skipping(" is not valid JSON").message
    actions = _makedirs(path.parent)
    value, warned = _settings(path, warning)
    if warned:
        return actions + warned
    policy = _object(value)
    if policy is None:
        return actions + [skipping(" is not a JSON object")]
    if policy.get("env") is None:
        policy["env"] = {}
    env = _object(policy["env"])
    if env is None:
        return actions + [skipping(": env is not an object")]
    env["DISABLE_AUTOUPDATER"] = "1"
    policy["autoUpdates"] = False
    return actions + _place(path, _dump(policy), 0o644, layout.owner)


def plan_codex_managed(layout: Layout, options: Options) -> list[Action]:
    """``wire_codex_managed``: a file this installer owns outright, marked on
    its first line. One it did not write is left alone, with a warning. A
    minimal install without Codex has no Codex to configure."""
    if not wants_codex(layout, options):
        return []
    dest = layout.system(CODEX_MANAGED_CONFIG)
    actions = _makedirs(dest.parent)
    if os.path.lexists(dest):
        first = (_read(dest) or b"").split(b"\n", 1)[0]
        if first != CODEX_MARKER.encode():
            body = CODEX_MANAGED_BODY.split("\n", 1)[1].rstrip("\n")
            return actions + [
                Warn(
                    f"claude-sandbox: WARNING — {dest} exists and was not written"
                    " by us.\nLeaving it untouched, so the codex updater settings"
                    " is NOT active on this host.\nTo apply it, merge this in by"
                    f" hand:\n\n{body}"
                )
            ]
    return actions + _place(dest, CODEX_MANAGED_BODY.encode(), 0o644, layout.owner)


def plan_t3_policy(layout: Layout, options: Options) -> list[Action]:
    """T3 Code's managed policy: no remote access, only Claude, and Claude
    only through the shadow. Beside it, root-owned, the copies that also allow
    the agents the conf names (``t3-agent``), which the jail binds over it. An
    administrator's own policy is left alone, with a warning, since it may be
    stricter. Also the accounts and the bwrap for the jail that Codex joins."""
    if not wants_t3(layout, options):
        return []
    body = _source(layout, f"{_SCRIPTS}/t3-policy.json")
    actions = _makedirs(layout.system(T3_POLICIES))
    # ssh and others take the home folder from here, not from $HOME.
    accounts = (
        f"root:x:{JAIL_UID}:0:root:{layout.user_home}:/bin/bash\n"
        "nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n"
    )
    actions += _place(
        layout.system(JAIL_PASSWD), accounts.encode(), 0o644, layout.owner
    )
    # Bytes and mode only: a copy of a setuid bwrap is not setuid.
    if bwrap := _read(layout.system("/usr/bin/bwrap")):
        actions += _place(layout.system(JAIL_BWRAP), bwrap, 0o755, layout.owner)
    agents = PROFILES["t3"].optional
    for count in range(len(agents) + 1):
        for names in combinations(agents, count):
            path = layout.system(t3_policy_for(names))
            actions += _place(path, t3_policy(body, names), 0o644, layout.owner)
    dest = layout.system(T3_POLICY)
    if os.path.lexists(dest):
        try:
            policy = _object(json.loads(_read(dest) or b""))
        except ValueError:
            policy = None
        if policy is None or policy.get("organization") != T3_POLICY_OWNER:
            warning = Warn(
                f"claude-sandbox: WARNING — {dest} exists and was not written"
                " by us; left unchanged.\nCheck it against"
                f" {_SCRIPTS}/t3-policy.json: T3 Code's remote access is off"
                " only if your policy turns it off."
            )
            return [*actions, warning]
    return actions + _makedirs(dest.parent) + _place(dest, body, 0o644, layout.owner)


def t3_policy(body: bytes, names: Sequence[str]) -> bytes:
    """``body`` with the agents in ``names`` allowed too, each only as the
    sandbox's own command. As it is for none."""
    if not names:
        return body
    policy = json.loads(body)
    providers = policy["limits"]["providers"]
    for name in names:
        providers["allowedDrivers"].append(name)
        command = f"/usr/local/bin/{name}"
        providers["instances"][name] = {"locked": True, "binaryPath": command}
    return (json.dumps(policy, indent=2) + "\n").encode()


def plan_statusline(layout: Layout, options: Options) -> list[Action]:
    """``wire_user_statusline``: seed the status line script (``STATUS=1``
    replaces it), and point ``statusLine`` at it only when unset."""
    claude = layout.user_home / ".claude"
    settings = claude / "settings.json"
    script = claude / "statusline-command.sh"
    actions = _makedirs(claude)
    src = layout.source / _STATUSLINE
    # A symlinked script counts as the owner's own: kept, and not read.
    if src.is_file():
        if options.force_statusline:
            actions += _place(script, src.read_bytes(), 0o755, None)
        elif not (script.is_file() or script.is_symlink()):
            actions.append(Write(script, src.read_bytes(), 0o755))
    present = (
        script.is_file()
        or script.is_symlink()
        or any(isinstance(a, Write) and a.path == script for a in actions)
    )
    warning = (
        f"claude-sandbox: WARNING — {settings} is not valid JSON;"
        " skipping statusline wiring."
    )
    had_file = settings.is_file()
    value, warned = _settings(settings, warning)
    if warned:
        return actions + warned
    if present:
        user = _object(value)
        if user is None:
            return actions + [
                Warn(
                    f"claude-sandbox: WARNING — {settings} is not a JSON object;"
                    " skipping statusline wiring."
                )
            ]
        if user.get("statusLine") is None:
            user["statusLine"] = {"type": "command", "command": USER_STATUSLINE_COMMAND}
    if not had_file and value == {}:
        return actions
    return actions + _place(settings, _dump(value), 0o644, None)


def is_mount(path: str) -> bool:
    """``_is_mount``: a different device from the parent directory."""
    try:
        return os.stat(path).st_dev != os.stat(os.path.dirname(path)).st_dev
    except OSError:
        return False


def _is_empty(path: str, kind: str) -> bool:
    if kind == "dir":
        try:
            return not os.listdir(path)
        except NotADirectoryError:
            return False
    return os.stat(path).st_size == 0


def _ensure_shared(shared: str, kind: str) -> list[Action]:
    if os.path.exists(shared):
        return []
    if kind == "dir":
        return [MakeDirs(Path(shared))]
    return _makedirs(Path(shared).parent) + [Touch(Path(shared), EMPTY_JSON)]


def _share(target: str, shared: str, kind: str, now: time.struct_time) -> list[Action]:
    """``_share_path``: make ``target`` a symlink to ``shared`` without losing
    what either held. An existing link elsewhere is repointed; a mountpoint
    is left; a real target seeds an empty store or, if the store is
    populated, is backed up beside itself."""
    link = Symlink(Path(target), shared)
    if os.path.islink(target):
        if os.readlink(target) == shared:
            return []
        return _ensure_shared(shared, kind) + [Remove(Path(target)), link]
    if is_mount(target):
        return [
            Warn(
                f"claude-sandbox: {target} is an active mountpoint; leaving as-is"
                " (assumed already shared)."
            )
        ]
    if not os.path.exists(target):
        return _ensure_shared(shared, kind) + [link]
    if not os.path.exists(shared) or _is_empty(shared, kind):
        actions: list[Action] = []
        if os.path.exists(shared):
            actions.append(Remove(Path(shared)))
        return actions + [
            MakeDirs(Path(shared).parent),
            Move(Path(target), Path(shared)),
            Warn(f"claude-sandbox: seeded shared config {shared} from {target}."),
            link,
        ]
    backup = f"{target}.pre-sandbox.{time.strftime('%Y%m%d-%H%M%S', now)}"
    return [
        Move(Path(target), Path(backup)),
        Warn(
            f"claude-sandbox: {shared} already populated; backed up"
            f" {target} -> {backup}."
        ),
        link,
    ]


def plan_shared_links(layout: Layout, options: Options) -> list[Action]:
    """``link_terminal_config``: when the shared store is mounted, Claude's
    config follows the user across containers, and Codex's, Pi's and the
    shared user skills (ADR 25) too when the store is writable. A minimal
    install links only the agents it installs."""
    shared, home, now = layout.shared, layout.home, options.now()
    if options.image_build or not os.path.isdir(shared):
        return []
    actions = _share(f"{home}/.claude", f"{shared}/.claude", "dir", now)
    actions += _share(f"{home}/.claude.json", f"{shared}/.claude.json", "file", now)
    codex, pi = wants_codex(layout, options), wants_pi(layout, options)
    if not os.access(shared, os.W_OK):
        if not (codex or pi):
            return actions + [
                Warn(
                    f"claude-sandbox: {shared} is not writable; ~/.agents/skills"
                    " stays container-scoped."
                )
            ]
        return actions + [
            Warn(
                f"claude-sandbox: {shared} is not writable; ~/.codex stays"
                " container-scoped (expect to sign in to codex again after a"
                " rebuild).\nclaude-sandbox: ~/.pi and ~/.agents/skills also stay"
                " container-scoped."
            )
        ]
    if codex:
        actions += _share(f"{home}/.codex", f"{shared}/.codex", "dir", now)
    if pi:
        actions += _share(f"{home}/.pi", f"{shared}/.pi", "dir", now)
    actions += _makedirs(Path(f"{home}/.agents"))
    return actions + _share(
        f"{home}/.agents/skills", f"{shared}/.agents/skills", "dir", now
    )


Step = Callable[[Layout, Options], list[Action]]

# The file steps in main()'s order. ``install`` runs apt_install and the
# userns probe before the links, and the agent downloads after them.
STEPS: tuple[tuple[str, Step], ...] = (
    ("shadow", plan_shadow),
    ("link_terminal_config", plan_shared_links),
    ("ensure_cred_dirs", plan_cred_dirs),
    ("install_conf", plan_conf),
    ("stamp_version", plan_version),
    ("stamp_installer", plan_installer),
    ("install_runtime_scripts", plan_runtime_scripts),
    ("install_shipped_skills", plan_skills),
    ("wire_managed_settings", plan_managed_settings),
    ("wire_codex_managed", plan_codex_managed),
    ("wire_t3_policy", plan_t3_policy),
    ("wire_user_statusline", plan_statusline),
)
