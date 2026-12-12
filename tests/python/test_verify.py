"""``claude-sandbox verify`` outside the jail (helpers/verify.py): the
listeners and the variable the battery must not find."""

import argparse
import os
import socket
import sys

import pytest

from claude_sandbox import context
from claude_sandbox.context import CONTAINER
from claude_sandbox.helpers import commands, verify

# Stands in for the shadow: its arguments are the addresses, as the battery's.
REACH = """
import socket, sys
host, _, port = sys.argv[1].rpartition(":")
kind = {"tcp": socket.SOCK_STREAM, "udp": socket.SOCK_DGRAM}[KIND]
s = socket.socket(socket.AF_INET, kind); s.settimeout(5)
s.connect((host, int(port))); s.sendall(SENT)
print(s.recv(64) if SENT.startswith(b"claude") else "")
"""


def command(code: str, **names: object) -> list[str]:
    given = "".join(f"{name} = {value!r}\n" for name, value in names.items())
    return [sys.executable, "-c", given + code]


@pytest.mark.parametrize("kind", ["tcp", "udp"])
def test_traffic_that_arrives_fails_a_battery_that_passed(
    kind: str, capfd: pytest.CaptureFixture[str]
) -> None:
    assert verify.run(command(REACH, KIND=kind, SENT=verify.MARKER)) == 1
    assert f"reached this machine: {kind.upper()}" in capfd.readouterr().err


def test_a_strangers_connection_is_not_a_leak() -> None:
    assert verify.run(command(REACH, KIND="tcp", SENT=b"hello")) == 0


def test_the_battery_gets_the_addresses_the_variable_and_the_last_word(
    capfd: pytest.CaptureFixture[str],
) -> None:
    code = f"import os, sys; print(sys.argv[1:], os.environ[{verify.CANARY!r}])"
    assert verify.run(command(f"{code}; sys.exit(3)")) == 3
    out = capfd.readouterr().out
    assert out.startswith("['127.0.0.1:") and out.endswith("reachable\n")
    assert verify.CANARY not in os.environ


def test_addresses_that_do_not_answer_are_said_to_be_untested(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(verify, "addresses", lambda: ["192.0.2.1"])
    monkeypatch.setattr(verify.Listeners, "answer", lambda *_: False)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    assert verify.run(command("import sys; sys.exit(len(sys.argv) - 1)")) == 0
    assert "24 and 25 cannot try anything" in capfd.readouterr().err


def test_a_port_taken_for_udp_is_passed_over(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        other.bind(("", 0))
        taken, create = other.getsockname()[1], socket.create_server
        ports = iter([taken, 0])

        def server(_: tuple[str, int]) -> socket.socket:
            return create(("", next(ports)))

        monkeypatch.setattr(verify.socket, "create_server", server)
        with verify.Listeners() as outside:
            assert outside.port != taken
        ports = iter([taken])
        with pytest.raises(OSError):
            verify.Listeners._pair(1)  # pyright: ignore[reportPrivateUsage]


def test_an_address_of_another_machine_does_not_answer() -> None:
    with verify.Listeners() as outside:
        assert outside.answer("127.0.0.1")
        assert not outside.answer("0.0.0.1")


def test_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    assert verify.addresses()[0] == "127.0.0.1"
    monkeypatch.setattr(verify, "find_tool", lambda _: None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    assert verify.addresses() == ["127.0.0.1"]


def test_verify_runs_the_agents_own_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(context, "current", lambda: CONTAINER)
    monkeypatch.setattr(verify, "run", lambda argv: ran.append(argv) or 5)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType, reportUnknownMemberType]
    assert commands.verify(argparse.Namespace(agent="pi")) == 5
    assert ran == [["/usr/local/bin/pi", "--sandbox-verify"]]
