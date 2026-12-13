"""Links out of T3 Code's window: what is asked, and what opens."""

import base64
import html
import json
import os
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from claude_sandbox.host import t3_links
from claude_sandbox.host.t3_browser import find_browser
from claude_sandbox.host.t3_links import Links, Message

PORT = 3773
DOCS = "https://docs.python.org/3/?q=a&b#c"


class Browser:
    """The browser's end: what it was told, and the events it sends."""

    def __init__(self) -> None:
        self.sent: list[Message] = []
        self.shown: list[str] = []
        self.links = Links(PORT, self.sent.append, self.shown.append)

    def event(self, method: str, session: str = "", **params: Any) -> None:
        self.links.handle({"method": method, "sessionId": session, "params": params})

    def attach(self, name: str, opener: str = "") -> None:
        self.event(
            "Target.attachedToTarget",
            sessionId=f"s-{name}",
            targetInfo={"targetId": name, "url": "", "openerId": opener},
        )

    def request(self, name: str, url: str, frame: str = "") -> None:
        self.event(
            "Fetch.requestPaused",
            f"s-{name}",
            requestId="r",
            request={"url": url.partition("#")[0]}
            | ({"urlFragment": "#" + url.partition("#")[2]} if "#" in url else {}),
            frameId=frame or name,
        )

    def empty(self, *names: str) -> None:
        """Answer whether each window that was looked at is empty."""
        for m in self.told("Runtime.evaluate"):
            if "about:blank" in m["params"]["expression"]:
                value = m["sessionId"].removeprefix("s-") in names
                result = {"result": {"value": value}}
                self.links.handle({"id": m["id"], "result": result})

    def closed(self) -> list[str]:
        return [m["params"]["targetId"] for m in self.told("Target.closeTarget")]

    def asked(self) -> list[str]:
        """The sessions whose answer is awaited."""
        told = self.told("Runtime.evaluate")
        return [m["sessionId"] for m in told if m["params"]["expression"] == "answer"]

    def told(self, method: str) -> list[Message]:
        return [m for m in self.sent if m["method"] == method]

    def reply(self, method: str, **result: Any) -> None:
        self.links.handle({"id": self.told(method)[-1]["id"], "result": result})

    def t3(self) -> "Browser":
        """With T3 Code's page open."""
        self.links.start()
        self.attach("main")
        self.request("main", f"http://127.0.0.1:{PORT}/")
        return self

    def ask(self, url: str = DOCS, name: str = "question") -> None:
        """Up to the question's page being there."""
        self.request("main", url)
        self.attach(name)
        self.reply("Target.createTarget", targetId=name)
        self.event("Page.loadEventFired", f"s-{name}")

    def answer(self, value: str) -> None:
        self.reply("Runtime.evaluate", result={"value": value})


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [100.0]
    monkeypatch.setattr(t3_links.time, "monotonic", lambda: now[0])
    return now


def test_the_servers_pages_open_and_nothing_is_asked() -> None:
    b = Browser().t3()
    (attach,) = b.told("Target.setAutoAttach")
    assert attach["params"]["waitForDebuggerOnStart"] is True
    # Told to stop documents before it runs.
    order = [m["method"] for m in b.sent if m.get("sessionId") == "s-main"]
    last = order.index("Runtime.runIfWaitingForDebugger")
    assert order.index("Fetch.enable") < last
    assert order.index("Page.addScriptToEvaluateOnNewDocument") < last
    assert b.told("Fetch.continueRequest") and not b.told("Target.createTarget")


@pytest.mark.parametrize(("value", "opens"), [("open", [DOCS]), ("cancel", [])])
def test_a_link_opens_outside_only_after_the_question(
    value: str, opens: list[str]
) -> None:
    b = Browser().t3()
    b.ask()
    (stopped,) = b.told("Fetch.fulfillRequest")
    assert stopped["sessionId"] == "s-main"
    assert stopped["params"]["responseCode"] == 204  # the page stays
    assert b.asked() == ["s-question"] and b.shown == []
    b.answer(value)
    assert b.shown == opens
    b.empty()
    assert b.closed() == ["question"]  # T3 Code's own window stays
    b.event("Target.detachedFromTarget", sessionId="s-question")
    b.request("main", DOCS)
    assert len(b.told("Target.createTarget")) == 1 + len(opens)  # or waits


