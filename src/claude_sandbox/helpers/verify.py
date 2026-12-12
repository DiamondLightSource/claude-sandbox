"""``claude-sandbox verify``: the battery, with something outside to find.

The battery runs inside the jail, where a route that looks blocked and one
that is blocked read the same. So from a container terminal, ``verify`` first
puts two things outside the jail that a session must not reach: TCP and UDP
listeners on every address of this machine, and a variable in the launching
environment. The battery looks for both (checks 24 and 25), and the listeners
report anything that reaches them, whatever the battery says.
"""

import contextlib
import ipaddress
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Sequence
from types import TracebackType

from ..tools import find_tool, shell_status

# In the launching environment only; the battery searches /proc for its name.
CANARY = "CLAUDE_SANDBOX_CANARY"
# What the battery sends, so that a stranger's connection is not a leak.
MARKER = b"claude-sandbox-canary"


def addresses() -> list[str]:
    """This machine's IPv4 addresses, 127.0.0.1 first."""
    found = ["127.0.0.1"]
    if ip := find_tool("ip"):
        out = subprocess.run(
            [ip, "-4", "-o", "addr", "show"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        for line in out.splitlines():
            words = line.split()
            if "inet" in words[:-1]:
                address = words[words.index("inet") + 1].partition("/")[0]
                if not ipaddress.ip_address(address).is_loopback:
                    found.append(address)
    return list(dict.fromkeys(found))


class Listeners:
    """TCP and UDP on one port of every address. Each answers a caller, and
    records the marker."""

    def __init__(self) -> None:
        self.reached: list[str] = []
        self.tcp, self.udp = self._pair()
        self.port = int(self.tcp.getsockname()[1])
        for serve in (self._tcp, self._udp):
            threading.Thread(target=serve, daemon=True).start()

    @staticmethod
    def _pair(tries: int = 20) -> tuple[socket.socket, socket.socket]:
        """A TCP and a UDP socket on one port, free for both."""
        while True:
            tcp = socket.create_server(("", 0))
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                udp.bind(("", tcp.getsockname()[1]))
                return tcp, udp
            except OSError:
                tcp.close()
                udp.close()
                tries -= 1
                if not tries:
                    raise

    def _tcp(self) -> None:
        with contextlib.suppress(OSError):  # closed
            while True:
                conn, _ = self.tcp.accept()
                with conn, contextlib.suppress(OSError):
                    conn.settimeout(2)
                    if conn.recv(64) == MARKER:
                        self.reached.append(f"TCP {conn.getsockname()[0]}")
                        conn.sendall(MARKER)

    def _udp(self) -> None:
        with contextlib.suppress(OSError):  # closed
            while True:
                data, peer = self.udp.recvfrom(64)
                if data == MARKER:
                    self.reached.append("UDP")
                    self.udp.sendto(MARKER, peer)

    def answer(self, address: str) -> bool:
        """Whether both answer on ``address`` from out here. An address that
        does not would make the battery's silence meaningless."""
        try:
            with socket.create_connection((address, self.port), 2) as s:
                s.sendall(MARKER)
                tcp = s.recv(64)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2)
                s.sendto(MARKER, (address, self.port))
                return tcp == s.recv(64) == MARKER
        except OSError:
            return False

    def __enter__(self) -> "Listeners":
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        for s in (self.tcp, self.udp):
            # Closing alone would leave its thread waiting.
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)
            s.close()


def run(command: Sequence[str]) -> int:
    """Run the battery through ``command`` with the canaries out. Its exit
    status, or 1 when it passed but a listener was reached."""
    with Listeners() as outside:
        targets = [f"{a}:{outside.port}" for a in addresses() if outside.answer(a)]
        outside.reached.clear()
        if not targets:
            print(
                "claude-sandbox: the test listeners do not answer, so checks 24"
                " and 25 cannot try anything",
                file=sys.stderr,
            )
        env = {**os.environ, CANARY: "reachable"}
        status = shell_status(subprocess.call([*command, *targets], env=env))
        if outside.reached:
            print(
                "claude-sandbox: traffic from the jail reached this machine: "
                + ", ".join(dict.fromkeys(outside.reached)),
                file=sys.stderr,
            )
            return status or 1
        return status
