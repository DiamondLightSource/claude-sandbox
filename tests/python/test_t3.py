"""T3 Code: its profile, its port, its launch guard and its installer steps."""

import hashlib
import io
import json
import os
import socket
import stat
import subprocess
import tarfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from claude_sandbox import bwrap, installer, shadow
from claude_sandbox.bwrap import Probe, bwrap_build
from claude_sandbox.config import CALLBACK_PORTS, Config, with_callback_port
from claude_sandbox.errors import SandboxError
from claude_sandbox.installer import system
from claude_sandbox.installer.actions import Action, Warn, Write
from claude_sandbox.installer.steps import (
    T3_DIST,
    Layout,
    Options,
    from_env,
    plan_shadow,
    plan_t3_policy,
)
from claude_sandbox.profiles import (
    JAIL_BWRAP,
    JAIL_PASSWD,
    LIBEXEC,
    PROFILES,
    T3_POLICIES,
    T3_POLICY,
    serving_port,
    t3_policy_for,
    with_agents,
)

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / ".devcontainer/claude-sandbox"
T3 = PROFILES["t3"]


class Home(Probe):
    """A host whose only directories are the agents' own."""

    def mode(self, path: str) -> int:
        dirs = {"/w", "/proc/scsi", "/h/.claude", "/h/.t3", "/h/.codex", "/h/.pi"}
        files = {"/h/.claude.json", "/proc/kcore", "/proc/keys"}
        return stat.S_IFDIR * (path in dirs) or stat.S_IFREG * (path in files)

    def readable(self, path: str) -> bool:
        return False

    def realpath(self, path: str) -> str:
        return path

    def glob(self, pattern: str) -> list[str]:
        return []

    def proc_mounts(self) -> list[str]:
        return ["/proc/keys", "/proc/sys"]

    def is_root(self) -> bool:
        return True


def test_the_jail_holds_claude_and_t3_and_no_other_agent() -> None:
    env = {"HOME": "/h", "PATH": "/usr/local/bin"}
    argv = bwrap_build(T3, Config(), env, "/w", T3.real, ["--port", "1"], probe=Home())
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "--bind"]
    assert binds == ["/h/.claude", "/h/.t3", "/h/.claude.json", "/w"]
    # T3 finds its processes by PID: a /proc of its own, and no other.
    assert argv[argv.index("--proc") + 1] == "/proc"
    assert "/proc" not in [argv[i + 1] for i, a in enumerate(argv) if a == "--ro-bind"]
    assert argv.count("/proc/kcore") == 1  # no engine mask: the jail's own
    i = argv.index("--proc")
    again = [a for p in ("/proc/keys", "/proc/sys") for a in ("--ro-bind", p, p)]
    assert argv[i + 2 : i + 8] == again
    # Where the recursion guard execs Claude, and read-only.
    i = argv.index("/h/.local/bin/claude")
    assert argv[i - 2 : i] == ["--ro-bind", f"{LIBEXEC}/claude"]
    assert argv[argv.index("--") :] == ["--", f"{LIBEXEC}/t3-run", "--port", "1"]


class Skilled(Home):
    ours = True
    root = True

    def is_root(self) -> bool:
        return self.root

    def same(self, a: str, b: str) -> bool:
        assert (a, b) == (T3_POLICY, t3_policy_for(()))
        return self.ours

    def glob(self, pattern: str) -> list[str]:
        return ["/skills/tips/"] if pattern.startswith("/skills") else []