def test_each_refusal_makes_the_next_question_wait_longer(clock: list[float]) -> None:
    b = Browser().t3()

    def asks(after: float) -> bool:
        clock[0] += after
        before = len(b.told("Target.createTarget"))
        b.request("main", DOCS)
        return len(b.told("Target.createTarget")) > before

    def end(name: str, value: str) -> None:
        b.attach(name)
        b.reply("Target.createTarget", targetId=name)
        b.event("Page.loadEventFired", f"s-{name}")
        if value:
            b.answer(value)
        b.event("Target.detachedFromTarget", sessionId=f"s-{name}")

    assert asks(0)
    end("first", "cancel")
    assert not asks(2) and asks(2)
    end("second", "")  # closed
    assert not asks(8) and asks(2)
    end("third", "open")
    assert asks(0)
    for n in range(6):
        end(f"more{n}", "cancel")
        assert asks(61)  # a minute at most


@pytest.mark.parametrize("event", [True, False])
def test_a_link_that_chromium_started_on_by_itself(event: bool) -> None:
    b = Browser().t3()

    def arrives(name: str, **frame: str) -> None:
        b.attach(name)
        if event:
            b.event("Page.frameNavigated", f"s-{name}", frame=frame)
        else:
            b.reply("Page.getFrameTree", frameTree={"frame": frame})

    arrives("fine", id="fine", url=f"http://127.0.0.1:{PORT}/")
    arrives("down", id="down", unreachableUrl=f"http://127.0.0.1:{PORT}/")
    arrives("inner", id="x", parentId="inner", unreachableUrl=DOCS)
    assert not b.told("Target.createTarget")
    arrives("tab", id="tab", unreachableUrl=DOCS)
    assert len(b.told("Target.createTarget")) == 1
    b.empty("tab")
    assert b.closed() == ["tab"]


def test_so_is_that_links_own_address() -> None:
    b = Browser().t3()
    b.attach("tab")
    at = {"frameId": "tab", "url": "http://a.example/"}
    b.event("Page.frameStartedNavigating", "s-tab", **at)
    frame = {"id": "tab", "unreachableUrl": "https://a.example/"}
    b.event("Page.frameNavigated", "s-tab", frame=frame)
    b.attach("question")
    b.reply("Target.createTarget", targetId="question")
    b.event("Page.loadEventFired", "s-question")
    b.answer("open")
    assert b.shown == ["http://a.example/"]


def test_t3_codes_own_window_is_never_closed() -> None:
    b = Browser().t3()
    b.event("Page.frameNavigated", "s-main", frame={"unreachableUrl": DOCS})
    b.empty("main")
    assert b.closed() == []
    assert b.told("Page.navigate")[0]["params"]["url"] == f"http://127.0.0.1:{PORT}/"


@pytest.mark.parametrize(
    ("wanted", "stopped", "asked"),
    [
        ("http://a.example/x", "https://a.example/x", "http://a.example/x"),
        ("http://a.example/x", "https://b.example/", "https://b.example/"),
        ("https://a.example/", "https://a.example/", "https://a.example/"),
    ],
)
def test_the_address_is_the_links_own(wanted: str, stopped: str, asked: str) -> None:
    """Chromium tries https first for an http link."""
    b = Browser().t3()
    b.event("Page.frameStartedNavigating", "s-main", frameId="x", url="http://f/")
    b.event("Page.frameStartedNavigating", "s-main", frameId="main", url=wanted)
    b.ask(stopped)
    b.answer("open")
    assert b.shown == [asked]


