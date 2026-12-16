#!/usr/bin/env python3
"""jail.py PORT -- CMD [ARG...]: run CMD so that it, and everything it ever starts, can open a network
connection to TCP port PORT only. Needs no root and no container capability, so it works where iptables is
refused (Runpod pods have no CAP_NET_ADMIN; ledger S0).

Two kernel mechanisms, both one-way (a process can tighten them, never loosen them; children inherit them):
  1. Landlock (ABI >= 4, Linux >= 6.7): TCP connect() is allowed to PORT and to no other port.
  2. seccomp filter: a socket may only be AF_UNIX, or AF_INET/AF_INET6 + SOCK_STREAM + TCP. So no UDP (no DNS,
     no QUIC), no raw, no netlink, no SCTP/MPTCP. sendto/sendmsg with MSG_FASTOPEN and io_uring are refused,
     since they can open a connection or a socket without the calls above.
What it does NOT stop: a TCP connection to port PORT on a host other than this one. There is no name lookup
inside the jail, so that needs a literal address of a machine listening on PORT.

Exit 3 = this kernel cannot do it (no Landlock network rules, or seccomp refused). Nothing is run then.
"""
import ctypes, os, platform, struct, sys

libc = ctypes.CDLL(None, use_errno=True)
libc.syscall.restype = ctypes.c_long
ARCH = {"x86_64": (0xC000003E, dict(socket=41, sendto=44, sendmsg=46, sendmmsg=307)),
        "aarch64": (0xC00000B7, dict(socket=198, sendto=206, sendmsg=211, sendmmsg=269))}


def die(msg, code=3):
    print(f"jail: {msg}", file=sys.stderr)
    sys.exit(code)


def landlock(port):
    abi = libc.syscall(444, None, 0, 1)                 # landlock_create_ruleset(NULL, 0, VERSION)
    if abi < 4:
        die(f"Landlock network rules need ABI 4; this kernel reports {abi} (errno {ctypes.get_errno()})")
    attr = struct.pack("QQ", 0, 1 << 1)                 # handled_access_fs = 0, handled_access_net = CONNECT_TCP
    fd = libc.syscall(444, attr, len(attr), 0)
    if fd < 0:
        die(f"landlock_create_ruleset failed, errno {ctypes.get_errno()}")
    rule = struct.pack("QQ", 1 << 1, port)              # allowed_access = CONNECT_TCP, port
    if libc.syscall(445, fd, 2, rule, 0) < 0:           # LANDLOCK_RULE_NET_PORT = 2
        die(f"landlock_add_rule failed, errno {ctypes.get_errno()}")
    if libc.syscall(446, fd, 0) < 0:
        die(f"landlock_restrict_self failed, errno {ctypes.get_errno()}")
    os.close(fd)
    return abi


def seccomp():
    arch, nr = ARCH.get(platform.machine()) or die(f"no syscall table for {platform.machine()}")
    ALLOW, KILL = 0x7FFF0000, 0x80000000
    deny = lambda e: 0x00050000 | e                     # SECCOMP_RET_ERRNO
    EPERM, EACCES, ENOSYS = 1, 13, 38
    prog, labels, fix = [], {}, []
    LD, JEQ, JSET, JGE, RET, AND = 0x20, 0x15, 0x45, 0x35, 0x06, 0x54

    def ins(code, k=0, jt=None, jf=None):               # jt/jf are label names; None = fall through
        fix.append((len(prog), jt, jf))
        prog.append([code, 0, 0, k])

    def label(name):
        labels[name] = len(prog)

    ins(LD, 4); ins(JEQ, arch, None, "kill")
    ins(LD, 0)
    if platform.machine() == "x86_64":
        ins(JGE, 0x40000000, "eperm", None)             # the x32 table: refuse it whole
    ins(JEQ, nr["socket"], "socket", None)
    ins(JEQ, nr["sendto"], "flags3", None)
    ins(JEQ, nr["sendmmsg"], "flags3", None)
    ins(JEQ, nr["sendmsg"], "flags2", None)
    for n in (425, 426, 427):                           # io_uring_setup / _enter / _register
        ins(JEQ, n, "enosys", None)
    ins(RET, ALLOW)
    label("socket")
    ins(LD, 16)                                         # args[0]: family
    ins(JEQ, 1, "allow", None)                          # AF_UNIX
    ins(JEQ, 2, "inet", None)                           # AF_INET
    ins(JEQ, 10, "inet", "eacces")                      # AF_INET6
    label("inet")
    ins(LD, 24); ins(AND, 0xF); ins(JEQ, 1, None, "eacces")     # args[1] & 0xf == SOCK_STREAM
    ins(LD, 32); ins(JEQ, 0, "allow", None); ins(JEQ, 6, "allow", "eacces")   # args[2]: 0 or IPPROTO_TCP
    label("flags3"); ins(LD, 40); ins(JSET, 0x20000000, "eperm", "allow")      # MSG_FASTOPEN
    label("flags2"); ins(LD, 32); ins(JSET, 0x20000000, "eperm", "allow")
    label("eperm"); ins(RET, deny(EPERM))
    label("eacces"); ins(RET, deny(EACCES))
    label("enosys"); ins(RET, deny(ENOSYS))
    label("kill"); ins(RET, KILL)
    label("allow"); ins(RET, ALLOW)
    for i, jt, jf in fix:
        for slot, name in ((1, jt), (2, jf)):
            if name is not None:
                off = labels[name] - i - 1
                if not 0 <= off < 256:
                    die(f"filter jump out of range at {i}", 1)
                prog[i][slot] = off
    raw = b"".join(struct.pack("HBBI", *p) for p in prog)
    buf = ctypes.create_string_buffer(raw, len(raw))
    fprog = struct.pack("HxxxxxxP", len(prog), ctypes.addressof(buf))
    if libc.prctl(38, 1, 0, 0, 0) != 0:                 # PR_SET_NO_NEW_PRIVS
        die(f"no_new_privs refused, errno {ctypes.get_errno()}")
    if libc.prctl(22, 2, ctypes.c_char_p(fprog), 0, 0) != 0:   # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        die(f"seccomp filter refused, errno {ctypes.get_errno()}")
    return len(prog)


def main(argv):
    if len(argv) < 3 or argv[1] != "--":
        die(__doc__, 2)
    port = int(argv[0])
    if libc.prctl(38, 1, 0, 0, 0) != 0:
        die(f"no_new_privs refused, errno {ctypes.get_errno()}")
    abi = landlock(port)
    n = seccomp()
    if os.environ.get("JAIL_VERBOSE"):
        print(f"jail: landlock abi {abi}, tcp connect only to port {port}; seccomp filter {n} instructions", file=sys.stderr)
    os.execvp(argv[2], argv[2:])


if __name__ == "__main__":
    main(sys.argv[1:])