def test_other_agents_join_only_by_name() -> None:
    assert with_agents(PROFILES, T3, []) is T3
    assert with_agents(PROFILES, PROFILES["claude"], ["codex"]) is PROFILES["claude"]
    env = {"HOME": "/h", "PATH": "/usr/local/bin"}

    probe = Skilled()

    def build(*names: str) -> str:
        profile = with_agents(PROFILES, T3, names)
        argv = bwrap_build(
            profile, Config(), env, "/w", T3.real, [],
            probe=probe, shipped_skills_dir="/skills",
        )  # fmt: skip
        return " ".join(argv)

    codex = build("codex", "codex")
    assert "--bind /h/.codex /h/.codex" in codex and "/h/.pi" not in codex
    # The codex profile's protections come with its folder.
    assert codex.index("--tmpfs /h/.codex/packages") > codex.index("--bind /h/.codex")
    assert "--setenv CODEX_UPDATE_DISABLED 1" in codex
    assert "--setenv CLAUDE_SANDBOX_T3_AGENTS codex --" in codex
    assert "--ro-bind /skills/tips /h/.codex/skills/tips" in codex
    both = build("pi", "codex")
    assert "--bind /h/.pi /h/.pi" in both
    assert "--setenv CLAUDE_SANDBOX_T3_AGENTS codex pi --" in both
    assert f"--ro-bind {T3_POLICIES}/claude-codex-pi.json {T3_POLICY}" in both
    assert T3_POLICY not in build()
    # An ordinary user for Codex's own sandbox, and for no one else's sake.
    ordinary = "--unshare-user --uid 1000 --unshare-pid"
    for line in (codex, both):
        assert ordinary in line and f"--ro-bind {JAIL_PASSWD} /etc/passwd" in line
        assert line.startswith(f"{JAIL_BWRAP} --ro-bind / / ")
    for line in (build(), build("pi")):
        assert "--uid" not in line and "/etc/passwd" not in line
        assert "--unshare-user-try --unshare-pid" in line
        assert line.startswith("bwrap --ro-bind / / ")
    probe.root = False  # keeps their own uid
    assert "--uid" not in build("codex") and "/etc/passwd" not in build("codex")
    assert build("codex").startswith(f"{JAIL_BWRAP} ")
    probe.ours = False  # an administrator's
    assert T3_POLICY not in build("codex")
    with pytest.raises(SandboxError, match="t3-agent = cursor"):
        build("pi", "cursor")


