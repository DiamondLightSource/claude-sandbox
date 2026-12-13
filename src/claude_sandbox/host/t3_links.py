"""Links from T3 Code's window to other sites: ask, then open them in the
user's normal browser.

The window can reach only the T3 server, so such a link would fail there. But
the agent controls the page, and the normal browser can reach the internal
network with the user's logins. So nothing is opened until the user has seen
the whole address and agreed.

Chromium's ``--remote-debugging-pipe`` gives the launcher two file descriptors
to control the browser with. There is no port, and the page cannot reach them.
:class:`Links` stops each page's request for another site's document, and asks
in a window that it makes itself: the page that held the link has no handle on
it, so it can neither press its button nor change its text. A page may still
find a way to put something on top of it, as it can with a picture-in-picture
window, so the button itself names the site: whoever can press it can read it.

Standard library only.
"""

import base64
import contextlib
import html
import ipaddress
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, cast
from urllib.parse import urlsplit

Message = dict[str, Any]
Reply = Callable[[Message], None]

# The question. The button starts working when the window has been in front,
# undisturbed, for a second: one that appears under a moving mouse, or that the
# page covered until now, must not catch a click meant for something else.
# Nothing has the focus, so a key pressed in passing does nothing either.
# In a window too short for it all, the address gives way first, and scrolls.
# The buttons come last and are not pinned: whoever gets to them has passed the
# address and the warning.
PAGE = """<!doctype html><meta charset="utf-8"><title>Open a link?</title>
<style>
:root { color-scheme: light dark }
body { font: 15px system-ui, sans-serif; margin: 0; padding: 20px 24px 0;
  box-sizing: border-box; height: 100vh; display: flex; flex-direction: column }
h3, p { flex: none; margin: 0 0 12px; overflow-wrap: anywhere }
#url { flex: 0 1 auto; min-height: 3em; max-height: 9em; overflow-y: auto;
  font-family: monospace; border: 1px solid #888; padding: 8px }
#warning { color: #c33; font-weight: bold }
#warning:empty { display: none }
#buttons { flex: none; padding: 4px 0 12px }
button { font: inherit; padding: 6px 14px; margin: 0 8px 8px 0 }
button:disabled { pointer-events: none } /* so that the page sees the press */
</style>
<h3>Open this in your normal browser?</h3>
<p>A page in T3 Code's window asks to open <b>%(host)s</b>:</p>
<p id="url">%(url)s</p>
<p id="warning">%(warning)s</p>
<p>The agent may have chosen this address. Your normal browser can reach your
internal network, and has your logins.</p>
<div id="buttons"><button id="open" disabled>%(button)s</button><button
 id="no">Cancel</button></div>
<script>
var answer = new Promise(function (done) {
  var open = document.getElementById("open"), since = 0;
  ["pointerdown", "keydown"].forEach(function (type) {
    addEventListener(type, function () { if (open.disabled) since = 0; }, true);
  });
  setInterval(function () {
    if (!document.hasFocus() || document.hidden) since = 0;
    else since = since || performance.now();
    open.disabled = !since || performance.now() - since < 1000;
  }, 50);
  open.onclick = function (e) { if (e.isTrusted) done("open"); };
  document.getElementById("no").onclick = function () { done("cancel"); };
});
</script>"""

# Run in each page before its own scripts: no windows that stay on top. It does
# not reach a frame that Chromium gives a process of its own, such as a sandboxed
# one, so it is the button's text that has to hold.
NO_OVERLAYS = """delete window.documentPictureInPicture;
delete HTMLVideoElement.prototype.requestPictureInPicture;"""


def private(host: str) -> bool:
    """Whether ``host`` looks internal. A hint only: a name that looks public
    can stand for an internal address."""
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    name = host.rstrip(".").lower()
    return "." not in name or name.endswith(
        (".localhost", ".local", ".internal", ".lan", ".home.arpa")
    )


def web_address(url: str) -> bool:
    """Whether to offer ``url`` at all: http or https, and only characters that
    Chromium leaves in an address, so that no program it is handed to can take
    it for two arguments or for an option. Nor more of them than a program can
    be given."""
    return (
        len(url) <= 8192
        and re.fullmatch(r"https?://[!#-;=?-~]+", url) is not None
        and bool(urlsplit(url).hostname)
    )


def question(url: str) -> str:
    """The ``data:`` address of the window that asks about ``url``."""
    host = urlsplit(url).hostname or ""
    warning = "This looks like an address on your internal network." * private(host)
    # The end of a long name says whose it is.
    short = host if len(host) <= 40 else "\N{HORIZONTAL ELLIPSIS}" + host[-39:]
    page = PAGE % {
        "button": html.escape(f"Open {'internal address ' * private(host)}{short}"),
        "host": html.escape(host),
        "url": html.escape(url),
        "warning": html.escape(warning),
    }
    return "data:text/html;base64," + base64.b64encode(page.encode()).decode()


