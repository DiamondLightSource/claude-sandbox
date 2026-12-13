#!/usr/bin/env python3
"""PROTOTYPE: a shell in a project's own devcontainer, with jailed agents.

Host needs: rootless podman and uv. Node and the devcontainer CLI are private
copies (NODE and CLI below). The project's files are never edited: its config is
read, the sandbox's needs are added, and the result goes to the CLI as an
override from a private folder.

The shell is in the container, not in the jail. claude, codex, pi and t3 run jailed
from it. t3 (see t3-background) runs in the background, and its window
opens here.

    launch.py [--port N] [--yes] [--recreate] [--no-start] [--no-browser] [PROJECT]

Throwaway code to learn from, not the start of the real launcher.
"""

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Generator
from pathlib import Path
from typing import Any

TOOLS = Path(
    os.environ.get("T3PROTO_TOOLS", Path.home() / ".cache/t3-sandbox-prototype")
)
CLI = TOOLS / "cli/package/devcontainer.js"
STATE = Path(
    os.environ.get("T3PROTO_STATE", Path.home() / ".local/state/t3-sandbox-prototype")
)
LABEL = "io.diamondlightsource.t3-sandbox.project"
LOGINS = "/user-terminal-config"
T3_RUN = "/usr/libexec/claude-sandbox/t3-run"
# This checkout's, not the released one: it needs no root on Ubuntu.
WINDOW = Path(__file__).resolve().parents[1] / "src/claude_sandbox/host/t3_browser.py"
T3 = Path(__file__).resolve().with_name("t3-background")
T3_IN_CONTAINER = "/usr/local/bin/t3-background"
# Gives bash and zsh their t3. The first line removes what an earlier version of
# this prototype left, which stops every agent from starting.
T3_SETUP = f"""
! grep -qs t3-sandbox /usr/local/sbin/t3 || rm /usr/local/sbin/t3
for rc in /etc/bash.bashrc /etc/zsh/zshrc; do
    [ ! -f $rc ] || grep -q {T3_IN_CONTAINER} $rc ||
        echo 't3() {{ {T3_IN_CONTAINER} "$@"; }}' >> $rc
done
"""
RUN = "/run/t3-sandbox"  # its files in the container
Config = dict[str, Any]


def stop(message: str) -> None:
    sys.exit(f"t3-sandbox: {message}")


def say(message: str) -> None:
    print(f"t3-sandbox: {message}", file=sys.stderr, flush=True)


def node() -> str:
    found = sorted(TOOLS.glob("venv/lib/python*/site-packages/nodejs_wheel/bin/node"))
    if not found:
        stop(f"no private Node under {TOOLS}: run setup.sh first")
    return str(found[0])


def podman(*args: str, **kw: Any) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(["podman", *args], text=True, **kw)


def devcontainer(
    command: str, *args: str, **kw: Any
) -> "subprocess.CompletedProcess[str]":
    argv = [node(), str(CLI), command, "--docker-path", "podman", *args]
    return subprocess.run(argv, text=True, **kw)


# --- the project's config ----------------------------------------------------


def read_config(project: Path, label: str) -> Config:
    """The project's devcontainer.json, parsed by the CLI (it is JSONC). Local
    variables are filled in; ${devcontainerId} and ${containerEnv:X} are kept."""
    done = devcontainer(
        "read-configuration",
        *("--workspace-folder", str(project), "--id-label", label),
        capture_output=True,
    )
    if done.returncode:
        stop(f"cannot read the devcontainer config:\n{done.stderr[-1500:]}")
    config: Config = json.loads(done.stdout)["configuration"]
    config.pop("configFilePath", None)
    return config


def mount_fields(mount: Any) -> dict[str, str]:
    """A mount as a dict, whether it was written as an object or a string."""
    if isinstance(mount, dict):
        return {str(k): str(v) for k, v in mount.items()}
    fields = dict(p.partition("=")[::2] for p in str(mount).split(","))
    for short, full in (("src", "source"), ("dst", "target"), ("destination", "target")):
        if short in fields:
            fields[full] = fields.pop(short)
    return fields


