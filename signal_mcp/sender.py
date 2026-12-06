"""Signal sending and linked-device management powered by signal-cli.

Auto-detects either:
1. Custom SIGNAL_CLI_BIN environment variable
2. Native Windows signal-cli on PATH
3. WSL2 Ubuntu native GraalVM binary (~/.local/bin/signal-cli)
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

import qrcode

from .accounts import SignalAccountStore
from .desktop_db import SignalDesktopDB

_DEFAULT_QR_PATH = Path(tempfile.gettempdir()) / "signal_desktop_mcp" / "signal_link_qr.png"


def _win_to_wsl_path(win_path: str | Path) -> str:
    p = Path(win_path).resolve()
    s = str(p)
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", s)
    if m:
        drive = m.group(1).lower()
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{drive}/{rest}"
    return s.replace("\\", "/")


class _LinkSession:
    def __init__(self, proc: subprocess.Popen[str], uri: str, qr_path: str, device_name: str):
        self.proc = proc
        self.uri = uri
        self.qr_path = qr_path
        self.device_name = device_name
        self.started_at = time.time()
        self.finished = False
        self.return_code: int | None = None
        self.stdout_tail: list[str] = []
        self.stderr_tail: list[str] = []
        self._thread = threading.Thread(target=self._wait, daemon=True)
        self._thread.start()

    def _wait(self) -> None:
        try:
            out, err = self.proc.communicate(timeout=180)
            if out:
                self.stdout_tail.extend(out.splitlines()[-20:])
            if err:
                self.stderr_tail.extend(err.splitlines()[-20:])
            self.return_code = self.proc.returncode
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.return_code = -1
            self.stderr_tail.append("Linking timed out after 180 seconds")
        finally:
            self.finished = True


class SignalSender:
    """Wrapper around signal-cli for linking, syncing, and sending messages."""

    def __init__(
        self,
        desktop_db: SignalDesktopDB | None = None,
        account_store: SignalAccountStore | None = None,
    ):
        self.desktop_db = desktop_db or SignalDesktopDB()
        self.policy = self.desktop_db.policy
        self.account_store = account_store or SignalAccountStore()
        self.wsl_distro = os.environ.get("SIGNAL_CLI_WSL_DISTRO", "Ubuntu")
        self._active_link: _LinkSession | None = None

    def _db_for_account(self, account: str | None = None) -> SignalDesktopDB:
        """Return the SignalDesktopDB matching `account`'s profile dir if configured, else default desktop_db."""
        try:
            prof = self.account_store.get_account(account)
        except Exception:
            prof = None
        if prof is not None and prof.signal_desktop_dir:
            custom_dir = Path(prof.signal_desktop_dir).expanduser()
            if custom_dir != self.desktop_db.signal_dir:
                return SignalDesktopDB(signal_dir=custom_dir, policy=self.policy)
        return self.desktop_db

    def _detect_backend(self) -> tuple[str, list[str]]:
        """Return (backend_kind, base_argv)."""
        env_bin = os.environ.get("SIGNAL_CLI_BIN")
        if env_bin:
            return ("custom", [env_bin])

        native = shutil.which("signal-cli") or shutil.which("signal-cli.bat")
        if native:
            return ("native", [native])

        # Common user-local install locations on macOS / Linux
        for candidate in (
            Path.home() / ".local" / "bin" / "signal-cli",
            Path("/opt/homebrew/bin/signal-cli"),
            Path("/usr/local/bin/signal-cli"),
        ):
            if candidate.exists() and os.access(candidate, os.X_OK):
                return ("native", [str(candidate)])

        wsl = shutil.which("wsl") if sys.platform == "win32" else None
        if wsl:
            check = subprocess.run(
                [wsl, "-d", self.wsl_distro, "--", "bash", "-lc", "test -x ~/.local/bin/signal-cli && echo ~/.local/bin/signal-cli"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            bin_path = check.stdout.strip()
            if check.returncode == 0 and bin_path:
                return ("wsl", [wsl, "-d", self.wsl_distro, "--", bin_path])

        raise FileNotFoundError(
            "signal-cli not found. Install signal-cli on PATH (e.g. `brew install signal-cli` on macOS), "
            "set SIGNAL_CLI_BIN, or on Windows run setup.ps1 to install the native binary in WSL2 Ubuntu."
        )

    def _run(self, args: list[str], timeout: int = 60) -> subprocess.CompletedProcess[str]:
        _, base = self._detect_backend()
        return subprocess.run(
            base + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    def get_status(self) -> dict[str, Any]:
        """Return backend availability, version, linked accounts, and active link session status."""
        try:
            kind, base = self._detect_backend()
        except FileNotFoundError as exc:
            return {
                "installed": False,
                "readyToSend": False,
                "error": str(exc),
            }

        ver_res = self._run(["--version"], timeout=15)
        version = (ver_res.stdout or ver_res.stderr).strip()

        accounts = self.list_accounts()
        registry = self.account_store.list_accounts(discovered_cli_accounts=accounts)
        account_error = None
        try:
            default_account = self.account_store.resolve_phone(None, discovered_cli_accounts=accounts)
        except (LookupError, ValueError) as exc:
            account_error = str(exc)
            default_account = accounts[0] if accounts else None

        link_info = None
        if self._active_link is not None:
            link_info = {
                "deviceName": self._active_link.device_name,
                "qrPath": self._active_link.qr_path,
                "finished": self._active_link.finished,
                "returnCode": self._active_link.return_code,
                "elapsedSec": round(time.time() - self._active_link.started_at, 1),
                "stderrTail": self._active_link.stderr_tail[-5:],
            }

        status: dict[str, Any] = {
            "installed": True,
            "backend": kind,
            "command": " ".join(base),
            "version": version,
            "linkedAccounts": accounts,
            "defaultAccount": default_account,
            "defaultProfile": registry.get("default_account"),
            "registeredAccounts": registry.get("accounts", []),
            "readyToSend": bool(default_account),
            "activeLinkSession": link_info,
        }
        if account_error:
            status["accountSelectionWarning"] = account_error
        return status

    def list_accounts(self) -> list[str]:
        """List phone numbers currently registered/linked in signal-cli."""
        res = self._run(["-o", "json", "listAccounts"], timeout=20)
        if res.returncode != 0:
            return []
        out = res.stdout.strip()
        if not out:
            return []
        try:
            parsed = json.loads(out)
            if isinstance(parsed, list):
                accounts = []
                for item in parsed:
                    if isinstance(item, dict) and item.get("number"):
                        accounts.append(str(item["number"]))
                    elif isinstance(item, str):
                        accounts.append(item)
                return accounts
        except json.JSONDecodeError:
            pass
        # Fallback plain-text parsing
        nums = re.findall(r"\+\d{7,15}", out)
        return list(dict.fromkeys(nums))

    def start_linking(
        self,
        device_name: str = "Roshi-Signal-MCP",
        qr_output_path: str | Path | None = None,
        open_browser: bool = False,
    ) -> dict[str, Any]:
        """Start `signal-cli link` in the background and save a scannable QR code PNG + HTML page."""
        if self._active_link is not None and not self._active_link.finished:
            try:
                self._active_link.proc.terminate()
            except Exception:
                pass

        _, base = self._detect_backend()
        proc = subprocess.Popen(
            base + ["link", "-n", device_name],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        # Read the link URI from stdout (first line starting with sgnl:// or tsdevice:)
        uri = ""
        deadline = time.time() + 25
        while time.time() < deadline:
            assert proc.stdout is not None
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    err = proc.stderr.read() if proc.stderr else ""
                    raise RuntimeError(f"signal-cli link exited early ({proc.returncode}): {err.strip()}")
                time.sleep(0.1)
                continue
            stripped = line.strip()
            if stripped.startswith(("sgnl://", "tsdevice:")):
                uri = stripped
                break

        if not uri:
            proc.kill()
            raise TimeoutError("Timed out waiting for signal-cli to emit a linking URI")

        qr_dest = Path(qr_output_path) if qr_output_path else _DEFAULT_QR_PATH
        qr_dest.parent.mkdir(parents=True, exist_ok=True)
        img = qrcode.make(uri)
        img.save(str(qr_dest))

        # Also generate a self-contained HTML page so it opens cleanly in any browser
        html_dest = qr_dest.with_suffix(".html")
        b64 = base64.b64encode(qr_dest.read_bytes()).decode("ascii")
        html_dest.write_text(
            f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Link Signal Device — {device_name}</title></head>
<body style="background:#111;color:#fff;font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;margin:0;gap:16px;">
  <h2 style="margin:0;">Scan with Signal on your phone</h2>
  <p style="margin:0;color:#bbb;">Signal &rarr; Settings &rarr; Linked Devices &rarr; Link New Device</p>
  <div style="background:#fff;padding:24px;border-radius:16px;">
    <img src="data:image/png;base64,{b64}" alt="Signal QR" style="display:block;width:360px;height:360px;image-rendering:pixelated;">
  </div>
</body>
</html>
""",
            encoding="utf-8",
        )
        if open_browser:
            webbrowser.open(html_dest.as_uri())

        self._active_link = _LinkSession(proc, uri, str(qr_dest), device_name)
        return {
            "status": "awaiting_scan",
            "deviceName": device_name,
            "linkUri": uri,
            "qrImagePath": str(qr_dest),
            "qrHtmlPath": str(html_dest),
            "instructions": (
                "Open Signal on your phone -> Settings -> Linked Devices -> Link New Device, "
                f"and scan the QR code at {html_dest} (or {qr_dest}). The linking process will wait up to 3 minutes."
            ),
        }

    def start_link_device(
        self,
        device_name: str = "Roshi-Signal-MCP",
        qr_output_path: str | Path | None = None,
        open_browser: bool = False,
    ) -> dict[str, Any]:
        """Alias for `start_linking` that starts `signal-cli link` and generates a scannable QR PNG."""
        return self.start_linking(
            device_name=device_name,
            qr_output_path=qr_output_path,
            open_browser=open_browser,
        )

    def _require_account(self, account: str | None = None) -> str:
        resolved = self.account_store.resolve_phone(account, discovered_cli_accounts=None)
        if resolved:
            return resolved
        accounts = self.list_accounts()
        resolved = self.account_store.resolve_phone(account, discovered_cli_accounts=accounts)
        if resolved:
            return resolved
        raise RuntimeError(
            "No Signal account is linked to signal-cli yet. "
            "Call link_signal_device first and scan the QR code from Signal on your phone."
        )

    def sync_account(self, account: str | None = None, receive_timeout: int = 3) -> dict[str, Any]:
        """Request contact/group sync from primary device and receive pending messages."""
        acct = self._require_account(account)
        sync_res = self._run(["-a", acct, "sendSyncRequest"], timeout=30)
        recv_res = self._run(["-o", "json", "-a", acct, "receive", "-t", str(receive_timeout)], timeout=receive_timeout + 30)
        groups = self.list_groups(acct)
        return {
            "account": acct,
            "syncRequestOk": sync_res.returncode == 0,
            "syncStderr": sync_res.stderr.strip() or None,
            "receiveOk": recv_res.returncode == 0,
            "groupCount": len(groups),
            "groups": groups[:50],
        }

    def list_groups(self, account: str | None = None) -> list[dict[str, Any]]:
        """List groups known to signal-cli."""
        acct = self._require_account(account)
        res = self._run(["-o", "json", "-a", acct, "listGroups"], timeout=30)
        if res.returncode != 0:
            raise RuntimeError(f"signal-cli listGroups failed: {res.stderr.strip()}")
        try:
            data = json.loads(res.stdout)
            if isinstance(data, list):
                return [
                    {
                        "id": g.get("id"),
                        "name": g.get("name"),
                        "isMember": g.get("isMember"),
                        "isBlocked": g.get("isBlocked"),
                    }
                    for g in data
                ]
        except json.JSONDecodeError:
            pass
        return []

    def _resolve_target(
        self,
        recipient: str,
        account: str,
        desktop_db: SignalDesktopDB | None = None,
    ) -> tuple[str, str, str]:
        """Resolve recipient string to (kind='group'|'direct', target_id, display_label)."""
        r = recipient.strip()
        # Explicit phone number
        if re.fullmatch(r"\+\d{7,15}", r):
            return ("direct", r, r)
        # Explicit UUID / ACI
        if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", r):
            return ("direct", r, r)
        # Explicit base64 Signal group ID (44 chars ending with =)
        if re.fullmatch(r"[A-Za-z0-9+/]{43}=", r):
            return ("group", r, r)

        # Try resolving via Signal Desktop DB first (rich conversation names)
        active_db = desktop_db or self.desktop_db
        try:
            conv = active_db.resolve_conversation(r)
            if conv.get("type") == "group" and conv.get("groupId"):
                return ("group", conv["groupId"], conv["displayName"])
            if conv.get("e164"):
                return ("direct", conv["e164"], conv["displayName"])
            if conv.get("serviceId"):
                return ("direct", conv["serviceId"], conv["displayName"])
        except (FileNotFoundError, LookupError):
            pass

        # Fallback: match against signal-cli's own group list
        groups = self.list_groups(account)
        matches = [g for g in groups if g.get("name") and r.lower() in g["name"].lower()]
        if len(matches) == 1 and matches[0].get("id"):
            return ("group", str(matches[0]["id"]), str(matches[0]["name"]))
        if len(matches) > 1:
            raise ValueError(
                f"Multiple groups match '{recipient}': " + ", ".join(str(g["name"]) for g in matches)
            )

        raise LookupError(
            f"Could not resolve recipient '{recipient}'. Provide an E.164 phone number (+1...), "
            "a base64 Signal group ID, or an unambiguous Signal Desktop conversation name."
        )

    def send_message(
        self,
        recipient: str,
        message: str = "",
        attachments: list[str] | None = None,
        account: str | None = None,
        quote_timestamp: int | None = None,
        quote_author: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Send a Signal message (and optional attachments) to a person or group."""
        if not message and not attachments:
            raise ValueError("Provide at least a message body or one attachment file.")

        acct = self._require_account(account)
        if self.policy.block_send_to_ignored:
            if self.policy.is_conversation_ignored(
                {"id": recipient, "displayName": recipient, "name": recipient, "e164": recipient, "groupId": recipient}
            ) or self.policy.is_sender_ignored([recipient]):
                raise PermissionError(
                    f"Sending to '{recipient}' is blocked by the privacy ignore list."
                )

        target_db = self._db_for_account(account)
        kind, target_id, label = self._resolve_target(recipient, acct, desktop_db=target_db)
        if self.policy.block_send_to_ignored:
            if self.policy.is_conversation_ignored(
                {
                    "id": target_id,
                    "displayName": label,
                    "name": label,
                    "e164": target_id if kind == "direct" else None,
                    "groupId": target_id if kind == "group" else None,
                    "type": "group" if kind == "group" else "private",
                }
            ):
                raise PermissionError(
                    f"Sending to '{label}' is blocked by the privacy ignore list."
                )
        backend_kind, _ = self._detect_backend()

        resolved_attachments: list[str] = []
        for att_path in attachments or []:
            p = Path(att_path)
            if not p.exists():
                raise FileNotFoundError(f"Attachment file not found: {att_path}")
            resolved_attachments.append(_win_to_wsl_path(p) if backend_kind == "wsl" else str(p.resolve()))

        if dry_run:
            return {
                "dryRun": True,
                "account": acct,
                "targetKind": kind,
                "targetId": target_id,
                "targetLabel": label,
                "message": message,
                "attachments": resolved_attachments,
            }

        args = ["-o", "json", "-a", acct, "send"]
        if message:
            args.extend(["-m", message])
        for a in resolved_attachments:
            args.extend(["-a", a])
        if quote_timestamp is not None:
            args.extend(["--quote-timestamp", str(quote_timestamp)])
            if quote_author:
                args.extend(["--quote-author", quote_author])

        if kind == "group":
            args.extend(["-g", target_id])
        else:
            args.append(target_id)

        res = self._run(args, timeout=60)
        if res.returncode != 0:
            raise RuntimeError(
                f"signal-cli send failed (exit {res.returncode}): {(res.stderr or res.stdout).strip()}"
            )

        parsed: Any = None
        if res.stdout.strip():
            try:
                parsed = json.loads(res.stdout.strip().splitlines()[-1])
            except json.JSONDecodeError:
                parsed = res.stdout.strip()

        return {
            "sent": True,
            "account": acct,
            "targetKind": kind,
            "targetId": target_id,
            "targetLabel": label,
            "message": message,
            "attachmentCount": len(resolved_attachments),
            "result": parsed,
        }
