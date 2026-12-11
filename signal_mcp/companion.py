"""Signal Desktop companion process detection and detached auto-start (Rule 17).

Ensures Signal Desktop is running in the background/tray before read/search/export/watch
operations access Signal Desktop's SQLite database, preventing stale reads after a reboot.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

_LAUNCH_LOCK = threading.Lock()
_LAST_LAUNCH_ATTEMPT_MONO: float = 0.0
_LAUNCH_COOLDOWN_SECONDS: float = 45.0
_DEFAULT_SYNC_WAIT_SECONDS: float = 4.0


def _auto_start_disabled_by_env() -> bool:
    val = (os.environ.get("ROSHI_SIGNAL_AUTO_START") or "").strip().lower()
    return val in {"0", "false", "no", "off"}


def _default_sync_wait() -> float:
    raw = (os.environ.get("ROSHI_SIGNAL_SYNC_WAIT_SECONDS") or "").strip()
    if raw:
        try:
            return max(0.0, min(30.0, float(raw)))
        except ValueError:
            pass
    return _DEFAULT_SYNC_WAIT_SECONDS


def default_signal_desktop_dir() -> Path:
    env_dir = os.environ.get("SIGNAL_DESKTOP_DIR")
    if env_dir:
        return Path(env_dir)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Signal"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Signal"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Signal"


def is_signal_desktop_running() -> tuple[bool, list[int]]:
    """Return `(is_running, pids)` for the local Signal Desktop process."""
    pids: list[int] = []
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Signal.exe", "/NH", "/FO", "CSV"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=creationflags,
            )
            if res.returncode == 0 and res.stdout:
                reader = csv.reader(io.StringIO(res.stdout))
                for row in reader:
                    if len(row) >= 2 and row[0].strip().lower() == "signal.exe":
                        try:
                            pids.append(int(row[1].strip()))
                        except ValueError:
                            pass
        except Exception:
            pass
        return (bool(pids), pids)

    if sys.platform == "darwin":
        for cmd in (["pgrep", "-x", "Signal"], ["pgrep", "-f", "/Signal.app/Contents/MacOS/Signal"]):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if res.returncode == 0 and res.stdout.strip():
                    for line in res.stdout.splitlines():
                        try:
                            pids.append(int(line.strip()))
                        except ValueError:
                            pass
                    if pids:
                        return (True, sorted(set(pids)))
            except Exception:
                pass
        return (False, [])

    # Linux / POSIX
    my_pid = os.getpid()
    for cmd in (["pgrep", "-x", "signal-desktop"], ["pgrep", "-f", r"(^|/)signal-desktop(\s|$)"]):
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if res.returncode == 0 and res.stdout.strip():
                for line in res.stdout.splitlines():
                    try:
                        pid = int(line.strip())
                        if pid != my_pid:
                            pids.append(pid)
                    except ValueError:
                        pass
                if pids:
                    return (True, sorted(set(pids)))
        except Exception:
            pass
    return (False, [])


def find_signal_desktop_binary() -> tuple[list[str] | None, str | None]:
    """Locate the Signal Desktop executable and return `(launch_argv_prefix, display_path)`."""
    env_bin = (os.environ.get("SIGNAL_DESKTOP_BIN") or "").strip()
    if env_bin:
        p = Path(env_bin).expanduser()
        if p.exists():
            if sys.platform == "darwin" and p.suffix == ".app":
                return (["open", "-g", "-a", str(p)], str(p))
            if sys.platform == "darwin":
                return ([str(p)], str(p))
            return ([str(p), "--start-in-tray"], str(p))

    if sys.platform == "win32":
        local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        prog_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        prog_files_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        candidates = [
            local_app / "Programs" / "signal-desktop" / "Signal.exe",
            local_app / "Programs" / "Signal" / "Signal.exe",
            prog_files / "Signal" / "Signal.exe",
            prog_files_x86 / "Signal" / "Signal.exe",
        ]
        for cand in candidates:
            if cand.is_file():
                return ([str(cand), "--start-in-tray"], str(cand))
        which_exe = shutil.which("Signal.exe") or shutil.which("signal-desktop")
        if which_exe:
            return ([which_exe, "--start-in-tray"], which_exe)
        return (None, None)

    if sys.platform == "darwin":
        for cand in (
            Path("/Applications/Signal.app"),
            Path.home() / "Applications" / "Signal.app",
        ):
            if cand.exists():
                return (["open", "-g", "-a", str(cand)], str(cand))
        if shutil.which("open") and shutil.which("mdfind"):
            try:
                res = subprocess.run(
                    ["mdfind", "kMDItemCFBundleIdentifier == 'org.whispersystems.signal-desktop'"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                first = (res.stdout or "").strip().splitlines()[0] if res.stdout.strip() else ""
                if first and Path(first).exists():
                    return (["open", "-g", "-a", first], first)
            except Exception:
                pass
        return (None, None)

    # Linux
    for name in ("signal-desktop", "signal-desktop-beta"):
        found = shutil.which(name)
        if found:
            return ([found, "--start-in-tray"], found)
    for cand in (
        Path("/usr/bin/signal-desktop"),
        Path("/opt/Signal/signal-desktop"),
        Path("/snap/bin/signal-desktop"),
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return ([str(cand), "--start-in-tray"], str(cand))
    if shutil.which("flatpak"):
        for app_id in ("org.signal.Signal", "org.whispersystems.Signal"):
            try:
                res = subprocess.run(
                    ["flatpak", "info", app_id],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if res.returncode == 0:
                    return (["flatpak", "run", app_id, "--start-in-tray"], f"flatpak:{app_id}")
            except Exception:
                pass
    return (None, None)


def _launch_detached(cmd: list[str]) -> int | None:
    """Spawn Signal Desktop cleanly detached from the caller's process/console."""
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        kwargs["creationflags"] = detached | new_group
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kwargs)
    return getattr(proc, "pid", None)