def opener(
    env: Mapping[str, str],
    wsl: bool,
    which: Callable[..., str | None] = shutil.which,
) -> list[str] | None:
    """The command that opens an address in the user's normal browser, which is
    the Windows one under WSL. Each is given the address as one argument."""
    if wsl and (rundll := which("rundll32.exe", path=env.get("PATH"))):
        return [rundll, "url.dll,FileProtocolHandler"]
    xdg = which("xdg-open", path=env.get("PATH"))
    return [xdg] if xdg else None


def open_outside(command: list[str], url: str) -> None:
    """Run ``command`` on ``url`` in a session of its own, so that closing T3
    Code's window does not end the user's browser. Not in the project: an older
    xdg-open, a shell script, can take ``*`` in an address for file names."""
    with contextlib.suppress(OSError):
        child = subprocess.Popen(
            [*command, url],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            cwd="/",
        )
        threading.Thread(target=child.wait, daemon=True).start()


def value_of(result: Message) -> object:
    """What an expression came to, from ``Runtime.evaluate``; None if it failed."""
    remote: Message = result.get("result") or {}
    return remote.get("value")


class Links:
    """One browser's links. ``send`` writes to its control pipe, and
    :meth:`handle` takes each message from it."""

    def __init__(
        self, port: int, send: Callable[[Message], None], show: Callable[[str], None]
    ) -> None:
        self.site = f"http://127.0.0.1:{port}"
        self._send, self._show = send, show
        self._next = 0
        self._replies: dict[int, Reply] = {}
        self._targets: dict[str, str] = {}  # session: its target
        self._main = ""  # the first session: T3 Code's own window
        self._wanted: dict[str, str] = {}  # session: where its page set off for
        self._link = ""  # what the open question is about, if there is one
        self._question = ""  # its target
        self._gone = ""  # the target that closed last
        self._ready: set[str] = set()  # targets whose page has loaded
        self._empty: dict[str, float] = {}  # windows a page opened: when to look
        self._refused = 0  # questions since the last one answered with Open
        self._quiet = 0.0  # no question until then

    def call(
        self, method: str, session: str = "", then: Reply | None = None, **params: Any
    ) -> None:
        self._next += 1
        if then:
            self._replies[self._next] = then
        message: Message = {"id": self._next, "method": method, "params": params}
        self._send(message | ({"sessionId": session} if session else {}))

    def start(self) -> None:
        """Attach to each window, now and before any new one runs."""
        self.call(
            "Target.setAutoAttach",
            autoAttach=True,
            waitForDebuggerOnStart=True,
            flatten=True,
            filter=[{"type": "page"}],
        )

    def handle(self, message: Message) -> None:
        if reply := self._replies.pop(message.get("id", 0), None):
            result: Message = message.get("result") or {}
            reply(result)
            return
        session = str(message.get("sessionId", ""))
        params: Message = message.get("params") or {}
        match message.get("method"):
            case "Target.attachedToTarget":
                self._attached(params["sessionId"], params["targetInfo"])
            case "Target.detachedFromTarget":
                self._detached(params["sessionId"])
            case "Fetch.requestPaused":
                self._requested(session, params)
            case "Page.frameStartedNavigating":
                if params["frameId"] == self._targets.get(session):
                    self._wanted[session] = params["url"]
            case "Page.frameNavigated":
                self._navigated(session, params["frame"])
            case "Page.loadEventFired":
                self._ready.add(self._targets.get(session, ""))
                self._listen()
            case _:
                pass

    def _attached(self, session: str, target: Message) -> None:
        self._targets[session] = target["targetId"]
        self._main = self._main or session
        pages = {"urlPattern": "*", "resourceType": "Document"}
        self.call("Fetch.enable", session, patterns=[pages])
        self.call("Page.enable", session)
        self.call(
            "Page.addScriptToEvaluateOnNewDocument",
            session,
            source=NO_OVERLAYS,
            runImmediately=True,
        )

        def tree(result: Message) -> None:
            root: Message = result.get("frameTree") or {}
            self._navigated(session, root.get("frame") or {})

        self.call("Page.getFrameTree", session, tree)  # it may be there already
        if target.get("openerId"):
            self._empty[session] = time.monotonic() + 2
        self.call("Runtime.runIfWaitingForDebugger", session)

    def _detached(self, session: str) -> None:
        self._gone = target = self._targets.pop(session, "")
        self._empty.pop(session, None)
        self._wanted.pop(session, None)
        self._ready.discard(target)
        if target and target == self._question:
            self._question = self._link = ""
            if self._refused:
                self._quiet = time.monotonic() + min(3**self._refused, 60)

    def _requested(self, session: str, params: Message) -> None:
        request = params["requestId"]
        url = params["request"]["url"] + params["request"].get("urlFragment", "")
        if url.startswith(f"{self.site}/"):
            self.call("Fetch.continueRequest", session, requestId=request)
            return
        # A frame in the page is not a link. The page's own frame has the
        # target's number.
        if params.get("frameId") != self._targets.get(session):
            self.call(
                "Fetch.failRequest", session, requestId=request, errorReason="Aborted"
            )
            return
        # "No content" leaves the page as it is. After a failure, Chromium would
        # try http where it had made https of it, and then show an error page.
        self.call("Fetch.fulfillRequest", session, requestId=request, responseCode=204)
        self._link_from(session, url)

    def _navigated(self, session: str, frame: Message) -> None:
        """A link opened with Ctrl, Shift or the middle button: Chromium starts
        on it before it can be stopped, and gets no further than its own error
        page, as the namespace has no such address."""
        url = str(frame.get("unreachableUrl") or "")
        if frame.get("parentId") or not url or url.startswith(f"{self.site}/"):
            return
        self._link_from(session, url)

    def _link_from(self, session: str, url: str) -> None:
        wanted = self._wanted.pop(session, "")
        if url == "https" + wanted.removeprefix("http"):
            url = wanted  # an internal site may have no https
        self._close_if_empty(session)  # opened for the link alone
        self._ask(url)

    def _close(self, session: str) -> None:
        if session == self._main:  # on an error page, after all
            self.call("Page.navigate", session, url=f"{self.site}/")
        elif target := self._targets.get(session):
            self.call("Target.closeTarget", targetId=target)

    def _ask(self, url: str) -> None:
        """One question at a time, and after each that is refused a longer wait
        for the next: a page could otherwise bury the user, or wear them out."""
        if self._link or time.monotonic() < self._quiet or not web_address(url):
            return
        self._link = url
        self._refused += 1

        def created(result: Message) -> None:
            # Only this number says which window is ours: the page can open
            # windows too, and one of those must not answer for the user.
            self._question = str(result.get("targetId", ""))
            if self._question in ("", self._gone):  # refused, or closed already
                self._question = self._link = ""
            self._listen()

        self.call(
            "Target.createTarget",
            then=created,
            url=question(url),
            newWindow=True,
            width=620,
            height=560,  # Chromium's own bars take up to 130 of it
        )

    def _listen(self) -> None:
        """Wait for the answer, once the question's page is there."""
        if not self._question or self._question not in self._ready:
            return
        self._ready.discard(self._question)  # once
        target, link = self._question, self._link
        session = next(s for s, t in self._targets.items() if t == target)

        def answered(result: Message) -> None:
            if target != self._question:  # closed
                return
            if value_of(result) == "open":
                self._refused = 0
                self._show(link)
            self._close(session)

        self.call(
            "Runtime.evaluate",
            session,
            answered,
            expression="answer",
            awaitPromise=True,
            returnByValue=True,
        )

    def _close_if_empty(self, session: str) -> None:
        def looked(result: Message) -> None:
            if value_of(result) is True:
                self._close(session)

        self._empty.pop(session, None)
        self.call(
            "Runtime.evaluate",
            session,
            looked,
            # Chromium's own page, where the profile's block list refused it.
            expression='location.protocol === "chrome-error:" ||'
            ' location.href === "about:blank" && !document.body?.hasChildNodes()',
            returnByValue=True,
        )

    def tidy(self) -> None:
        """Close the empty windows that links for other programs leave."""
        now = time.monotonic()
        for session in [s for s, when in self._empty.items() if when < now]:
            self._close_if_empty(session)


def serve(port: int, read: int, write: int, show: Callable[[str], None]) -> None:
    """Handle a browser's links until it closes its end of the pipe. Messages
    are JSON, each ended by a zero byte."""
    from select import select

    def send(message: Message) -> None:
        data = json.dumps(message).encode() + b"\0"
        while data:
            data = data[os.write(write, data) :]

    links = Links(port, send, show)
    buffer = b""
    with contextlib.suppress(OSError):  # the browser went
        links.start()
        while True:
            if select([read], [], [], 0.5)[0]:
                if not (data := os.read(read, 65536)):
                    return
                *messages, buffer = (buffer + data).split(b"\0")
                for message in messages:
                    links.handle(cast(Message, json.loads(message)))
            links.tidy()