@pytest.mark.parametrize(
    ("outer", "named", "runs"),
    [("t3", "", False), ("t3", "pi", False), ("t3", "pi codex", True)]
    + [("claude", "", True)],
)
def test_an_agent_that_is_off_says_so(
    outer: str, named: str, runs: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {"IS_SANDBOX": "1", "IS_SANDBOX_AGENT": outer}
    env["CLAUDE_SANDBOX_T3_AGENTS"] = named

    def execve(path: str, argv: list[str], env: object) -> Any:
        raise SystemExit(f"ran {path}")

    with pytest.raises(SystemExit) as end:
        shadow.run("codex", ["--version"], env, shadow.Host(execve=execve))
    assert (end.value.code == f"ran {LIBEXEC}/codex-launch") == runs
    assert ("`t3-agent = codex`" in capsys.readouterr().err) != runs


class Unmasked(Home):
    def proc_mounts(self) -> list[str]:
        return []


class Masked(Home):
    def proc_mounts(self) -> list[str]:
        return ["/proc/kcore", "/proc/scsi", "/proc/sys"]


@pytest.mark.parametrize("agent", ["claude", "t3"])
def test_a_container_without_proc_masks_gets_the_jails(agent: str) -> None:
    def build(probe: Probe) -> str:
        env = {"HOME": "/h", "PATH": "/usr/local/bin"}
        return " ".join(
            bwrap_build(PROFILES[agent], Config(), env, "", "/w", [], probe=probe)
        )

    masks = "--ro-bind /dev/null /proc/kcore --ro-bind /dev/null /proc/keys"
    scsi = "--tmpfs /proc/scsi --remount-ro /proc/scsi"
    assert masks in build(Unmasked()) and scsi in build(Unmasked())
    assert "/dev/null /proc/" not in build(Masked())
    assert "--tmpfs /proc" not in build(Masked())


def test_proc_mounts(monkeypatch: pytest.MonkeyPatch) -> None:
    points = "/ /proc /proc/sys /proc/sys/fs/x /proc/keys /proc/12/ns /procs".split()
    table = "".join(f"1 2 0:3 / {p} rw - proc proc rw\n" for p in points)

    def opened(path: str, **_: object) -> io.StringIO:
        assert path == "/proc/self/mountinfo"
        return io.StringIO(table)

    monkeypatch.setattr(bwrap, "open", opened, raising=False)
    assert Probe().proc_mounts() == ["/proc/keys", "/proc/sys"]


@pytest.mark.parametrize(
    ("agent", "args", "port"),
    [
        ("t3", [], 3773),
        ("t3", ["serve"], 3773),
        ("t3", ["start"], 3773),
        ("t3", ["--port", "3774"], 3774),
        ("t3", ["serve", "--port=3775"], 3775),
        ("t3", ["policy", "show"], 0),  # does not serve
        ("t3", ["--port", "x"], 0),
        ("t3", ["--port", "65536"], 0),
        ("claude", ["--port", "3774"], 0),
    ],
)
def test_serving_port(agent: str, args: list[str], port: int) -> None:
    assert serving_port(PROFILES[agent], args) == port


def test_the_port_joins_the_configured_relays() -> None:
    assert with_callback_port({}, 3773) == {CALLBACK_PORTS: "3773"}
    env = with_callback_port({CALLBACK_PORTS: "1455", "A": "b"}, 3773)
    assert env == {CALLBACK_PORTS: "1455\n3773", "A": "b"}


@pytest.mark.parametrize("works", [True, False])
def test_a_kernel_that_refuses_proc_is_explained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], works: bool
) -> None:
    bwrap = tmp_path / "bwrap"
    bwrap.write_text(f"#!/bin/sh\nexit {0 if works else 1}\n")
    bwrap.chmod(0o755)
    host = shadow.Host(find_tool=lambda _: str(bwrap))
    check = shadow._check_own_proc  # pyright: ignore[reportPrivateUsage]
    if works:
        check(T3, {}, host)
    else:
        with pytest.raises(SystemExit):
            check(T3, {}, host)
    assert ("needs a /proc of its own" in capsys.readouterr().err) != works


def test_a_missing_t3_names_its_own_switch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        shadow._check_real_binary(replace(T3, real=str(tmp_path / "absent")))  # pyright: ignore[reportPrivateUsage]
    err = capsys.readouterr().err
    assert "WITH_T3=1" in err and "--minimal" not in err


def test_a_port_in_use_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    from claude_sandbox import shadow

    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
        with pytest.raises(SystemExit):
            shadow._check_port_free(port, "T3 Code")  # pyright: ignore[reportPrivateUsage]
    assert f"cannot use 127.0.0.1:{port}" in capsys.readouterr().err
    shadow._check_port_free(port, "T3 Code")  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("env", [{}, {"IS_SANDBOX": "1", "IS_SANDBOX_AGENT": "claude"}])