def refuse_unsupported(config: Config) -> None:
    if "dockerComposeFile" in config:
        stop("Docker Compose devcontainers are not supported.")
    for key in ("remoteUser", "containerUser"):
        if config.get(key) not in (None, "root", "0"):
            stop(f"the devcontainer must run as root, but {key} is {config[key]!r}.")
    if config.get("privileged"):
        stop("a privileged devcontainer defeats the sandbox.")
    everything = json.dumps([config.get("mounts"), config.get("runArgs")])
    if re.search(r"(podman|docker|containerd)[^\"]*\.sock", everything):
        stop("the devcontainer is given a container engine's socket: that is an escape.")
    for arg in config.get("runArgs", []):
        if re.fullmatch(r"--net(work)?(=.*)?", arg) and not arg.endswith("=host"):
            stop(f"the T3 Code window needs host networking, but runArgs has {arg!r}.")


def inject(config: Config, volume: str, logins: Path) -> tuple[Config, list[str]]:
    """The config with the sandbox's needs added, and what was added."""
    new = json.loads(json.dumps(config))
    added: list[str] = []
    args: list[str] = new.setdefault("runArgs", [])
    if not any(a in ("--net=host", "--network=host") for a in args):
        args.append("--network=host")
        added.append("--network=host")
    for arg in (
        "--device=/dev/net/tun",
        "--security-opt=label=disable",
        "--security-opt=unmask=/proc/*",
    ):
        if arg not in args:
            args.append(arg)
            added.append(arg)
    ours = {
        LOGINS: {"source": str(logins), "target": LOGINS, "type": "bind"},
        "/root/.t3": {"source": volume, "target": "/root/.t3", "type": "volume"},
    }
    # Ours replace the project's, so that it cannot choose where logins live.
    kept = [m for m in new.get("mounts", []) if mount_fields(m).get("target") not in ours]
    new["mounts"] = [*kept, *ours.values()]
    added += [f"{m['source']} -> {m['target']}" for m in ours.values()]
    return new, added


# --- approval ----------------------------------------------------------------


def fingerprint(project: Path, config: Config) -> str:
    """Changes when the config or any file in .devcontainer does, or the
    Dockerfile. A host command's script elsewhere in the project is NOT seen."""
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode())
    folder = project / ".devcontainer"
    files = sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []
    build = config.get("build") or {}
    if name := build.get("dockerfile") or config.get("dockerFile"):
        base = folder if folder.is_dir() else project
        files.append((base / name).resolve())
    for path in files:
        digest.update(os.path.relpath(path, project).encode() + b"\0")
        digest.update(path.read_bytes() if path.is_file() else b"missing")
    return digest.hexdigest()


def approve(project: Path, config: Config, record: Path, yes: bool) -> None:
    """Ask before using a devcontainer that is new, or changed since last time:
    the agent can edit it, and parts of it act on the host."""
    now = fingerprint(project, config)
    before = record.read_text().strip() if record.is_file() else ""
    if now == before:
        return
    say(f"this project's devcontainer is {'CHANGED' if before else 'new'}. It would:")
    if command := config.get("initializeCommand"):
        say(f"  run ON THE HOST: {command}")
    for mount in config.get("mounts", []):
        fields = mount_fields(mount)
        if fields.get("type") != "volume":
            say(f"  mount from the host: {fields.get('source')} -> {fields.get('target')}")
    if where := config.get("workspaceMount"):
        say(f"  mount the workspace as: {where}")
    if args := config.get("runArgs"):
        say(f"  pass to podman: {' '.join(args)}")
    if not yes:
        if not sys.stdin.isatty():
            stop("not approved: no terminal to ask on (--yes approves).")
        if input("t3-sandbox: use it? [y/N] ").strip().lower() != "y":
            stop("not approved.")
    record.write_text(now + "\n")


# --- the container -----------------------------------------------------------


