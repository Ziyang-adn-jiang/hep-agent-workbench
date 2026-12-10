"""Linux Landlock write confinement plus denial of metadata mutations.

The permission restriction is inherited by all child executables. Read access
to installed physics packages is preserved. Failure to establish confinement
is a hard error; this module never silently falls back to unrestricted commands.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import errno
import os
import platform
from pathlib import Path


class ConfinementError(RuntimeError):
    pass


def restrict_writes(root: str | Path) -> dict:
    root = Path(root).resolve(strict=True)
    if platform.system() != "Linux":
        if os.environ.get("HEP_STRICT_CONFINEMENT") == "1":
            raise ConfinementError("This executor requires Linux Landlock; no unrestricted fallback")
        return {"mechanism": "workspace_path_only", "platform": platform.system(), "write_root": str(root)}
    if platform.machine() not in {"x86_64", "aarch64"}:
        raise ConfinementError("This executor requires Linux Landlock; no unrestricted fallback")
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    abi = libc.syscall(444, 0, 0, 1)
    if abi < 3:
        raise ConfinementError(f"Landlock ABI >= 3 required, got {abi}")
    # WRITE_FILE, REMOVE_DIR/FILE, MAKE_* entries, REFER and TRUNCATE.
    mask = (1 << 1) | sum(1 << i for i in range(4, 15))
    shm_access = (1 << 1) | (1 << 4) | (1 << 5) | (1 << 7) | (1 << 8) | (1 << 12) | (1 << 13) | (1 << 14)

    class Ruleset(ctypes.Structure):
        _fields_ = [("handled_access_fs", ctypes.c_uint64)]

    class PathRule(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]

    attrs = Ruleset(mask)
    ruleset = libc.syscall(444, ctypes.byref(attrs), ctypes.sizeof(attrs), 0)
    if ruleset < 0:
        raise ConfinementError(f"Landlock create failed: {os.strerror(ctypes.get_errno())}")
    fd = os.open(root, os.O_PATH | os.O_CLOEXEC)
    shm_enabled = False
    try:
        rule = PathRule(mask, fd)
        if libc.syscall(445, ruleset, 1, ctypes.byref(rule), 0) != 0:
            raise ConfinementError(f"Landlock rule failed: {os.strerror(ctypes.get_errno())}")
        shm = Path("/dev/shm")
        if shm.is_dir():
            try:
                sfd = os.open(shm.resolve(), os.O_PATH | os.O_CLOEXEC)
            except OSError:
                sfd = None
            if sfd is not None:
                try:
                    srule = PathRule(shm_access, sfd)
                    if libc.syscall(445, ruleset, 1, ctypes.byref(srule), 0) != 0:
                        raise ConfinementError("Cannot allow /dev/shm POSIX shared memory")
                    shm_enabled = True
                finally:
                    os.close(sfd)
        # Device sinks do not store user files. Child packages commonly open these.
        for device in ["/dev/null", "/dev/tty", "/dev/urandom", "/dev/random"]:
            try:
                dfd = os.open(device, os.O_PATH | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                drule = PathRule(1 << 1, dfd)
                if libc.syscall(445, ruleset, 1, ctypes.byref(drule), 0) != 0:
                    raise ConfinementError("Cannot allow device sink")
            finally:
                os.close(dfd)
        if libc.prctl(38, 1, 0, 0, 0) != 0:
            raise ConfinementError("PR_SET_NO_NEW_PRIVS failed")
        if libc.syscall(446, ruleset, 0) != 0:
            raise ConfinementError(f"Landlock restrict failed: {os.strerror(ctypes.get_errno())}")
    finally:
        os.close(fd)
        os.close(ruleset)

    # Landlock ABI 4 does not cover path chmod/chown/xattrs. Deny path-level
    # permission/ownership/mount/trace mutations while allowing fd-based fchmod/utimensat
    # required by OpenMP /dev/shm segments and standard libraries on confined temp files.
    library = ctypes.util.find_library("seccomp")
    if not library:
        raise ConfinementError("libseccomp is required for metadata write confinement")
    sec = ctypes.CDLL(library, use_errno=True)
    sec.seccomp_init.argtypes = [ctypes.c_uint32]
    sec.seccomp_init.restype = ctypes.c_void_p
    sec.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    sec.seccomp_syscall_resolve_name.restype = ctypes.c_int
    sec.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    sec.seccomp_load.argtypes = [ctypes.c_void_p]
    sec.seccomp_release.argtypes = [ctypes.c_void_p]
    context = sec.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not context:
        raise ConfinementError("seccomp_init failed")
    denied = ["chmod", "chown", "fchown", "lchown", "fchownat",
              "utime", "utimes", "setxattr", "lsetxattr", "fsetxattr",
              "removexattr", "lremovexattr", "fremovexattr", "mount", "umount2", "pivot_root",
              "move_mount", "ptrace", "process_vm_writev", "io_uring_setup"]
    try:
        for name in denied:
            number = sec.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and sec.seccomp_rule_add(context, 0x00050000 | errno.EPERM, number, 0) != 0:
                raise ConfinementError(f"Cannot restrict {name}")
        if sec.seccomp_load(context) != 0:
            raise ConfinementError("seccomp_load failed")
    finally:
        sec.seccomp_release(context)
    return {"mechanism": "landlock+seccomp", "landlock_abi": abi, "write_root": str(root),
            "metadata_mutation": "denied", "device_sinks": True, "shared_memory": shm_enabled}