def test_t3_run_refuses_outside_a_t3_session(env: dict[str, str]) -> None:
    done = subprocess.run(
        ["/bin/bash", str(SCRIPTS / "t3-run")],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "must be started through the sandboxed t3 command" in done.stderr


def t3_run(
    tmp_path: Path, *args: str, policy: bool = True, add: str = "true"
) -> tuple[int, str]:
    """t3-run with its fixed paths moved under ``tmp_path``."""
    real, rules = tmp_path / "t3", tmp_path / "policy.json"
    real.write_text(
        f'#!/bin/sh\n[ "$1 $2" != "project add" ] || {{ {add}; exit; }}\n'
        'echo "$T3CODE_HOME" "$@"\n'
    )
    real.chmod(0o755)
    if policy:
        rules.write_text("{}")
    text = (SCRIPTS / "t3-run").read_text()
    text = text.replace(f"{T3_DIST}/t3", real.as_posix())
    (tmp_path / "run").write_text(text.replace(T3_POLICY, rules.as_posix()))
    env = {"PATH": "/usr/bin:/bin", "HOME": "/h", "IS_SANDBOX": "1"}
    done = subprocess.run(
        ["/bin/bash", str(tmp_path / "run"), *args],
        cwd=REPO,
        env={**env, "IS_SANDBOX_AGENT": "t3"},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, (done.stdout + done.stderr).strip()


@pytest.mark.parametrize(
    ("args", "command"),
    [
        ([], "serve --host 127.0.0.1 --port 3773"),
        (["serve"], "serve --host 127.0.0.1 --port 3773"),
        (["start"], "serve --host 127.0.0.1 --port 3773"),
        (["--port", "3774"], "serve --host 127.0.0.1 --port 3774"),
        (["policy", "show"], "policy show"),
    ],
)
def test_t3_run_serves_on_loopback(
    tmp_path: Path, args: list[str], command: str
) -> None:
    code, out = t3_run(tmp_path, *args)
    assert code == 0 and out.splitlines()[0] == f"/h/.t3 {command}"
    assert ("are deleted when this server stops" in out) == command.startswith("serve")


@pytest.mark.parametrize(
    ("add", "said"),
    [
        ('test "$3" = "$PWD"', "will open with the project"),
        ("echo ProjectAlreadyExistsError: x; false", "will open with the project"),
        ("echo broken; false", "could not add the project"),
    ],
)
def test_t3_run_adds_the_project_and_serves_regardless(
    tmp_path: Path, add: str, said: str
) -> None:
    code, out = t3_run(tmp_path, add=add)
    assert code == 0 and said in out and "serve --host" in out


@pytest.mark.parametrize("folder", [".", "..", "~/x", "./x", "/w", "tests"])
def test_t3_run_refuses_a_folder(tmp_path: Path, folder: str) -> None:
    assert (REPO / "tests").is_dir()
    code, out = t3_run(tmp_path, folder)
    assert code == 2 and "start t3 from it" in out


def test_t3_run_needs_the_policy(tmp_path: Path) -> None:
    code, out = t3_run(tmp_path, policy=False)
    assert code == 1 and "is missing" in out


def layout(tmp_path: Path) -> Layout:
    return Layout(
        source=REPO,
        user_home=tmp_path / "user",
        home=str(tmp_path / "home"),
        prefix=tmp_path / "prefix",
    )


def test_t3_is_opt_in(tmp_path: Path) -> None:
    where, plain = layout(tmp_path), Options("1.0")
    run = where.system(f"{LIBEXEC}/t3-run")
    assert not from_env(REPO, {"HOME": "/h"})[1].with_t3
    opted = from_env(REPO, {"HOME": "/h", "WITH_T3": "1", "T3_VERSION": "0.1.16"})[1]
    assert opted.with_t3 and opted.t3_version == "0.1.16"
    for options in (plain, opted):
        placed = [a.path for a in plan_shadow(where, options) if isinstance(a, Write)]
        # Invariant 1 with it; without it, the user's own t3 is left alone.
        assert (where.system("/usr/local/bin/t3") in placed) == options.with_t3
        assert (run in placed) == options.with_t3
    assert plan_t3_policy(where, plain) == []


def test_the_policy_closes_remote_access(tmp_path: Path) -> None:
    where, options = layout(tmp_path), Options("1.0", with_t3=True)
    write = plan_t3_policy(where, options)[-1]
    assert isinstance(write, Write)
    limits = json.loads(write.data)["limits"]
    assert limits["clients"] == ["local-browser"]
    for name in ("connect", "linkedEnvironments", "previewTunnel", "webhookTasks"):
        assert limits[name] is False
    claude = {"locked": True, "binaryPath": "/usr/local/bin/claude"}
    providers = limits["providers"]
    assert providers == {
        "allowedDrivers": ["claudeAgent"],
        "instances": {"claudeAgent": claude},
    }


def test_the_launch_uses_the_bwrap_it_is_given() -> None:
    host = shadow.Host(find_tool=lambda name: f"/usr/bin/{name}")
    for given, run in (("bwrap", "/usr/bin/bwrap"), (JAIL_BWRAP, JAIL_BWRAP)):
        command, _ = shadow.terminal_command([given, "--x"], {}, host)
        assert command[0] == "/usr/bin/script"
        assert f"exec -c {run} --seccomp " in " ".join(command)


def test_the_jail_for_codex_has_a_bwrap_of_its_own(tmp_path: Path) -> None:
    where, options = layout(tmp_path), Options("1.0", with_t3=True)
    ours = where.system(JAIL_BWRAP)

    def copies() -> list[Write]:
        plan = plan_t3_policy(where, options)
        return [a for a in plan if isinstance(a, Write) and a.path == ours]

    assert copies() == []
    theirs = where.system("/usr/bin/bwrap")
    theirs.parent.mkdir(parents=True, exist_ok=True)
    theirs.write_bytes(b"\x7fELF")
    (copy,) = copies()
    assert (copy.data, copy.mode) == (b"\x7fELF", 0o755)


def test_each_set_of_agents_has_its_policy(tmp_path: Path) -> None:
    where, options = layout(tmp_path), Options("1.0", with_t3=True)
    written = {
        str(a.path): a.data
        for a in plan_t3_policy(where, options)
        if isinstance(a, Write)
    }
    accounts = (written.pop(str(where.system(JAIL_PASSWD))) or b"").decode()
    assert accounts.startswith(f"root:x:1000:0:root:{where.user_home}:")
    base = written.pop(str(where.system(T3_POLICY)))
    assert written[str(where.system(t3_policy_for(())))] == base
    assert len(written) == 4
    for names in (["codex"], ["pi"], ["pi", "codex"]):
        profile = with_agents(PROFILES, T3, names)
        policy = json.loads(written[str(where.system(profile.policy))])
        providers = policy["limits"].pop("providers")
        assert providers["allowedDrivers"] == ["claudeAgent", *sorted(names)]
        for name in names:
            want = {"locked": True, "binaryPath": f"/usr/local/bin/{name}"}
            assert providers["instances"][name] == want
        rest = json.loads(base)
        del rest["limits"]["providers"]
        auto = rest["settings"]["defaultRuntimeMode"]
        assert auto == {"value": "auto", "locked": False}
        assert policy == rest  # nothing else is loosened


@pytest.mark.parametrize("theirs", ['{"organization": "DLS"}', "[]", "not json"])
def test_an_administrators_policy_is_left_alone(tmp_path: Path, theirs: str) -> None:
    where, options = layout(tmp_path), Options("1.0", with_t3=True)
    dest = where.system(T3_POLICY)
    dest.parent.mkdir(parents=True)
    dest.write_text(theirs)
    *others, warning = plan_t3_policy(where, options)
    assert dest not in [a.path for a in others if isinstance(a, Write)]
    assert isinstance(warning, Warn) and "left unchanged" in warning.message
    dest.write_text('{"organization": "claude-sandbox"}')  # an older one of ours
    assert isinstance(plan_t3_policy(where, options)[-1], Write)


class Release:
    """Stands in for curl and tar over one T3 Code release."""

    def __init__(self, tmp_path: Path, *, good: bool = True, latest: str = "") -> None:
        tree = tmp_path / "t3-1.2.3-linux-x64"
        tree.mkdir(parents=True)
        (tree / "t3").write_text("#!/bin/sh\n")
        (tree / "t3").chmod(0o755)
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as tar:
            tar.add(tree, arcname=tree.name)
        self.archive = packed.getvalue()
        digest = hashlib.sha256(self.archive).hexdigest() if good else "0" * 64
        self.sums = f"{digest}  {tree.name}.tar.gz\n".encode()
        self.latest = latest or f"{system.T3_RELEASES}/tag/v1.2.3"
        self.calls: list[str] = []

    def __call__(
        self, argv: list[str], **_: Any
    ) -> "subprocess.CompletedProcess[bytes]":
        self.calls.append(argv[-1])
        out = b""
        if argv[-1].endswith("/latest"):
            out = self.latest.encode()
        elif argv[-1].endswith("SHA256SUMS"):
            out = self.sums
        elif argv[-1].endswith(".tar.gz"):
            out = self.archive
        else:
            with tarfile.open(argv[2]) as tar:
                tar.extractall(argv[-1], filter="tar")
        return subprocess.CompletedProcess(argv, 0, out, b"")


@pytest.fixture(autouse=True)
def tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "find_tool", lambda name: f"/usr/bin/{name}")  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]