def up(
    project: Path, label: str, override: Path, recreate: bool, trace: bool
) -> tuple[str, str]:
    done = devcontainer(
        "up",
        *("--workspace-folder", str(project), "--id-label", label),
        *("--override-config", str(override)),
        *(["--remove-existing-container"] if recreate else []),
        *(["--log-level", "trace"] if trace else []),
        # Given a terminal, the CLI puts it in raw mode while it sets up, and
        # then newlines no longer return to the first column.
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    )
    try:
        result = json.loads(done.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        stop("the devcontainer CLI gave no result.")
    if result.get("outcome") != "success":
        stop(f"the devcontainer did not start: {result.get('message')}")
    # The image can name a user too, which the config alone does not show.
    if result["remoteUser"] != "root":
        podman("rm", "-f", "-t", "1", result["containerId"], capture_output=True)
        stop(f"the devcontainer must run as root; its image uses {result['remoteUser']!r}.")
    return result["containerId"], result["remoteWorkspaceFolder"]


def install_sandbox(container: str, version: str) -> None:
    """Put the pinned sandbox in, unless the project did so itself: the
    documented `uvx claude-sandbox install`, with the host's own uv if the
    container has none."""
    if podman("exec", container, "test", "-x", T3_RUN).returncode == 0:
        say("the sandbox is already installed.")
        return
    if podman("exec", container, "sh", "-c", "command -v apt-get >/dev/null").returncode:
        stop("the devcontainer must be Debian or Ubuntu: it has no apt-get.")
    if podman("exec", container, "sh", "-c", "command -v uvx >/dev/null").returncode:
        for tool in ("uv", "uvx"):
            found = shutil.which(tool)
            if found is None:
                stop(f"{tool} is not on PATH.")
            target = f"{container}:/usr/local/bin/{tool}"
            podman("cp", os.path.realpath(found), target, check=True)
    say(f"installing claude-sandbox {version}...")
    done = podman(
        *("exec", "-e", "WITH_T3=1", container),
        *("uvx", f"claude-sandbox@{version}", "install"),
        capture_output=True,
    )
    if done.returncode:
        stop(f"the sandbox did not install:\n{(done.stdout + done.stderr)[-3000:]}")


def copy_git_identity(container: str, project: Path) -> None:
    """VS Code copies the user's git name and email in; the CLI does not."""
    for key in ("user.name", "user.email"):
        asked = ("exec", container, "git", "config", "--global", key)
        if podman(*asked, stdout=subprocess.DEVNULL).returncode:
            mine = subprocess.run(
                ["git", "-C", str(project), "config", key], text=True, capture_output=True
            ).stdout.strip()
            if mine:
                podman(*asked, mine, check=True)


# --- the window --------------------------------------------------------------


def server(port: int) -> str | None:
    """Which socket listens on the port: another server's has another number."""
    for line in Path("/proc/net/tcp").read_text().splitlines()[1:]:
        fields = line.split()
        if fields[3] == "0A" and fields[1] in (
            f"0100007F:{port:04X}",
            f"00000000:{port:04X}",
        ):
            return fields[9]
    return None


def answering(port: int) -> bool:
    """Listening is not enough: the jail's relay is up before the server."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


@contextlib.contextmanager
def windows(
    project: Path, container: str, session: str, port: int, log: Path
) -> Generator[None]:
    """Open claude-sandbox's confined window each time a server starts on the port,
    if it is this container's, and when the shell asks for it again. The window
    closes when that server ends. Closing the window leaves the server running."""
    ended, asked = threading.Event(), threading.Event()
    # Ends with the shell, as podman would leave it running in the container.
    follow = (
        f"for _ in $(seq 300); do [ ! -s {RUN}/session.{session} ] || break;"
        f" sleep 0.2; done; read -r pid _ < {RUN}/session.{session};"
        f' exec tail -n 0 -f --pid="$pid" {RUN}/window.{session}'
    )
    asking = subprocess.Popen(
        ["podman", "exec", container, "sh", "-c", follow],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # Ctrl-C is the shell's
    )

    def listen() -> None:
        assert asking.stdout
        for _ in asking.stdout:
            asked.set()

    opened: list[subprocess.Popen[bytes]] = []
    command = [sys.executable, "-I", str(WINDOW), "--port", str(port)]
    command += ["--container", "podman", container]

    def watch() -> None:
        shown = server(port)  # another terminal's, which has its own window
        while not ended.wait(1):
            now = server(port)
            again = now == shown and asked.is_set()
            if now is None or (now == shown and not again) or not answering(port):
                continue
            shown = now
            with log.open("wb") as out:
                # Its own session, so that one signal ends the browser too. From
                # the project's folder: the browser's profile is per folder.
                child = subprocess.Popen(
                    command,
                    cwd=project,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=out,
                    start_new_session=True,
                )
            opened.append(child)
            status = child.wait()
            asked.clear()  # while it was open
            if status and not ended.is_set():
                # The shell has the terminal in raw mode.
                print(f"\r\nt3-sandbox: no window; see {log}\r", file=sys.stderr)

    threading.Thread(target=listen, daemon=True).start()
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield
    finally:
        ended.set()
        asking.terminate()
        for child in opened:
            if child.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGTERM)
        watcher.join(15)


# --- the shell ---------------------------------------------------------------


def shell(container: str, exec_args: list[str], session: str, port: int) -> int:
    """The user's usual shell, or bash, until it ends or this terminal does."""
    settings = {
        "SESSION": session,
        "PORT": port,
        "SHELL": Path(os.environ.get("SHELL") or "bash").name,
    }
    try:
        return devcontainer(
            "exec",
            *exec_args,
            *("env", *(f"T3_SANDBOX_{k}={v}" for k, v in settings.items())),
            *(T3_IN_CONTAINER, "_session"),
        ).returncode
    finally:
        # If our terminal closed, the shell and what it started would run on
        # unseen. After an ordinary exit there is nothing left to end.
        end = ("exec", container, T3_IN_CONTAINER, "_end", session)
        podman(*end, capture_output=True)


def main() -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("project", nargs="?", type=Path, default=Path.cwd())
    p.add_argument("--port", type=int, default=3773)
    p.add_argument("--yes", action="store_true", help="approve the devcontainer")
    p.add_argument("--recreate", action="store_true")
    p.add_argument("--trace", action="store_true", help="log all the CLI does")
    p.add_argument("--no-start", action="store_true", help="open no shell")
    p.add_argument("--no-browser", action="store_true", help="open no T3 Code window")
    p.add_argument("--logins", type=Path, default=Path.home() / ".config/terminal-config")
    p.add_argument("--sandbox", default="5.4.0b4", help="claude-sandbox version")
    ns = p.parse_args()

    project: Path = ns.project.resolve()
    if os.getuid() == 0:
        stop("run it as an ordinary user, with rootless podman.")
    name = re.sub(r"[^a-z0-9_.-]", "-", project.name.lower())[:30]
    key = f"{name}-{hashlib.sha256(os.fsencode(project)).hexdigest()[:12]}"
    label = f"{LABEL}={project}"
    state = STATE / key
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    ns.logins.mkdir(parents=True, exist_ok=True)

    config = read_config(project, label)
    refuse_unsupported(config)
    approve(project, config, state / "approved", ns.yes)
    merged, added = inject(config, f"t3-sandbox-{key}", ns.logins)
    say("added for the sandbox: " + ", ".join(added))
    override = state / "devcontainer.json"
    override.write_text(json.dumps(merged, indent=2))

    container, folder = up(project, label, override, ns.recreate, ns.trace)
    install_sandbox(container, ns.sandbox)
    copy_git_identity(container, project)
    say(f"ready: container {container[:12]}, project at {folder}")
    if ns.no_start:
        print(json.dumps({"container": container, "folder": folder, "label": label}))
        return 0
    if server(ns.port):
        say(f"port {ns.port} is in use, by T3 Code in another terminal or something else.")
    # Leave by exception, so that the shell and the window are ended too.
    for signum in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(signum, lambda *_: sys.exit(1))
    exec_args = ["--workspace-folder", str(project), "--id-label", label]
    exec_args += ["--override-config", str(override)]
    podman("cp", str(T3), f"{container}:{T3_IN_CONTAINER}", check=True)
    podman("exec", container, "sh", "-c", T3_SETUP, check=True)
    session = str(os.getpid())
    opening = (
        contextlib.nullcontext()
        if ns.no_browser
        else windows(project, container, session, ns.port, state / "browser.log")
    )
    with opening:
        return shell(container, exec_args, session, ns.port)


if __name__ == "__main__":
    sys.exit(main())
