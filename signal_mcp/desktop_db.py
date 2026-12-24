"""Read-only Signal Desktop database and encrypted attachment reader.

Cross-platform support for Signal Desktop 7.x / 8.x:
- Windows: Electron safeStorage via Windows DPAPI + Local State AES-256-GCM
- macOS: Electron safeStorage via macOS Keychain ("Signal Safe Storage") + PBKDF2/AES-128-CBC
- Linux: Electron safeStorage via secret-tool (v11) or default key (v10) + PBKDF2/AES-128-CBC
- Live read-only SQLCipher 4 database access (WAL-safe, works while Signal Desktop is open)
- Version-2 attachment decryption (AES-256-CBC + HMAC-SHA256 + PKCS#7 unpadding + zero-padding trim)
- Strict PrivacyPolicy enforcement (ignore list + text/metadata redaction) at the core read layer
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

import sqlcipher3
from cryptography.hazmat.primitives import padding as sym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .companion import default_signal_desktop_dir, ensure_signal_desktop_running
from .policy import PrivacyPolicy
from .watch_delta import compute_delta_hash


def _dpapi_unprotect(data: bytes) -> bytes:
    """Decrypt a Windows DPAPI blob for the current logged-in user."""
    import ctypes.wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), buf)
    blob_out = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _default_signal_dir() -> Path:
    return default_signal_desktop_dir()


def _decrypt_electron_cbc(enc_key: bytes, password: bytes, iterations: int) -> str:
    """Decrypt Electron safeStorage v10/v11 AES-128-CBC blob (macOS / Linux)."""
    aes_key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", iterations, dklen=16)
    iv = b" " * 16
    decryptor = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()
    padded = decryptor.update(enc_key[3:]) + decryptor.finalize()
    unpadder = sym_padding.PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode("ascii")


def parse_timestamp_filter(
    value: str | int | float | None,
    *,
    end_of_day: bool = False,
) -> int | None:
    """Parse an ISO date/datetime, relative duration ('7d', '24h'), or epoch ms/s into epoch ms.

    When `end_of_day=True` and `value` is a date-only string ('YYYY-MM-DD'), resolves to
    23:59:59.999 local time so `until='YYYY-MM-DD'` is inclusive of the entire day.
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        v = int(value)
        return v * 1000 if v < 10_000_000_000 else v
    s = str(value).strip()
    if s.isdigit():
        v = int(s)
        return v * 1000 if v < 10_000_000_000 else v
    m = re.fullmatch(r"(\d+)\s*([dhwm])", s.lower())
    if m:
        amount = int(m.group(1))
        unit = m.group(2)
        delta_map = {
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
            "w": timedelta(weeks=amount),
        }
        dt = datetime.now(timezone.utc) - delta_map[unit]
        return int(dt.timestamp() * 1000)
    date_only = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s))
    iso = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(iso)
    if date_only and end_of_day:
        dt = dt.replace(hour=23, minute=59, second=59, microsecond=999000)
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return int(dt.timestamp() * 1000)


def format_timestamp(ms: int | None) -> str | None:
    """Format epoch milliseconds in local timezone ISO-8601."""
    if ms is None:
        return None
    try:
        dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).astimezone()
        return dt.isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return str(ms)


_EXT_OVERRIDES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "application/pdf": ".pdf",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "audio/aac": ".aac",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "text/plain": ".txt",
    "text/x-signal-plain": ".txt",
}


def guess_extension(content_type: str | None, file_name: str | None = None) -> str:
    """Return a file extension (with leading dot) from filename or MIME type."""
    if file_name:
        ext = Path(file_name).suffix.lower()
        if ext and len(ext) <= 10:
            return ext
    if content_type:
        ct = content_type.split(";")[0].strip().lower()
        if ct in _EXT_OVERRIDES:
            return _EXT_OVERRIDES[ct]
        guessed = mimetypes.guess_extension(ct)
        if guessed:
            return guessed
    return ".bin"