def test_a_page_cannot_answer_for_the_user() -> None:
    b = Browser().t3()
    b.request("main", DOCS)
    # The page's own window turns up, and loads, while the question is made.
    b.attach("popup")
    b.event("Page.loadEventFired", "s-popup")
    b.reply("Target.createTarget", targetId="question")
    assert b.asked() == []
    b.attach("question")
    b.event("Page.loadEventFired", "s-question")
    assert b.asked() == ["s-question"]


def test_one_question_at_a_time(clock: list[float]) -> None:
    b = Browser().t3()
    b.ask()
    b.request("main", "https://example.com/")
    assert len(b.told("Target.createTarget")) == 1
    assert len(b.told("Fetch.fulfillRequest")) == 2
    b.event("Target.detachedFromTarget", sessionId="s-question")  # closed
    b.answer("open")  # too late
    assert b.shown == []
    clock[0] += 10
    b.ask("https://example.com/", "second")
    b.answer("open")
    assert b.shown == ["https://example.com/"]


def test_a_question_that_could_not_be_asked_does_not_block_the_next() -> None:
    b = Browser().t3()
    b.request("main", DOCS)
    b.reply("Target.createTarget")
    b.request("main", DOCS)
    b.attach("question")
    b.event("Target.detachedFromTarget", sessionId="s-question")
    b.reply("Target.createTarget", targetId="question")  # closed before this
    b.request("main", DOCS)
    assert len(b.told("Target.createTarget")) == 3


def test_a_window_opened_for_a_link_is_closed() -> None:
    b = Browser().t3()
    b.attach("popup")
    b.request("popup", DOCS)
    b.empty("popup")
    assert b.closed() == ["popup"]
    assert len(b.told("Target.createTarget")) == 1


def test_frames_and_odd_addresses_are_refused_without_a_question() -> None:
    b = Browser().t3()
    b.request("main", DOCS, frame="inside")
    for url in (f"http://127.0.0.1:{PORT}0/ x", "ftp://example.com/", 'http://a/"b'):
        b.request("main", url)
    b.request("main", DOCS + "x" * 8192)  # more than a program can be given
    assert len(b.told("Fetch.failRequest")) == 1
    assert len(b.told("Fetch.fulfillRequest")) == 4
    assert not b.told("Target.createTarget")
    b.request("main", f"http://127.0.0.1:{PORT}@example.com/")  # not the server
    assert len(b.told("Target.createTarget")) == 1


def test_empty_windows_are_closed(clock: list[float]) -> None:
    b = Browser().t3()
    b.attach("popup", opener="main")
    b.links.tidy()
    assert not b.told("Runtime.evaluate")
    clock[0] += 3
    b.links.tidy()
    b.empty("popup")
    assert b.closed() == ["popup"]
    b.links.tidy()
    assert len(b.told("Runtime.evaluate")) == 1  # once, and never T3 Code's own


@pytest.mark.parametrize(
    ("host", "internal"),
    [
        ("docs.python.org", False),
        ("8.8.8.8", False),
        ("10.1.2.3", True),
        ("127.0.0.1", True),
        ("169.254.169.254", True),
        ("::1", True),
        ("i22-ws001", True),
        ("printer.local.", True),
        ("localhost", True),
    ],
)
def test_private(host: str, internal: bool) -> None:
    assert t3_links.private(host) == internal


def page(url: str) -> str:
    return base64.b64decode(t3_links.question(url).partition(",")[2]).decode()


def test_the_question_shows_the_whole_address_as_text() -> None:
    text = page("https://docs.python.org@10.0.0.1/a?b=1&lt=<b>")
    assert "open <b>10.0.0.1</b>" in text and "internal network.</p>" in text
    assert "https://docs.python.org@10.0.0.1/a?b=1&amp;lt=&lt;b&gt;" in text
    assert "looks like an address on your internal" not in page(DOCS)