def _snapshot_db_mtimes(signal_dir: Path | None) -> tuple[float, int]:
    """Return `(max_mtime_ns, total_bytes)` across `db.sqlite` and `db.sqlite-wal`."""
    if signal_dir is None:
        return (0.0, 0)
    db_file = signal_dir / "sql" / "db.sqlite"
    wal_file = signal_dir / "sql" / "db.sqlite-wal"
    max_mtime = 0.0
    total_size = 0
    for f in (db_file, wal_file):
        try:
            st = f.stat()
            max_mtime = max(max_mtime, float(st.st_mtime_ns))
            total_size += int(st.st_size)
        except OSError:
            pass
    return (max_mtime, total_size)


def ensure_signal_desktop_running(
    signal_dir: Path | None = None,
    *,
    sync_wait_seconds: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Detect if Signal Desktop is stopped and auto-start it detached in tray, waiting briefly for WAL sync."""
    global _LAST_LAUNCH_ATTEMPT_MONO

    if not force and _auto_start_disabled_by_env():
        running, pids = is_signal_desktop_running()
        return {
            "status": "auto_start_disabled",
            "running": running,
            "started": False,
            "pids": pids,
        }

    running, pids = is_signal_desktop_running()
    if running:
        return {
            "status": "already_running",
            "running": True,
            "started": False,
            "pids": pids,
        }

    with _LAUNCH_LOCK:
        # Re-check inside lock in case another thread just launched it
        running, pids = is_signal_desktop_running()
        if running:
            return {
                "status": "already_running",
                "running": True,
                "started": False,
                "pids": pids,
            }

        now_mono = time.monotonic()
        if not force and _LAST_LAUNCH_ATTEMPT_MONO > 0 and (now_mono - _LAST_LAUNCH_ATTEMPT_MONO) < _LAUNCH_COOLDOWN_SECONDS:
            return {
                "status": "launch_cooldown",
                "running": False,
                "started": False,
                "pids": [],
            }

        cmd_prefix, display_bin = find_signal_desktop_binary()
        if not cmd_prefix:
            return {
                "status": "not_installed",
                "running": False,
                "started": False,
                "pids": [],
                "error": (
                    "Signal Desktop executable not found. Install Signal Desktop, set SIGNAL_DESKTOP_BIN, "
                    "or use signal-cli receive (`receive_signal_cli_messages` / `sync_signal_account`)."
                ),
            }

        cmd = list(cmd_prefix)
        target_dir = Path(signal_dir) if signal_dir else default_signal_desktop_dir()
        try:
            is_custom_dir = target_dir.resolve() != default_signal_desktop_dir().resolve()
        except OSError:
            is_custom_dir = str(target_dir) != str(default_signal_desktop_dir())
        if is_custom_dir:
            if sys.platform == "darwin" and cmd[0] == "open":
                cmd.extend(["--args", f"--user-data-dir={target_dir}"])
            else:
                cmd.append(f"--user-data-dir={target_dir}")

        pre_mtime, pre_size = _snapshot_db_mtimes(target_dir)
        _LAST_LAUNCH_ATTEMPT_MONO = now_mono
        try:
            pid = _launch_detached(cmd)
        except Exception as exc:
            return {
                "status": "launch_failed",
                "running": False,
                "started": False,
                "binary": display_bin,
                "error": str(exc),
            }

    wait_budget = _default_sync_wait() if sync_wait_seconds is None else max(0.0, float(sync_wait_seconds))
    t0 = time.monotonic()
    deadline = t0 + wait_budget
    wal_synced = False
    pids_after: list[int] = []
    proc_seen = False

    while time.monotonic() < deadline:
        proc_seen, pids_after = is_signal_desktop_running()
        cur_mtime, cur_size = _snapshot_db_mtimes(target_dir)
        if cur_mtime > pre_mtime or cur_size != pre_size:
            wal_synced = True
            if proc_seen:
                # Brief settle so Signal Desktop finishes flushing the first sync batch
                time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
                break
        time.sleep(0.25)

    if not proc_seen:
        proc_seen, pids_after = is_signal_desktop_running()

    return {
        "status": "started" if proc_seen else "launch_initiated",
        "running": proc_seen,
        "started": True,
        "pid": pid,
        "pids": pids_after,
        "binary": display_bin,
        "walSynced": wal_synced,
        "waitedSeconds": round(time.monotonic() - t0, 2),
    }


def reset_launch_cooldown_for_tests() -> None:
    """Reset module cooldown state (test helper)."""
    global _LAST_LAUNCH_ATTEMPT_MONO
    _LAST_LAUNCH_ATTEMPT_MONO = 0.0
