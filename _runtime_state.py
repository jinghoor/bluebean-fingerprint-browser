"""Private service state, process identity and startup serialization."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import tempfile
import time


def runtime_environment(data_root: Path, parent: dict | None = None) -> dict:
    """Give product children a stable temp root, independent of the installer.

    Setup's post-install launch inherits TEMP/TMP pointing at a disposable
    BlueBeanSetup-* directory. Setup removes it while the browser and DSH keep
    running, so Node's lazy spill/file services can subsequently fail ENOENT.
    Change only the child environment, never Windows' user/system settings.
    """
    environment = dict(os.environ if parent is None else parent)
    temporary = (Path(data_root) / "Temp").resolve()
    temporary.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        environment[name] = str(temporary)
    return environment


DSH_ENVIRONMENT_VERSION = 2


def dsh_environment(data_root: Path, home: Path, parent: dict | None = None) -> dict:
    """Start an embedded Harness without inheriting another Desktop's carrier.

    Keep intentional provider/proxy/permission settings. Desktop IPC facts,
    Electron switches and Node injection hooks belong to the launching process,
    not to this private CLI service. Bridge credentials are supplied separately
    from this product home's state file.
    """
    environment = runtime_environment(data_root, parent)
    for key in list(environment):
        name = key.upper()
        if (name.startswith(("DSH_DESKTOP_", "ELECTRON_")) or
                name in {"NODE_OPTIONS", "NODE_PATH", "DSH_WEB_URL",
                         "LAN_BRIDGE_URL", "LAN_BRIDGE_TOKEN", "DSH_HOME"}):
            environment.pop(key)
    environment["DSH_HOME"] = str(Path(home).resolve())
    environment["ELECTRON_RUN_AS_NODE"] = "1"
    return environment


def atomic_json(path: Path, value: dict) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2))


def atomic_text(path: Path, value: str) -> None:
    """Replace a file without modifying any other hardlink to its old inode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(value)
        # A Windows reader can briefly open the old file without delete sharing.
        # Retry only the rename, keeping the old file intact until it succeeds.
        delays = iter((.015, .035, .075, .15))
        while True:
            try:
                os.replace(temporary, path)
                break
            except OSError as exc:
                delay = next(delays, None)
                if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                    raise
                time.sleep(delay)
    finally:
        temporary.unlink(missing_ok=True)


def process_identity(pid: int) -> dict:
    if not pid:
        return {"alive": False}
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return {"alive": True}
        except OSError:
            return {"alive": False}
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = pointer
    kernel.CloseHandle.argtypes = [pointer]
    kernel.WaitForSingleObject.argtypes = [pointer, ctypes.c_uint32]
    kernel.QueryFullProcessImageNameW.argtypes = [pointer, ctypes.c_uint32,
                                                ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel.GetProcessTimes.argtypes = [pointer] + [ctypes.POINTER(ctypes.c_uint64)] * 4
    handle = kernel.OpenProcess(0x101000, False, pid)
    if not handle:
        return {"alive": False}
    try:
        if kernel.WaitForSingleObject(handle, 0) != 258:
            return {"alive": False}
        image = ctypes.create_unicode_buffer(32768)
        length = ctypes.c_uint32(len(image))
        if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(length)):
            return {"alive": True}
        times = [ctypes.c_uint64() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
            return {"alive": True, "image": image.value}
        return {"alive": True, "image": image.value, "started": times[0].value}
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def startup_lock(path: Path, timeout: float = 30):
    """Serialize launchers for one data directory; never lock another install."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        deadline = time.monotonic() + timeout
        while True:
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Service startup still busy: {path.name}")
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)