def test_the_button_names_the_site() -> None:
    """Whatever covers the rest, what is pressed says where it goes."""
    assert "disabled>Open docs.python.org</button>" in page(DOCS)
    assert "disabled>Open internal address 10.0.0.1</button>" in page("http://10.0.0.1")
    long = page(f"https://docs.python.org.{'a' * 60}.example.com/")
    assert "\N{HORIZONTAL ELLIPSIS}aaa" in long and "a.example.com</button>" in long


@pytest.mark.parametrize(
    ("host", "height"), [("claude.com", 331), ("a" * 60 + ".local", 430)]
)
def test_the_buttons_are_in_sight(tmp_path: Path, host: str, height: int) -> None:
    """With a long address, which gives way: 430 is the window as it opens, less
    Chromium's bars, and 331 is what an earlier one left."""
    browser = find_browser(os.environ)
    if browser is None:
        pytest.skip("no Chromium-based browser")
    page = base64.b64decode(
        t3_links.question(f"https://{host}/?{'a' * 600}").split(",")[1]
    ).decode()
    outer = tmp_path / "outer.html"
    outer.write_text(
        f"""<iframe style="border: 0; width: 588px; height: {height}px"
        srcdoc="{html.escape(page)}"></iframe><p id="result"></p><script>
        onload = function () {{
          var frame = document.querySelector("iframe");
          result.textContent = ["open", "no"].map(function (id) {{
            var button = frame.contentDocument.getElementById(id);
            var box = button.getBoundingClientRect();
            return id + ":" + (box.top >= 0 && box.bottom <= frame.clientHeight);
          }}).join(" ");
        }};</script>"""
    )
    shown = subprocess.run(
        [
            browser,
            *("--headless", "--no-sandbox", "--disable-gpu", "--dump-dom"),
            f"--user-data-dir={tmp_path / 'profile'}",
            outer.as_uri(),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout
    assert '<p id="result">open:true no:true</p>' in shown


def test_opener() -> None:
    def which(*there: str) -> Callable[..., str | None]:
        def find(name: str, path: str | None) -> str | None:
            return f"/{name}" if name in there else None

        return find

    both = which("xdg-open", "rundll32.exe")
    windows = ["/rundll32.exe", "url.dll,FileProtocolHandler"]
    assert t3_links.opener({}, True, both) == windows
    assert t3_links.opener({}, True, which("xdg-open")) == ["/xdg-open"]
    assert t3_links.opener({}, False, both) == ["/xdg-open"]
    assert t3_links.opener({}, False, which()) is None


def test_serve_speaks_the_pipes_framing(tmp_path: Path) -> None:
    (theirs, write), (read, ours) = os.pipe(), os.pipe()
    shown: list[str] = []
    done = threading.Thread(
        target=t3_links.serve, args=(PORT, read, write, shown.append)
    )
    done.start()
    assert json.loads(os.read(theirs, 4096).rstrip(b"\0"))["id"] == 1
    info = {"sessionId": "s", "targetInfo": {"targetId": "t", "url": ""}}
    event = json.dumps({"method": "Target.attachedToTarget", "params": info}).encode()
    os.write(ours, event[:9])  # in two pieces, then two at once
    os.write(ours, event[9:] + b'\0{"method": "Other"}\0')
    told = b""
    while b"runIfWaitingForDebugger" not in told:
        told += os.read(theirs, 4096)
    os.close(ours)
    done.join(5)
    assert not done.is_alive()
    for fd in (theirs, read, write):
        os.close(fd)


def test_open_outside_passes_one_argument(tmp_path: Path) -> None:
    out = tmp_path / "out"
    program = tmp_path / "open"
    script = f'printf "%s|" "$PWD" "$#" "$@" > {out}.new; mv {out}.new {out}'
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    t3_links.open_outside([str(program), "first"], "https://a/$(id)&b;c")
    for _ in range(100):
        if out.exists():
            break
        threading.Event().wait(0.05)
    assert out.read_text() == "/|2|first|https://a/$(id)&b;c|"
    t3_links.open_outside([str(tmp_path / "absent")], "https://a/")  # no error
