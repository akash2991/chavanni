"""Cross-platform advisory file locking (`flock` on POSIX, `LockFileEx` on Windows)."""

from __future__ import annotations

import errno
import os

if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _LOCKFILE_FAIL_IMMEDIATELY = 0x00000001
    _LOCKFILE_EXCLUSIVE_LOCK = 0x00000002
    _ERROR_LOCK_VIOLATION = 33
    _ERROR_NOT_LOCKED = 158
    _ERROR_IO_PENDING = 997

    class _OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _LockFileEx = _kernel32.LockFileEx
    _LockFileEx.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_OVERLAPPED),
    ]
    _LockFileEx.restype = wintypes.BOOL

    _UnlockFileEx = _kernel32.UnlockFileEx
    _UnlockFileEx.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_OVERLAPPED),
    ]
    _UnlockFileEx.restype = wintypes.BOOL

    def lock_file(fd: int, *, exclusive: bool = True, blocking: bool = True) -> None:
        """Acquire a shared or exclusive lock on byte 0 of `fd`.

        Raises `BlockingIOError` when `blocking=False` and another handle holds a conflicting lock.
        """
        handle = msvcrt.get_osfhandle(fd)
        flags = 0
        if exclusive:
            flags |= _LOCKFILE_EXCLUSIVE_LOCK
        if not blocking:
            flags |= _LOCKFILE_FAIL_IMMEDIATELY
        overlapped = _OVERLAPPED()
        ok = _LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(overlapped))
        if not ok:
            err = ctypes.get_last_error()
            if err in (_ERROR_LOCK_VIOLATION, _ERROR_IO_PENDING):
                raise BlockingIOError(errno.EAGAIN, "File is locked by another process")
            raise ctypes.WinError(err)

    def unlock_file(fd: int) -> None:
        """Release a lock previously acquired with `lock_file` on `fd`.

        Treating `ERROR_NOT_LOCKED` as a no-op matches POSIX `flock(LOCK_UN)`.
        """
        handle = msvcrt.get_osfhandle(fd)
        overlapped = _OVERLAPPED()
        ok = _UnlockFileEx(handle, 0, 1, 0, ctypes.byref(overlapped))
        if not ok:
            err = ctypes.get_last_error()
            if err == _ERROR_NOT_LOCKED:
                return
            raise ctypes.WinError(err)
else:
    import fcntl

    def lock_file(fd: int, *, exclusive: bool = True, blocking: bool = True) -> None:
        """Acquire a shared or exclusive `flock` on `fd`.

        Raises `BlockingIOError` when `blocking=False` and another handle holds a conflicting lock.
        """
        op = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        if not blocking:
            op |= fcntl.LOCK_NB
        fcntl.flock(fd, op)

    def unlock_file(fd: int) -> None:
        """Release a lock previously acquired with `lock_file` on `fd`."""
        fcntl.flock(fd, fcntl.LOCK_UN)