def test_a_good_release_is_placed_once(tmp_path: Path) -> None:
    where, options, err = layout(tmp_path), Options("1", with_t3=True), io.StringIO()
    run = Release(tmp_path / "r")
    system.install_t3_binary(where, options, err, run, "x86_64")
    dest = where.system(T3_DIST)
    assert (dest / "t3").is_file() and err.getvalue() == ""
    assert (dest / ".sandbox-version").read_text() == "1.2.3\n"
    run.calls.clear()
    for again in (options, replace(options, t3_version="1.2.3")):
        system.install_t3_binary(where, again, err, run, "x86_64")
    system.install_t3_binary(where, Options("1"), err, run, "x86_64")
    assert run.calls == []


@pytest.mark.parametrize(
    ("machine", "good", "latest", "warning"),
    [
        ("riscv64", True, "", "supports Linux x64/arm64"),
        ("x86_64", False, "", "validation failed"),
        ("x86_64", True, "https://example.invalid/x", "invalid T3 Code release"),
    ],
)
def test_a_bad_release_is_not_placed(
    tmp_path: Path, machine: str, good: bool, latest: str, warning: str
) -> None:
    where, options, err = layout(tmp_path), Options("1", with_t3=True), io.StringIO()
    run = Release(tmp_path / "r", good=good, latest=latest)
    system.install_t3_binary(where, options, err, run, machine)
    assert warning in err.getvalue()
    assert not where.system(T3_DIST).exists()


