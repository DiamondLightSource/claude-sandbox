"""The jail's seccomp filter: which kinds of socket a session may create, and
no access to the kernel's keys.

The egress jail (``jail.py``) is a network namespace and a routing table, so
it only governs IP. Some socket families go elsewhere. The one that matters
is AF_VSOCK, a virtual machine's channel to its host: it ignores network
namespaces, so under WSL a session could connect to services on Windows.

The filter allows the families agents use and refuses the rest, rather than
naming the bad ones. A refused family gives EAFNOSUPPORT, what a kernel
without it would say. Two other ways to make a socket give ENOSYS, because a
filter cannot see the family they ask for:

- ``io_uring_setup``: a ring can create sockets without a system call. Callers
  fall back to ordinary I/O;
- 32-bit ``socketcall``, whose arguments are in memory, and the x32 ABI. A
  32-bit x86 program has no fallback, so it gets no sockets at all (ADR 31).

The calls on keys (``add_key``, ``request_key``, ``keyctl``) give ENOSYS too.
Keys belong to the user, not to a namespace, and may be Kerberos tickets. The
jail hides ``/proc/keys``, but a sandbox started inside it has its own /proc.

bwrap loads it (``--seccomp``) after its own set-up, for its PID 1 and every
process of the session, and does not start without it. It adds to the
container engine's filter; the strictest answer wins.

Standard library only: this module is on the launch path (ADR 26).
"""

import struct

AF_UNIX, AF_INET, AF_INET6, AF_NETLINK = 1, 2, 10, 16
FAMILIES = (AF_UNIX, AF_INET, AF_INET6, AF_NETLINK)

# Classic BPF, as linux/bpf_common.h and linux/seccomp.h define it.
_LOAD, _JEQ, _JGE, _RET = 0x20, 0x15, 0x35, 0x06
_NR, _ARCH, _ARG0 = 0, 4, 16  # offsets in struct seccomp_data, little-endian
ALLOW = 0x7FFF0000
KILL = 0x80000000
_ERRNO = 0x00050000
NO_FAMILY = _ERRNO | 97  # EAFNOSUPPORT
NO_SYSCALL = _ERRNO | 38  # ENOSYS

X32_BIT = 0x40000000
IO_URING_SETUP = 425  # the same on every architecture
# AUDIT_ARCH: ((socket, socketpair), system calls refused outright, where x32
# starts). Both of the first take the family as their first argument.
ARCHES: dict[int, tuple[tuple[int, ...], tuple[int, ...], int]] = {
    0xC000003E: ((41, 53), (IO_URING_SETUP, 248, 249, 250), X32_BIT),  # x86-64
    0x40000003: ((359, 360), (IO_URING_SETUP, 102, 286, 287, 288), 0),  # i386
    0xC00000B7: ((198, 199), (IO_URING_SETUP, 217, 218, 219), 0),  # arm64
    0x40000028: ((281, 288), (IO_URING_SETUP, 102, 309, 310, 311), 0),  # 32-bit arm
}

Instruction = tuple[int, int, int, int]


def program() -> list[Instruction]:
    """The filter: (code, jump if true, jump if false, operand) each. An
    architecture it does not know is killed."""
    out: list[Instruction] = [(_LOAD, 0, 0, _ARCH)]
    for arch, (sockets, refused, x32) in ARCHES.items():
        body: list[Instruction] = [(_LOAD, 0, 0, _NR)]
        if x32:
            body += [(_JGE, 0, 1, x32), (_RET, 0, 0, NO_SYSCALL)]
        for number in refused:
            body += [(_JEQ, 0, 1, number), (_RET, 0, 0, NO_SYSCALL)]
        for i, number in enumerate(sockets):  # if one, skip to the family
            body += [(_JEQ, len(sockets) - i, 0, number)]
        body += [(_RET, 0, 0, ALLOW), (_LOAD, 0, 0, _ARG0)]
        for family in FAMILIES:
            body += [(_JEQ, 0, 1, family), (_RET, 0, 0, ALLOW)]
        body += [(_RET, 0, 0, NO_FAMILY)]
        out += [(_JEQ, 0, len(body), arch), *body]
    return [*out, (_RET, 0, 0, KILL)]


def shell_redirect(fd: int) -> str:
    """Bash that gives a command the filter on ``fd``. Built in the shell that
    execs bwrap, so there is no file to go stale or be replaced; an empty or
    cut-off filter is one bwrap refuses."""
    data = b"".join(struct.pack("<HBBI", *instruction) for instruction in program())
    octal = "".join(f"\\{byte:03o}" for byte in data)
    return f"{fd}< <(printf '{octal}')"
