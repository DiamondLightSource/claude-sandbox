"""The commands that run on the host: the agent verbs, ``shell`` and ``clean``.

Each command takes the parsed namespace. The CLI puts the launcher options
in ``ns.opts`` (from :func:`claude_sandbox.host.options.parse`), and the
agent verbs and ``shell`` hand ``ns.opts.tail`` over untouched.
"""

import argparse
import os

from ..context import HOST, requires
from ..profiles import PROFILES, serving_port
from . import launcher
from . import t3_browser as browser
from .options import Options

# T3 Code is opt-in. Where it is not installed, /usr/local/bin/t3 may be the
# user's own command, which would run outside the jail, so the test is for a
# file that only the sandbox installs.
T3_SCRIPT = (
    f"[ -x {launcher.T3_RUN} ] ||"
    ' { echo "claude-sandbox: this image has no T3 Code: build one'
    ' with WITH_T3=1 and set CLAUDE_SANDBOX_IMAGE to it." >&2; exit 1; };'
    ' exec "$0" "$@"'
)


def options(ns: argparse.Namespace) -> Options:
    opts = ns.opts
    assert isinstance(opts, Options), "the CLI sets the launcher options"
    return opts


def session(ns: argparse.Namespace, command: list[str], *, pause: bool) -> int:
    """Run ``command`` in the project container; its exit status."""
    return launcher.launcher(options(ns)).session(command, pause=pause)


def forward(ns: argparse.Namespace) -> int:
    """Run the container's own ``claude-sandbox VERB ARGS`` (its installed
    version), so a helper typed on the host does what it does inside."""
    opts = options(ns)
    command = [f"{launcher.IN_CONTAINER}/claude-sandbox", opts.verb, *opts.tail]
    return session(ns, command, pause=False)


def agent(ns: argparse.Namespace, name: str) -> int:
    command = [f"{launcher.IN_CONTAINER}/{name}", *options(ns).tail]
    return session(ns, command, pause=True)


@requires(HOST)
def claude(ns: argparse.Namespace) -> int:
    """a sandboxed Claude Code session (the default)"""
    return agent(ns, "claude")


@requires(HOST)
def codex(ns: argparse.Namespace) -> int:
    """a sandboxed Codex session"""
    return agent(ns, "codex")


@requires(HOST)
def pi(ns: argparse.Namespace) -> int:
    """a sandboxed Pi session"""
    return agent(ns, "pi")


def container(ns: argparse.Namespace) -> tuple[str, str]:
    """This project's container: the engine's command, and the name."""
    it = launcher.Launcher(options(ns), os.environ)
    return it.engine, it.name


@requires(HOST)
def t3(ns: argparse.Namespace) -> int:
    """a sandboxed T3 Code server and its window (image built WITH_T3=1)"""
    opts = options(ns)
    opts.unmask_proc = True
    args = opts.tail
    command = [launcher.SH, "-c", T3_SCRIPT, f"{launcher.IN_CONTAINER}/t3", *args]
    port = serving_port(PROFILES["t3"], args)
    if not port or "--no-browser" in args:
        return session(ns, command, pause=True)
    with browser.alongside(port, container=container(ns)):
        return session(ns, command, pause=True)


def t3_browser_arguments(p: argparse.ArgumentParser) -> None:
    browser.arguments(p)


@requires(HOST)
def t3_browser(ns: argparse.Namespace) -> int:
    """reopen T3 Code's window, which can reach nothing but the server"""
    return browser.run(ns, container=() if ns.any_server else container(ns))


@requires(HOST)
def shell(ns: argparse.Namespace) -> int:
    """a plain, UNSANDBOXED shell in the container (e.g. for gh-auth)"""
    want = os.environ.get("CLAUDE_SANDBOX_SHELL") or launcher.detect_shell(os.environ)
    command = [launcher.SH, "-c", launcher.SHELL_SCRIPT, "_", want, *options(ns).tail]
    return session(ns, command, pause=False)


def clean_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--force", action="store_true", help="also remove running ones")
    p.add_argument("--images", action="store_true", help="also remove unused tags")


@requires(HOST)
def clean(ns: argparse.Namespace) -> int:
    """remove the STOPPED project containers (and their forge logins)"""
    launcher.launcher(options(ns)).clean(bool(ns.force), bool(ns.images))
    return 0