class T3Installed(Probe):
    def mode(self, path: str) -> int:
        return stat.S_IFREG if path == f"{LIBEXEC}/t3-run" else 0


def test_the_name_is_the_sandboxes_only_where_t3_is_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "t3" in bwrap.entry_points(T3Installed())
    own = tmp_path / "t3"
    own.write_text("#!/bin/sh\n")
    own.chmod(0o755)
    monkeypatch.setattr(bwrap, "T3_RUN", str(tmp_path / "absent"))
    assert shadow.entry_point_problems(str(tmp_path)) == []  # claude launches
    monkeypatch.setattr(bwrap, "T3_RUN", str(own))
    assert shadow.entry_point_problems(str(tmp_path)) == [(str(own), "t3")]


def test_t3_only_leaves_the_other_agents_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []
    names = ("apt_install", "install_claude_binary", "install_codex_binary")
    for name in (*names, "install_pi_binary", "install_t3_binary"):
        monkeypatch.setattr(system, name, lambda *_, n=name: called.append(n))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    monkeypatch.setattr(installer, "STEPS", [("link_terminal_config", no_plan)])
    monkeypatch.setattr(installer, "check_shadow", lambda *_: None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    for name in ("probe_or_refuse", "warn_if_no_tun", "warn_if_old_passt"):
        monkeypatch.setattr(system, name, lambda *_: None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    where, options = layout(tmp_path), Options("1", image_build=True, with_t3=True)
    installer.install(where, options, io.StringIO(), io.StringIO(), t3_only=True)
    assert called == ["install_t3_binary"]
    installer.install(where, options, io.StringIO(), io.StringIO())
    assert len(called) == 6


def no_plan(layout: Layout, options: Options) -> list[Action]:
    return []
