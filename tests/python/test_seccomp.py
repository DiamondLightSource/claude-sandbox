"""The jail's socket filter (seccomp.py), run by a small BPF interpreter and,
on Linux, loaded by the kernel."""

import ctypes
import errno
import os
import re
import socket
import struct
import subprocess
import sys

import pytest

from claude_sandbox import seccomp
from claude_sandbox.seccomp import ALLOW, KILL, NO_FAMILY, NO_SYSCALL

X86_64, I386, ARM64, ARM = 0xC000003E, 0x40000003, 0xC00000B7, 0x40000028


def verdict(arch: int, number: int, arg0: int = 0) -> int:
    data = struct.pack("<IIQ6Q", number, arch, 0, arg0, 0, 0, 0, 0, 0)
    program, pc, acc = seccomp.program(), 0, 0
    while True:
        code, yes, no, k = program[pc]
        pc += 1
        if code == 0x06:
            return k
        if code == 0x20:
            acc = struct.unpack_from("<I", data, k)[0]
        else:
            hit = {0x15: acc == k, 0x35: acc >= k}[code]
            pc += yes if hit else no


@pytest.mark.parametrize(
    ("arch", "number"),
    [
        *[(X86_64, 41), (I386, 359), (ARM64, 198), (ARM, 281)],  # socket
        *[(X86_64, 53), (I386, 360), (ARM64, 199), (ARM, 288)],  # socketpair
    ],
)
def test_only_the_listed_families(arch: int, number: int) -> None:
    allowed = [f for f in range(64) if verdict(arch, number, f) == ALLOW]
    assert allowed == [1, 2, 10, 16]  # Unix, IPv4, IPv6, netlink
    assert verdict(arch, number, 40) == NO_FAMILY  # AF_VSOCK
    # The kernel reads an int: high bits neither hide nor change the family.
    assert verdict(arch, number, 1 << 32 | 40) == NO_FAMILY


@pytest.mark.parametrize("arch", [X86_64, I386, ARM64, ARM])
def test_sockets_the_filter_cannot_inspect_are_refused(arch: int) -> None:
    assert verdict(arch, 425) == NO_SYSCALL  # io_uring_setup
    assert verdict(arch, 0) == ALLOW


@pytest.mark.parametrize(
    ("arch", "first"), [(X86_64, 248), (I386, 286), (ARM64, 217), (ARM, 309)]
)
def test_the_kernels_keys_are_refused(arch: int, first: int) -> None:
    # add_key, request_key and keyctl, and not the calls beside them.
    answers = [verdict(arch, n) for n in range(first - 1, first + 3)]
    assert answers == [ALLOW, NO_SYSCALL, NO_SYSCALL, NO_SYSCALL]


def test_other_abis() -> None:
    assert verdict(I386, 102) == verdict(ARM, 102) == NO_SYSCALL  # socketcall
    assert verdict(X86_64, 102) == ALLOW  # getuid there
    assert verdict(X86_64, 0x40000000 | 41, 40) == NO_SYSCALL  # x32
    assert verdict(0xC00000F3, 198, 2) == KILL  # riscv64: not known here


def filter_bytes() -> bytes:
    match = re.fullmatch(r"9< <\(printf '((?:\\[0-7]{3})+)'\)", redirect())
    assert match
    return bytes(int(octal, 8) for octal in match[1].split("\\")[1:])


def redirect() -> str:
    return seccomp.shell_redirect(9)


def test_the_shell_text_holds_the_program() -> None:
    size = struct.calcsize("<HBBI")
    data = filter_bytes()
    assert len(data) == size * len(seccomp.program())
    unpacked = [struct.unpack_from("<HBBI", data, i) for i in range(0, len(data), size)]
    assert unpacked == seccomp.program()


linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux")


@linux
def test_bash_passes_the_filter_on_the_descriptor() -> None:
    done = subprocess.run(
        ["/bin/bash", "-c", f"cat /dev/fd/9 {redirect()}"],
        capture_output=True,
        check=True,
    )
    assert done.stdout == filter_bytes()


@linux
def test_the_kernel_applies_it() -> None:
    """In a child: NO_NEW_PRIVS, load the filter, then make sockets."""
    data = filter_bytes()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the child's coverage is not collected
        status = 1
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            buffer = ctypes.create_string_buffer(data, len(data))
            fprog = struct.pack("@HP", len(data) // 8, ctypes.addressof(buffer))
            assert libc.prctl(38, 1, 0, 0, 0) == 0
            assert libc.prctl(22, 2, fprog, 0, 0) == 0
            socket.socket(socket.AF_INET).close()
            socket.socket(socket.AF_UNIX).close()
            try:
                socket.socket(40, socket.SOCK_STREAM)
            except OSError as e:
                status = 0 if e.errno == errno.EAFNOSUPPORT else 2
        finally:
            os._exit(status)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
