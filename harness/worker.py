"""Run a reviewed Python entry after the launcher limits filesystem access."""

import ctypes
import errno
from pathlib import Path
import runpy
import sys


def restrict():
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_rule_add.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    context = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not context:
        raise RuntimeError("cannot create syscall filter")
    try:
        # Keep pure computation, including BLAS threads. Close network, process
        # inspection, process signalling and alternate asynchronous I/O routes.
        for name in (
            "socket",
            "socketpair",
            "ptrace",
            "process_vm_writev",
            "process_vm_readv",
            "io_uring_setup",
            "pidfd_getfd",
            "pidfd_send_signal",
            "kill",
            "tkill",
            "tgkill",
            "execve",
            "execveat",
            "fork",
            "vfork",
        ):
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            if nr >= 0 and lib.seccomp_rule_add(context, 0x50000 | errno.EPERM, nr, 0):
                raise RuntimeError("cannot add syscall restriction")
        if lib.seccomp_load(context):
            raise RuntimeError("cannot load syscall filter")
    finally:
        lib.seccomp_release(context)


if __name__ == "__main__":
    restrict()
    sys.argv.pop(0)
    sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
    runpy.run_path(sys.argv[0], run_name="__main__")
