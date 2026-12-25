"""Sandbox of a reviewed Python procedure: one policy, its translation for each host and the entry runner.

The policy: a procedure reads its staged files, the Python libraries and the system libraries. The sandbox denies writes,
reads of the content of other files, sockets, new processes, process inspection and signals to other processes.

harness/registry.py imports this file and prefixes the launch with command(root). The sandbox then runs this file as a
script. So this file imports only the standard library.
"""

import ctypes
import errno
import os
from pathlib import Path
import runpy
import sys

WORKER = Path(__file__).resolve()

# Policy: the system libraries and system files that a procedure can read on each host.
SYSTEM_LIBRARIES = {
    "linux": ("/usr/lib", "/usr/lib64"),
    "darwin": ("/usr/lib", "/System/Library", "/System/Volumes/Preboot/Cryptexes", "/private/var/db/dyld"),
}
SYSTEM_FILES = {
    "linux": ("/dev/urandom", "/etc/ld.so.cache"),
    "darwin": ("/", "/dev/urandom"),
}
# Policy: the kernel values that a procedure can read on macOS. A list without kern.proc* names keeps the arguments, the
# environment variables and the list of other processes closed.
SYSCTL_NAMES = (
    '(sysctl-name-prefix "hw.")',
    '(sysctl-name "kern.argmax" "kern.hostname" "kern.maxfilesperproc" "kern.osproductversion" "kern.osrelease" "kern.ostype"'
    ' "kern.osvariant_status" "kern.osversion" "kern.secure_kernel" "kern.usrstack64" "kern.version"'
    ' "sysctl.proc_cputype" "sysctl.proc_translated")',
)
# Policy: the denied system calls. Pure computation, including BLAS threads, stays available. The lists close network,
# process inspection, process signalling, new processes and alternate asynchronous input and output.
DENIED_SYSCALLS = {
    "linux": (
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
    ),
    # (deny default) of Seatbelt covers writes, the network and signals.
    "darwin": ("SYS_socket", "SYS_socketpair", "SYS_ptrace", "SYS_fork", "SYS_vfork", "SYS_posix_spawn"),
}


def command(root):
    """Return the command prefix that applies the policy to a procedure with its staged files at root.

    A host without a supported sandbox raises OSError, so it runs no procedure and the job stays retryable."""
    host = "linux" if sys.platform.startswith("linux") else sys.platform
    if host not in SYSTEM_LIBRARIES:
        raise OSError(f"no supported procedure sandbox on {sys.platform}")
    interpreter = Path(sys.executable).resolve()
    directories = {root, Path(sys.prefix), Path(sys.base_prefix), *map(Path, SYSTEM_LIBRARIES[host])}
    files = (interpreter, WORKER, *map(Path, SYSTEM_FILES[host]))
    translate = _seatbelt if host == "darwin" else _landlock
    return translate(interpreter, sorted(directories), files)


def _landlock(interpreter, directories, files):
    """Translate the policy for setpriv with Landlock. restrict() adds the denied system calls inside the sandbox."""
    args = ["/usr/bin/setpriv", "--no-new-privs", "--landlock-access", "fs"]
    for directory in directories:
        if directory.is_dir():
            args.extend(["--landlock-rule", f"path-beneath:execute,read-file,read-dir:{directory}"])
    for path in files:
        if path.exists():
            access = "execute,read-file" if path == interpreter else "read-file"
            args.extend(["--landlock-rule", f"path-beneath:{access}:{path}"])
    return args


def _seatbelt(interpreter, directories, files):
    """Translate the policy for sandbox-exec. Each path is a profile parameter, so a path needs no quoting.

    Seatbelt matches resolved paths. Path metadata stays readable, as under Landlock. The interpreter can replace itself
    with the same interpreter, and the sandbox stays active after that replacement."""
    parameters, rules = ["-D", f"INTERPRETER={interpreter}"], []
    for kind, paths in (("subpath", directories), ("literal", files)):
        for path in paths:
            name = f"P{len(rules)}"
            parameters += ["-D", f"{name}={path.resolve()}"]
            rules.append(f'({kind} (param "{name}"))')
    profile = "\n".join((
        "(version 1)",
        "(deny default)",
        '(allow process-exec (literal (param "INTERPRETER")))',
        "(allow file-read-metadata)",
        f"(allow file-read* file-map-executable {' '.join(rules)})",
        f"(allow sysctl-read {' '.join(SYSCTL_NAMES)})",
        "(deny process-info*)",
        "(allow process-info* (target self))",
        f"(deny syscall-unix (syscall-number {' '.join(DENIED_SYSCALLS['darwin'])}))",
    ))
    return ["/usr/bin/sandbox-exec", *parameters, "-p", profile]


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
        for name in DENIED_SYSCALLS["linux"]:
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            if nr >= 0 and lib.seccomp_rule_add(context, 0x50000 | errno.EPERM, nr, 0):
                raise RuntimeError("cannot add syscall restriction")
        if lib.seccomp_load(context):
            raise RuntimeError("cannot load syscall filter")
    finally:
        lib.seccomp_release(context)


def require_sandbox():
    """Stop unless a sandbox denies a write. Opening the null device for writing changes nothing without a sandbox."""
    try:
        open(os.devnull, "wb").close()
    except PermissionError:
        return
    raise SystemExit("no sandbox restricts this procedure")


# The launcher reads this line. Without it the host, and not the procedure, caused the failure.
STARTED = "eng-sk-worker: started\n"

if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        restrict()
    require_sandbox()
    sys.argv.pop(0)
    sys.path.insert(0, str(Path(sys.argv[0]).resolve().parent))
    sys.stderr.write(STARTED)
    sys.stderr.flush()
    runpy.run_path(sys.argv[0], run_name="__main__")