class SignalDesktopDB:
    """Read-only interface to a local Signal Desktop profile directory with PrivacyPolicy enforcement."""

    def __init__(
        self,
        signal_dir: str | Path | None = None,
        policy: PrivacyPolicy | None = None,
        auto_start_desktop: bool | None = None,
    ):
        self.signal_dir = Path(signal_dir) if signal_dir else _default_signal_dir()
        self.db_path = self.signal_dir / "sql" / "db.sqlite"
        self.attachments_dir = self.signal_dir / "attachments.noindex"
        self.policy = policy or PrivacyPolicy()
        if auto_start_desktop is None:
            self.auto_start_desktop = "PYTEST_CURRENT_TEST" not in os.environ
        else:
            self.auto_start_desktop = bool(auto_start_desktop)
        self.last_companion_status: dict[str, Any] | None = None
        self._db_key: str | None = None

    def get_db_key(self) -> str:
        """Unwrap and cache the 64-char hex SQLCipher key from Signal Desktop config."""
        if self._db_key is not None:
            return self._db_key

        config_path = self.signal_dir / "config.json"
        if not config_path.exists():
            raise FileNotFoundError(f"Signal Desktop config.json not found at {config_path}")

        cfg = json.loads(config_path.read_text(encoding="utf-8"))

        if "key" in cfg and isinstance(cfg["key"], str) and cfg["key"]:
            self._db_key = cfg["key"]
            return self._db_key

        enc_hex = cfg.get("encryptedKey")
        if not enc_hex:
            raise RuntimeError("Neither 'key' nor 'encryptedKey' found in Signal config.json")
        enc_key = bytes.fromhex(enc_hex)

        if sys.platform == "win32":
            local_state_path = self.signal_dir / "Local State"
            if not local_state_path.exists():
                raise FileNotFoundError(f"Signal Desktop Local State not found at {local_state_path}")
            local_state = json.loads(local_state_path.read_text(encoding="utf-8"))
            enc_master_b64 = local_state.get("os_crypt", {}).get("encrypted_key")
            if not enc_master_b64:
                raise RuntimeError("os_crypt.encrypted_key not found in Local State")
            enc_master = base64.b64decode(enc_master_b64)
            if not enc_master.startswith(b"DPAPI"):
                raise RuntimeError(f"Unsupported Local State key prefix: {enc_master[:5]!r}")
            master_key = _dpapi_unprotect(enc_master[5:])
            if not enc_key.startswith((b"v10", b"v11")):
                raise RuntimeError(f"Unsupported safeStorage prefix: {enc_key[:3]!r}")
            self._db_key = AESGCM(master_key).decrypt(enc_key[3:15], enc_key[15:], None).decode("ascii")
            return self._db_key

        if sys.platform == "darwin":
            if not enc_key.startswith(b"v10"):
                raise RuntimeError(f"Unsupported macOS safeStorage prefix: {enc_key[:3]!r}")
            res = subprocess.run(
                ["security", "find-generic-password", "-ws", "Signal Safe Storage"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode != 0 or not res.stdout.strip():
                raise RuntimeError(f"Failed to read 'Signal Safe Storage' from macOS Keychain: {res.stderr.strip()}")
            self._db_key = _decrypt_electron_cbc(enc_key, res.stdout.strip().encode("utf-8"), iterations=1003)
            return self._db_key

        if enc_key.startswith(b"v10"):
            self._db_key = _decrypt_electron_cbc(enc_key, b"peanuts", iterations=1)
            return self._db_key
        if enc_key.startswith(b"v11"):
            pw: bytes | None = None
            for args in (
                ["secret-tool", "lookup", "application", "Signal"],
                ["secret-tool", "lookup", "xdg:schema", "chrome_libsecret_os_crypt_password_v2", "application", "Signal"],
            ):
                if shutil.which("secret-tool"):
                    r = subprocess.run(args, capture_output=True, text=True, timeout=10)
                    if r.returncode == 0 and r.stdout.strip():
                        pw = r.stdout.strip().encode("utf-8")
                        break
            if pw is None:
                raise RuntimeError(
                    "Could not retrieve Signal Safe Storage password from Linux keyring via secret-tool. "
                    "Ensure libsecret-tools is installed and your desktop keyring is unlocked."
                )
            self._db_key = _decrypt_electron_cbc(enc_key, pw, iterations=1)
            return self._db_key

        raise RuntimeError(f"Unsupported encryptedKey format on {sys.platform}: {enc_key[:3]!r}")

    @contextmanager
    def connect(self) -> Iterator[sqlcipher3.Connection]:
        """Open a live read-only SQLCipher connection (auto-starting Signal Desktop if stopped)."""
        if self.auto_start_desktop:
            self.last_companion_status = ensure_signal_desktop_running(signal_dir=self.signal_dir)
        if not self.db_path.exists():
            extra = ""
            if self.last_companion_status and self.last_companion_status.get("status") == "not_installed":
                extra = " (Signal Desktop is not installed; use receive_signal_cli_messages / sync_signal_account for headless signal-cli)"
            raise FileNotFoundError(f"Signal Desktop database not found at {self.db_path}{extra}")

        key = self.get_db_key()
        temp_dir: str | None = None
        conn: sqlcipher3.Connection | None = None
        try:
            uri = f"file:{self.db_path.as_posix()}?mode=ro"
            try:
                conn = sqlcipher3.connect(uri, uri=True, timeout=10.0)
                self._configure_conn(conn, key)
                conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            except Exception:
                if conn is not None:
                    conn.close()
                    conn = None
                temp_dir = tempfile.mkdtemp(prefix="signal_db_snap_")
                snap_db = Path(temp_dir) / "db.sqlite"
                shutil.copy2(self.db_path, snap_db)
                for suffix in ("-wal", "-shm"):
                    src = Path(str(self.db_path) + suffix)
                    if src.exists():
                        shutil.copy2(src, Path(str(snap_db) + suffix))
                conn = sqlcipher3.connect(f"file:{snap_db.as_posix()}?mode=ro", uri=True, timeout=10.0)
                self._configure_conn(conn, key)
            yield conn
        finally:
            if conn is not None:
                conn.close()
            if temp_dir is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)

    @staticmethod
    def _configure_conn(conn: sqlcipher3.Connection, hex_key: str) -> None:
        conn.row_factory = sqlcipher3.Row
        cur = conn.cursor()
        cur.execute(f"PRAGMA key = \"x'{hex_key}'\"")
        cur.execute("PRAGMA cipher_compatibility = 4")
        cur.execute("PRAGMA query_only = ON")

    @staticmethod
    def _display_name(row: dict[str, Any]) -> str:
        for field in ("name", "profileFullName", "profileName"):
            val = row.get(field)
            if val and str(val).strip():
                if field == "profileName" and row.get("profileFamilyName"):
                    return f"{val} {row['profileFamilyName']}".strip()
                return str(val).strip()
        for field in ("e164", "serviceId", "id"):
            val = row.get(field)
            if val:
                return str(val)
        return "Unknown"

    def _load_contact_maps(
        self, conn: sqlcipher3.Connection
    ) -> tuple[dict[str, str], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """Return (id_to_display_name, conv_id_to_row, any_key_to_row)."""
        rows = conn.execute(
            """
            SELECT id, type, name, profileName, profileFamilyName, profileFullName,
                   e164, serviceId, groupId, active_at
            FROM conversations
            """
        ).fetchall()
        by_id: dict[str, dict[str, Any]] = {}
        by_any: dict[str, dict[str, Any]] = {}
        name_lookup: dict[str, str] = {}
        for r in rows:
            d = dict(r)
            d["displayName"] = self._display_name(d)
            by_id[d["id"]] = d
            for k in (d["id"], d.get("serviceId"), d.get("e164"), d.get("groupId")):
                if k:
                    sk = str(k)
                    name_lookup[sk] = d["displayName"]
                    by_any[sk] = d
        return name_lookup, by_id, by_any

    def _sender_info(
        self,
        mtype: str,
        source_service_id: str | None,
        source: str | None,
        name_lookup: dict[str, str],
        by_any: dict[str, dict[str, Any]],
    ) -> tuple[str, str, str | None, list[str | None]]:
        """Return (display_name, sender_id, sender_e164, all_match_candidates)."""
        if mtype == "outgoing":
            return ("Me", "me", None, ["Me", "me"])
        sid = str(source_service_id or source or "")
        contact = by_any.get(sid) or (by_any.get(str(source)) if source else None) or {}
        display = contact.get("displayName") or name_lookup.get(sid, sid or "Unknown")
        e164 = contact.get("e164")
        candidates: list[str | None] = [
            display,
            sid,
            source,
            e164,
            contact.get("name"),
            contact.get("profileFullName"),
            contact.get("profileName"),
            contact.get("serviceId"),
            contact.get("id"),
        ]
        return (display, sid, e164, candidates)

    def list_conversations(
        self,
        search: str | None = None,
        conv_type: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List non-ignored conversations ordered by most recently active."""
        with self.connect() as conn:
            msg_stats = {
                r["conversationId"]: (r["msg_count"], r["last_sent"])
                for r in conn.execute(
                    "SELECT conversationId, COUNT(*) AS msg_count, MAX(sent_at) AS last_sent "
                    "FROM messages GROUP BY conversationId"
                ).fetchall()
            }
            att_stats = {
                r["conversationId"]: (r["att_total"], r["att_local"])
                for r in conn.execute(
                    "SELECT conversationId, COUNT(*) AS att_total, "
                    "SUM(CASE WHEN path IS NOT NULL THEN 1 ELSE 0 END) AS att_local "
                    "FROM message_attachments "
                    "WHERE editHistoryIndex = -1 AND attachmentType = 'attachment' "
                    "GROUP BY conversationId"
                ).fetchall()
            }
            rows = conn.execute(
                """
                SELECT id, type, name, profileName, profileFamilyName, profileFullName,
                       e164, serviceId, groupId, active_at
                FROM conversations
                ORDER BY COALESCE(active_at, 0) DESC
                """
            ).fetchall()

        results: list[dict[str, Any]] = []
        q = search.lower().strip() if search else None
        for r in rows:
            d = dict(r)
            display = self._display_name(d)
            d["displayName"] = display

            # Strict ignore-list enforcement
            if self.policy.is_conversation_ignored(d):
                continue

            if conv_type and d.get("type") != conv_type:
                continue

            redacted_name, _ = self.policy.redact_text(display)
            redacted_e164, _ = self.policy.redact_text(d.get("e164"))

            if q:
                haystack = " ".join(
                    str(x)
                    for x in (
                        redacted_name,
                        redacted_e164,
                        d.get("serviceId"),
                        d.get("groupId"),
                        d.get("id"),
                    )
                    if x
                ).lower()
                if q not in haystack:
                    continue

            msg_count, last_sent = msg_stats.get(d["id"], (0, None))
            att_total, att_local = att_stats.get(d["id"], (0, 0))
            results.append(
                {
                    "id": d["id"],
                    "name": redacted_name,
                    "type": d.get("type"),
                    "e164": redacted_e164,
                    "serviceId": d.get("serviceId"),
                    "groupId": d.get("groupId"),
                    "messageCount": msg_count,
                    "attachmentCount": att_total,
                    "localAttachmentCount": att_local,
                    "lastActivity": format_timestamp(last_sent or d.get("active_at")),
                    "lastActivityMs": last_sent or d.get("active_at"),
                }
            )
            if len(results) >= limit:
                break
        return results

    def get_conversation_watermarks(self, *, limit: int = 200) -> list[dict[str, Any]]:
        """Return lightweight non-ignored per-conversation watermarks for cheap delta probing.

        Strictly enforces PrivacyPolicy: ignored conversations are omitted before returning
        or hashing, and displayed names are redacted.
        """
        with self.connect() as conn:
            msg_stats = {
                r["conversationId"]: (int(r["msg_count"] or 0), int(r["max_sent_ts"] or 0))
                for r in conn.execute(
                    "SELECT conversationId, COUNT(*) AS msg_count, "
                    "MAX(COALESCE(sent_at, timestamp, received_at)) AS max_sent_ts "
                    "FROM messages GROUP BY conversationId"
                ).fetchall()
            }
            rows = conn.execute(
                """
                SELECT id, type, name, profileName, profileFamilyName, profileFullName,
                       e164, serviceId, groupId, active_at
                FROM conversations
                ORDER BY COALESCE(active_at, 0) DESC
                """
            ).fetchall()

        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            display = self._display_name(d)
            d["displayName"] = display
            if self.policy.is_conversation_ignored(d):
                continue
            msg_count, max_sent_ts = msg_stats.get(d["id"], (0, 0))
            active_at = int(d.get("active_at") or 0)
            red_name, _ = self.policy.redact_text(display)
            fp = compute_delta_hash(
                {
                    "msg_count": msg_count,
                    "max_sent_ts": max_sent_ts,
                    "active_at": active_at,
                }
            )
            out.append(
                {
                    "conversation_id": str(d["id"]),
                    "name": red_name,
                    "type": d.get("type"),
                    "msg_count": msg_count,
                    "max_sent_ts": max_sent_ts,
                    "active_at": active_at,
                    "unread_count": 0,
                    "hash": fp,
                }
            )
            if len(out) >= limit:
                break
        return out

    def resolve_conversation(self, query: str) -> dict[str, Any]:
        """Resolve a conversation by ID/groupId/e164/name or unambiguous substring.

        Raises PermissionError if the matched conversation is on the ignore list.
        """
        q_raw = query.strip()
        q_low = q_raw.lower()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, name, profileName, profileFamilyName, profileFullName,
                       e164, serviceId, groupId, active_at
                FROM conversations
                ORDER BY COALESCE(active_at, 0) DESC
                """
            ).fetchall()

        exact_id = []
        exact_name = []
        partial = []
        for r in rows:
            d = dict(r)
            d["displayName"] = self._display_name(d)
            if q_raw in (d.get("id"), d.get("groupId"), d.get("e164"), d.get("serviceId")):
                exact_id.append(d)
            elif d["displayName"].lower() == q_low:
                exact_name.append(d)
            elif q_low in d["displayName"].lower() or (d.get("e164") and q_low in d["e164"].lower()):
                partial.append(d)

        for bucket in (exact_id, exact_name, partial):
            if not bucket:
                continue
            # Filter out ignored conversations unless all matches in this bucket are ignored
            allowed = [b for b in bucket if not self.policy.is_conversation_ignored(b)]
            if not allowed:
                raise PermissionError(
                    f"Access to conversation '{query}' is blocked by the privacy ignore list."
                )
            if len(allowed) == 1:
                return allowed[0]
            names = [
                f"{self.policy.redact_text(b['displayName'])[0]} (id={b['id']}, type={b['type']})"
                for b in allowed[:10]
            ]
            raise ValueError(f"Multiple conversations match '{query}': " + "; ".join(names))
        raise LookupError(f"No conversation found matching '{query}'")

    def decrypt_attachment_bytes(self, att: dict[str, Any]) -> bytes:
        """Decrypt (or read) a local Signal Desktop attachment from attachments.noindex."""
        rel_path = att.get("path")
        if not rel_path:
            raise FileNotFoundError("Attachment has no local path (not downloaded in Signal Desktop)")
        norm_rel = str(rel_path).replace("\\", os.sep).replace("/", os.sep)
        full_path = self.attachments_dir / norm_rel
        if not full_path.exists():
            raise FileNotFoundError(f"Attachment blob missing on disk: {full_path}")

        raw = full_path.read_bytes()
        version = att.get("version")
        local_key = att.get("localKey")

        if version == 2 and local_key:
            key_bytes = base64.b64decode(local_key)
            if len(key_bytes) < 64:
                raise ValueError(f"Unexpected localKey length: {len(key_bytes)} bytes")
            aes_key = key_bytes[:32]
            mac_key = key_bytes[32:64]
            if len(raw) < 48:
                raise ValueError(f"Encrypted attachment too short: {len(raw)} bytes")

            iv = raw[:16]
            ciphertext = raw[16:-32]
            mac = raw[-32:]

            expected_mac = hmac.new(mac_key, raw[:-32], hashlib.sha256).digest()
            if not hmac.compare_digest(mac, expected_mac):
                raise ValueError("Attachment HMAC-SHA256 verification failed")

            decryptor = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()
            padded = decryptor.update(ciphertext) + decryptor.finalize()
            unpadder = sym_padding.PKCS7(128).unpadder()
            plaintext = unpadder.update(padded) + unpadder.finalize()

            expected_size = att.get("size")
            if isinstance(expected_size, int) and 0 < expected_size <= len(plaintext):
                plaintext = plaintext[:expected_size]

            return plaintext

        return raw

    def _hydrate_rows(
        self,
        conn: sqlcipher3.Connection,
        msg_rows: list[Any],
        name_lookup: dict[str, str],
        by_id: dict[str, dict[str, Any]],
        by_any: dict[str, dict[str, Any]],
        *,
        include_conv_fields: bool = False,
    ) -> tuple[list[dict[str, Any]], int, int]:
        """Enrich message rows, drop ignored messages, and apply redaction.

        Returns (messages, ignored_count, total_redactions).
        """
        msg_ids = [r["id"] for r in msg_rows]
        atts_by_msg: dict[str, list[dict[str, Any]]] = {}
        long_msg_by_msg: dict[str, dict[str, Any]] = {}
        reacts_by_msg: dict[str, list[dict[str, Any]]] = {}

        if msg_ids:
            for i in range(0, len(msg_ids), 400):
                chunk = msg_ids[i : i + 400]
                ph = ",".join("?" for _ in chunk)
                att_rows = conn.execute(
                    f"""
                    SELECT messageId, attachmentType, orderInMessage, contentType, fileName,
                           caption, size, width, height, duration, path, localKey, version,
                           plaintextHash, pending, error, isCorrupted, wasTooBig
                    FROM message_attachments
                    WHERE messageId IN ({ph}) AND editHistoryIndex = -1
                    ORDER BY orderInMessage ASC
                    """,
                    chunk,
                ).fetchall()
                for ar in att_rows:
                    ad = dict(ar)
                    if ad["attachmentType"] == "long-message":
                        long_msg_by_msg[ad["messageId"]] = ad
                    elif ad["attachmentType"] == "attachment":
                        atts_by_msg.setdefault(ad["messageId"], []).append(ad)

                r_rows = conn.execute(
                    f"""
                    SELECT messageId, emoji, fromId, timestamp
                    FROM reactions
                    WHERE messageId IN ({ph})
                    ORDER BY timestamp ASC
                    """,
                    chunk,
                ).fetchall()
                for rr in r_rows:
                    rd = dict(rr)
                    fid = str(rd.get("fromId") or "")
                    fc = by_any.get(fid, {})
                    fname = fc.get("displayName") or name_lookup.get(fid, fid)
                    if self.policy.is_sender_ignored([fname, fid, fc.get("e164")]):
                        continue
                    fname_red, _ = self.policy.redact_text(fname)
                    reacts_by_msg.setdefault(rd["messageId"], []).append(
                        {
                            "emoji": rd["emoji"],
                            "from": fname_red,
                            "timestamp": format_timestamp(rd["timestamp"]),
                        }
                    )

        messages: list[dict[str, Any]] = []
        ignored_count = 0
        total_redactions = 0

        for r in msg_rows:
            mid = r["id"]
            conv_id = r["conversationId"]
            conv_row = by_id.get(conv_id, {"id": conv_id, "displayName": conv_id})
            if self.policy.is_conversation_ignored(conv_row):
                ignored_count += 1
                continue

            ts = r["sent_at"] or r["timestamp"] or r["received_at"]
            mtype = r["type"]
            sender, sender_id, sender_e164, sender_cands = self._sender_info(
                mtype, r["sourceServiceId"], r["source"], name_lookup, by_any
            )

            body = r["body"] or ""
            if mid in long_msg_by_msg and long_msg_by_msg[mid].get("path"):
                try:
                    body = self.decrypt_attachment_bytes(long_msg_by_msg[mid]).decode("utf-8", errors="replace")
                except Exception:
                    pass

            quote = None
            quote_text = None
            if r["json"]:
                try:
                    j = json.loads(r["json"])
                    q = j.get("quote")
                    if isinstance(q, dict) and (q.get("text") or q.get("id")):
                        q_author = q.get("authorAci") or q.get("author") or ""
                        quote_text = q.get("text")
                        quote = {
                            "timestamp": format_timestamp(q.get("id")),
                            "author": name_lookup.get(str(q_author), str(q_author)),
                            "text": quote_text,
                        }
                except Exception:
                    pass

            raw_atts = atts_by_msg.get(mid, [])
            if self.policy.is_message_ignored(
                sender_candidates=sender_cands,
                body=body,
                quote_text=quote_text,
                attachments=raw_atts,
            ):
                ignored_count += 1
                continue

            attachments = []
            for idx, ad in enumerate(raw_atts):
                has_local = bool(ad.get("path")) and (
                    self.attachments_dir / str(ad["path"]).replace("\\", os.sep).replace("/", os.sep)
                ).exists()
                attachments.append(
                    {
                        "index": idx,
                        "contentType": ad.get("contentType"),
                        "fileName": ad.get("fileName"),
                        "caption": ad.get("caption"),
                        "size": ad.get("size"),
                        "width": ad.get("width"),
                        "height": ad.get("height"),
                        "duration": ad.get("duration"),
                        "availableLocally": has_local,
                        "pending": bool(ad.get("pending")),
                        "error": ad.get("error"),
                        "plaintextHash": ad.get("plaintextHash"),
                        "_raw": ad,
                    }
                )

            msg_dict: dict[str, Any] = {
                "id": mid,
                "timestamp": format_timestamp(ts),
                "timestampMs": ts,
                "type": mtype,
                "sender": sender,
                "senderId": sender_id,
                "senderE164": sender_e164,
                "body": body,
                "quote": quote,
                "reactions": reacts_by_msg.get(mid, []),
                "attachments": attachments,
            }
            if include_conv_fields:
                cname_red, _ = self.policy.redact_text(conv_row.get("displayName"))
                msg_dict["conversationId"] = conv_id
                msg_dict["conversationName"] = cname_red
                msg_dict["conversationType"] = conv_row.get("type")
                msg_dict["conversationGroupId"] = conv_row.get("groupId")
                msg_dict["conversationE164"] = conv_row.get("e164")

            redacted_msg, red_hits = self.policy.redact_message(msg_dict)
            total_redactions += red_hits
            messages.append(redacted_msg)

        return messages, ignored_count, total_redactions

    def get_messages(
        self,
        conversation: str,
        limit: int | None = 100,
        since: str | int | None = None,
        until: str | int | None = None,
        has_media: bool = False,
        search: str | None = None,
        ascending: bool = False,
        include_system: bool = False,
    ) -> dict[str, Any]:
        """Fetch enriched, policy-filtered, redacted messages for a conversation."""
        conv = self.resolve_conversation(conversation)
        conv_id = conv["id"]
        since_ms = parse_timestamp_filter(since, end_of_day=False)
        until_ms = parse_timestamp_filter(until, end_of_day=True)

        with self.connect() as conn:
            name_lookup, by_id, by_any = self._load_contact_maps(conn)

            clauses = ["conversationId = ?"]
            params: list[Any] = [conv_id]
            if not include_system:
                clauses.append("type IN ('incoming', 'outgoing')")
            if since_ms is not None:
                clauses.append("COALESCE(sent_at, timestamp, received_at) >= ?")
                params.append(since_ms)
            if until_ms is not None:
                clauses.append("COALESCE(sent_at, timestamp, received_at) <= ?")
                params.append(until_ms)
            if has_media:
                clauses.append(
                    "EXISTS (SELECT 1 FROM message_attachments ma "
                    "WHERE ma.messageId = messages.id AND ma.editHistoryIndex = -1 "
                    "AND ma.attachmentType = 'attachment')"
                )
            if search:
                clauses.append(
                    "(LOWER(COALESCE(body, '')) LIKE ? OR EXISTS ("
                    "SELECT 1 FROM message_attachments ma "
                    "WHERE ma.messageId = messages.id AND ma.editHistoryIndex = -1 "
                    "AND (LOWER(COALESCE(ma.caption, '')) LIKE ? OR LOWER(COALESCE(ma.fileName, '')) LIKE ?)))"
                )
                pat = f"%{search.lower()}%"
                params.extend([pat, pat, pat])

            order = "ASC" if ascending else "DESC"
            sql = f"""
                SELECT id, conversationId, sent_at, received_at, timestamp, type, body,
                       sourceServiceId, source, isErased, isViewOnce, json
                FROM messages
                WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(sent_at, timestamp, received_at) {order}
            """
            # Over-fetch slightly if limit is set so ignored rows don't starve the page
            if limit is not None and limit > 0:
                sql += f" LIMIT {int(limit) * 3}"

            msg_rows = conn.execute(sql, params).fetchall()
            messages, ignored_count, total_redactions = self._hydrate_rows(
                conn, msg_rows, name_lookup, by_id, by_any
            )

        # Prevent probing redacted content via `search`
        if search:
            q_low = search.lower()
            messages = [
                m
                for m in messages
                if q_low in (m.get("body") or "").lower()
                or any(
                    q_low in (a.get("caption") or "").lower() or q_low in (a.get("fileName") or "").lower()
                    for a in m.get("attachments", [])
                )
            ]

        if limit is not None and limit > 0:
            messages = messages[: int(limit)]

        redacted_conv_name, _ = self.policy.redact_text(conv["displayName"])
        redacted_e164, _ = self.policy.redact_text(conv.get("e164"))

        return {
            "conversation": {
                "id": conv["id"],
                "name": redacted_conv_name,
                "type": conv.get("type"),
                "groupId": conv.get("groupId"),
                "e164": redacted_e164,
                "serviceId": conv.get("serviceId"),
            },
            "count": len(messages),
            "privacy": {
                "ignoredMessagesOmitted": ignored_count,
                "redactionsApplied": total_redactions,
            },
            "messages": messages,
        }

    def get_recent_messages_since(
        self,
        since_ms: int,
        conversation: str | None = None,
        limit: int = 100,
        include_outgoing: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch non-ignored, redacted messages strictly newer than `since_ms` (oldest-first)."""
        conv_id = None
        if conversation:
            conv_id = self.resolve_conversation(conversation)["id"]

        with self.connect() as conn:
            name_lookup, by_id, by_any = self._load_contact_maps(conn)
            clauses = ["COALESCE(sent_at, timestamp, received_at) > ?"]
            params: list[Any] = [int(since_ms)]
            if include_outgoing:
                clauses.append("type IN ('incoming', 'outgoing')")
            else:
                clauses.append("type = 'incoming'")
            if conv_id:
                clauses.append("conversationId = ?")
                params.append(conv_id)

            rows = conn.execute(
                f"""
                SELECT id, conversationId, sent_at, received_at, timestamp, type, body,
                       sourceServiceId, source, isErased, isViewOnce, json
                FROM messages
                WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(sent_at, timestamp, received_at) ASC
                LIMIT ?
                """,
                params + [int(limit) * 3],
            ).fetchall()

            messages, _, _ = self._hydrate_rows(
                conn, rows, name_lookup, by_id, by_any, include_conv_fields=True
            )

        return messages[: int(limit)]

    def search_messages(
        self,
        query: str,
        conversation: str | None = None,
        limit: int = 50,
        *,
        since: str | int | None = None,
        until: str | int | None = None,
        sender: str | None = None,
        has_media: bool = False,
        regex: bool = False,
        context_messages: int = 0,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Search non-ignored, redacted messages with date range, sender, media, regex, and surrounding context."""
        conv_id = None
        if conversation:
            conv_id = self.resolve_conversation(conversation)["id"]

        since_ms = parse_timestamp_filter(since, end_of_day=False)
        until_ms = parse_timestamp_filter(until, end_of_day=True)
        compiled_rx = re.compile(query, re.IGNORECASE) if regex else None
        q_low = query.lower()

        with self.connect() as conn:
            name_lookup, by_id, by_any = self._load_contact_maps(conn)
            clauses = ["type IN ('incoming', 'outgoing')"]
            params: list[Any] = []

            if conv_id:
                clauses.append("conversationId = ?")
                params.append(conv_id)
            if since_ms is not None:
                clauses.append("COALESCE(sent_at, timestamp, received_at) >= ?")
                params.append(since_ms)
            if until_ms is not None:
                clauses.append("COALESCE(sent_at, timestamp, received_at) <= ?")
                params.append(until_ms)
            if has_media:
                clauses.append(
                    "EXISTS (SELECT 1 FROM message_attachments ma "
                    "WHERE ma.messageId = messages.id AND ma.editHistoryIndex = -1 "
                    "AND ma.attachmentType = 'attachment')"
                )
            if not regex and query:
                pat = f"%{q_low}%"
                clauses.append(
                    "(LOWER(COALESCE(body, '')) LIKE ? OR EXISTS ("
                    "SELECT 1 FROM message_attachments ma "
                    "WHERE ma.messageId = messages.id AND ma.editHistoryIndex = -1 "
                    "AND (LOWER(COALESCE(ma.caption, '')) LIKE ? OR LOWER(COALESCE(ma.fileName, '')) LIKE ?)))"
                )
                params.extend([pat, pat, pat])

            fetch_limit = max(200, (int(limit) + int(offset)) * 4)
            rows = conn.execute(
                f"""
                SELECT id, conversationId, sent_at, received_at, timestamp, type, body,
                       sourceServiceId, source, isErased, isViewOnce, json
                FROM messages
                WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(sent_at, timestamp, received_at) DESC
                LIMIT ?
                """,
                params + [fetch_limit],
            ).fetchall()

            hydrated, _, _ = self._hydrate_rows(
                conn, rows, name_lookup, by_id, by_any, include_conv_fields=True
            )

            sender_low = sender.lower().strip() if sender else None
            matched: list[dict[str, Any]] = []
            for m in hydrated:
                if sender_low:
                    scands = [m.get("sender"), m.get("senderId"), m.get("senderE164")]
                    if not any(c and sender_low in str(c).lower() for c in scands):
                        continue

                # Match post-redaction so search cannot act as an oracle on redacted text
                searchable_parts = [m.get("body") or ""] + [
                    f"{a.get('caption') or ''} {a.get('fileName') or ''}" for a in m.get("attachments", [])
                ]
                searchable = "\n".join(searchable_parts)
                if compiled_rx is not None:
                    if not compiled_rx.search(searchable):
                        continue
                elif q_low:
                    if q_low not in searchable.lower():
                        continue
                matched.append(m)

            page = matched[int(offset) : int(offset) + int(limit)]

            # Optionally attach surrounding conversation context (±N non-ignored redacted messages)
            ctx_n = max(0, min(10, int(context_messages)))
            results = []
            for m in page:
                item: dict[str, Any] = {
                    "id": m["id"],
                    "conversationId": m["conversationId"],
                    "conversationName": m["conversationName"],
                    "timestamp": m["timestamp"],
                    "timestampMs": m["timestampMs"],
                    "sender": m["sender"],
                    "body": m["body"],
                    "hasAttachments": bool(m.get("attachments")),
                    "attachments": [
                        {k: v for k, v in a.items() if not k.startswith("_")}
                        for a in m.get("attachments", [])
                    ],
                    "redactionsApplied": m.get("redactionsApplied", 0),
                }
                if ctx_n > 0 and m.get("timestampMs") is not None:
                    before_rows = conn.execute(
                        """
                        SELECT id, conversationId, sent_at, received_at, timestamp, type, body,
                               sourceServiceId, source, isErased, isViewOnce, json
                        FROM messages
                        WHERE conversationId = ? AND type IN ('incoming', 'outgoing')
                          AND COALESCE(sent_at, timestamp, received_at) < ?
                        ORDER BY COALESCE(sent_at, timestamp, received_at) DESC
                        LIMIT ?
                        """,
                        (m["conversationId"], m["timestampMs"], ctx_n * 2),
                    ).fetchall()
                    after_rows = conn.execute(
                        """
                        SELECT id, conversationId, sent_at, received_at, timestamp, type, body,
                               sourceServiceId, source, isErased, isViewOnce, json
                        FROM messages
                        WHERE conversationId = ? AND type IN ('incoming', 'outgoing')
                          AND COALESCE(sent_at, timestamp, received_at) > ?
                        ORDER BY COALESCE(sent_at, timestamp, received_at) ASC
                        LIMIT ?
                        """,
                        (m["conversationId"], m["timestampMs"], ctx_n * 2),
                    ).fetchall()
                    b_hyd, _, _ = self._hydrate_rows(conn, list(reversed(before_rows)), name_lookup, by_id, by_any)
                    a_hyd, _, _ = self._hydrate_rows(conn, after_rows, name_lookup, by_id, by_any)
                    item["contextBefore"] = [
                        {"id": x["id"], "timestamp": x["timestamp"], "sender": x["sender"], "body": x["body"], "hasAttachments": bool(x.get("attachments"))}
                        for x in b_hyd[-ctx_n:]
                    ]
                    item["contextAfter"] = [
                        {"id": x["id"], "timestamp": x["timestamp"], "sender": x["sender"], "body": x["body"], "hasAttachments": bool(x.get("attachments"))}
                        for x in a_hyd[:ctx_n]
                    ]
                results.append(item)
        return results

    def extract_attachment(
        self,
        message_id: str,
        attachment_index: int = 0,
        output_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Decrypt a single attachment from a message (enforcing ignore & redaction policies)."""
        with self.connect() as conn:
            name_lookup, by_id, by_any = self._load_contact_maps(conn)
            msg_row = conn.execute(
                """
                SELECT id, conversationId, sent_at, received_at, timestamp, type, body,
                       sourceServiceId, source, isErased, isViewOnce, json
                FROM messages
                WHERE id = ?
                """,
                (message_id,),
            ).fetchone()
            if msg_row is None:
                raise LookupError(f"Message not found: {message_id}")

            conv_row = by_id.get(msg_row["conversationId"], {"id": msg_row["conversationId"]})
            if self.policy.is_conversation_ignored(conv_row):
                raise PermissionError(
                    "Attachment extraction blocked: conversation is on the privacy ignore list."
                )

            hydrated, ignored_cnt, red_hits = self._hydrate_rows(
                conn, [msg_row], name_lookup, by_id, by_any
            )
            if ignored_cnt > 0 or not hydrated:
                raise PermissionError(
                    "Attachment extraction blocked: message matches the privacy ignore list."
                )
            msg = hydrated[0]
            if red_hits > 0 and self.policy.block_media_on_redacted:
                raise PermissionError(
                    "Attachment extraction blocked: message triggered redaction and blockMediaOnRedactedMessage is enabled."
                )

            atts = msg.get("attachments", [])
            if not atts:
                raise LookupError(f"No attachments found for message_id={message_id}")
            if attachment_index < 0 or attachment_index >= len(atts):
                raise IndexError(
                    f"attachment_index={attachment_index} out of range (message has {len(atts)} attachment(s))"
                )

            att = atts[attachment_index]
            raw_att = att.get("_raw")
            if not raw_att:
                raise PermissionError("Attachment is unavailable or blocked by privacy policy.")

        data = self.decrypt_attachment_bytes(raw_att)
        ext = guess_extension(att.get("contentType"), att.get("fileName"))

        if output_path is None:
            out_dir = Path(tempfile.gettempdir()) / "signal_mcp_attachments"
            out_dir.mkdir(parents=True, exist_ok=True)
            safe_name = f"{message_id[-8:]}_{attachment_index}{ext}"
            dest = out_dir / safe_name
        else:
            dest = Path(output_path)
            if dest.is_dir() or str(output_path).endswith(("/", "\\")):
                dest.mkdir(parents=True, exist_ok=True)
                dest = dest / f"{message_id[-8:]}_{attachment_index}{ext}"
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)

        dest.write_bytes(data)
        if raw_att.get("sentAt"):
            ts_sec = raw_att["sentAt"] / 1000.0
            try:
                os.utime(dest, (ts_sec, ts_sec))
            except OSError:
                pass

        return {
            "messageId": message_id,
            "attachmentIndex": attachment_index,
            "outputPath": str(dest),
            "contentType": att.get("contentType"),
            "fileName": att.get("fileName"),
            "caption": att.get("caption"),
            "sizeBytes": len(data),
            "sentAt": format_timestamp(raw_att.get("sentAt")),
        }


def strip_internal_fields(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a JSON-safe copy of messages with private `_raw` attachment keys removed."""
    cleaned = []
    for m in messages:
        mc = dict(m)
        mc["attachments"] = [
            {k: v for k, v in a.items() if not k.startswith("_")}
            for a in m.get("attachments", [])
        ]
        cleaned.append(mc)
    return cleaned
