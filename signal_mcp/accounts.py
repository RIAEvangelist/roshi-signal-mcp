"""Multi-account registry for Roshi's Signal MCP.

Manages named Signal account profiles backed by ~/.roshi-signal-mcp/accounts.json
(or $ROSHI_SIGNAL_STATE_DIR/accounts.json), supporting:
- Multiple linked `signal-cli` phone numbers (`+1...`)
- Multiple local Signal Desktop profile directories
- Case-insensitive lookup by alias, phone number, or custom labels (e.g. 'work', 'personal')
- Environment-variable account selection: SIGNAL_ACCOUNT -> ROSHI_ACCOUNT -> AGY_ACCOUNT
- Atomic writes with 0600 permissions on POSIX

Security boundary:
This registry stores ONLY non-secret profile metadata (alias, phone, directory path,
labels, notes, added_at). It NEVER stores, logs, or exposes Signal Desktop SQLCipher
database keys (`key`, `encryptedKey`) or attachment `localKey` values.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ENV_ACCOUNT_VARS = ("SIGNAL_ACCOUNT", "ROSHI_ACCOUNT", "AGY_ACCOUNT")
_E164_RE = re.compile(r"^\+\d{7,15}$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_accounts_path() -> Path:
    state_dir = Path(
        os.environ.get("ROSHI_SIGNAL_STATE_DIR") or (Path.home() / ".roshi-signal-mcp")
    )
    return state_dir / "accounts.json"


def _clean_phone_candidate(value: str) -> str:
    return re.sub(r"[\s\-()]+", "", value.strip())


def _is_phone_like(value: str) -> bool:
    return bool(_E164_RE.fullmatch(_clean_phone_candidate(value)))


def _normalize_phone(phone: str | None) -> str | None:
    if phone is None:
        return None
    raw = phone.strip()
    if not raw:
        return None
    cleaned = _clean_phone_candidate(raw)
    if not _E164_RE.fullmatch(cleaned):
        raise ValueError(
            f"Invalid phone number '{phone}'. Expected E.164 format starting with '+', e.g. '+15551234567'."
        )
    return cleaned


def _get_env_account() -> tuple[str | None, str | None]:
    for var in ENV_ACCOUNT_VARS:
        val = (os.environ.get(var) or "").strip()
        if val:
            return val, var
    return None, None


@dataclass
class SignalAccountProfile:
    """Non-secret metadata for a Signal Desktop profile and/or linked signal-cli phone number."""

    alias: str
    phone: str | None = None
    signal_desktop_dir: str | None = None
    labels: list[str] = field(default_factory=list)
    notes: str = ""
    added_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias": self.alias,
            "phone": self.phone,
            "signal_desktop_dir": self.signal_desktop_dir,
            "labels": list(self.labels),
            "notes": self.notes,
            "added_at": self.added_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SignalAccountProfile:
        alias = str(data.get("alias") or "").strip()
        if not alias:
            raise ValueError("Account profile is missing a valid 'alias'.")
        raw_phone = data.get("phone")
        phone = _normalize_phone(str(raw_phone)) if raw_phone else None
        raw_dir = data.get("signal_desktop_dir")
        desktop_dir = str(raw_dir).strip() if raw_dir else None
        raw_labels = data.get("labels") or []
        labels: list[str] = []
        seen_low: set[str] = set()
        if isinstance(raw_labels, list):
            for lbl in raw_labels:
                s = str(lbl).strip()
                if s and s.lower() not in seen_low:
                    labels.append(s)
                    seen_low.add(s.lower())
        notes = str(data.get("notes") or "")
        added_at = str(data.get("added_at") or _now_iso())
        return cls(
            alias=alias,
            phone=phone,
            signal_desktop_dir=desktop_dir or None,
            labels=labels,
            notes=notes,
            added_at=added_at,
        )


class SignalAccountStore:
    """Persistent multi-account registry backed by ~/.roshi-signal-mcp/accounts.json."""

    def __init__(self, accounts_path: str | Path | None = None):
        self.accounts_path = Path(accounts_path) if accounts_path else _default_accounts_path()
        self._mtime_ns: int | None = None
        self._default_account: str | None = None
        self._accounts: dict[str, SignalAccountProfile] = {}
        self.reload(force=True)

    @property
    def default_account(self) -> str | None:
        self.reload()
        return self._default_account

    def reload(self, force: bool = False) -> None:
        """Reload accounts.json if modified on disk (safe across MCP server + CLI processes)."""
        if not self.accounts_path.exists():
            if force or self._mtime_ns is not None:
                self._default_account = None
                self._accounts = {}
                self._mtime_ns = None
            return

        st = self.accounts_path.stat()
        if not force and self._mtime_ns == st.st_mtime_ns:
            return

        raw = json.loads(self.accounts_path.read_text(encoding="utf-8"))
        accounts: dict[str, SignalAccountProfile] = {}
        raw_accounts = raw.get("accounts") if isinstance(raw, dict) else None
        if isinstance(raw_accounts, dict):
            for key, entry in raw_accounts.items():
                if not isinstance(entry, dict):
                    continue
                item = dict(entry)
                if not item.get("alias"):
                    item["alias"] = key
                try:
                    prof = SignalAccountProfile.from_dict(item)
                except ValueError:
                    continue
                accounts[prof.alias] = prof
        elif isinstance(raw_accounts, list):
            for entry in raw_accounts:
                if not isinstance(entry, dict):
                    continue
                try:
                    prof = SignalAccountProfile.from_dict(entry)
                except ValueError:
                    continue
                accounts[prof.alias] = prof

        default_acct = raw.get("default_account") if isinstance(raw, dict) else None
        if isinstance(default_acct, str):
            default_acct = default_acct.strip() or None
        else:
            default_acct = None
        if default_acct and default_acct not in accounts:
            # Resolve case-insensitively if needed
            matched_key = next((k for k in accounts if k.lower() == default_acct.lower()), None)
            default_acct = matched_key

        self._accounts = accounts
        self._default_account = default_acct
        self._mtime_ns = st.st_mtime_ns

    def _save(self) -> None:
        parent = self.accounts_path.parent
        existed = parent.exists()
        parent.mkdir(parents=True, exist_ok=True)
        if not existed and os.name != "nt":
            try:
                os.chmod(parent, 0o700)
            except OSError:
                pass

        payload = {
            "version": 1,
            "default_account": self._default_account,
            "updated_at": _now_iso(),
            "accounts": {
                alias: prof.to_dict() for alias, prof in self._accounts.items()
            },
        }
        tmp = self.accounts_path.with_name(f".{self.accounts_path.name}.{os.getpid()}.tmp")
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        if os.name != "nt":
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(serialized)
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        else:
            tmp.write_text(serialized, encoding="utf-8")

        tmp.replace(self.accounts_path)
        if os.name != "nt":
            try:
                os.chmod(self.accounts_path, 0o600)
            except OSError:
                pass
        self._mtime_ns = self.accounts_path.stat().st_mtime_ns

    def _find_profile(self, selector: str) -> SignalAccountProfile | None:
        """Find a profile by alias, phone number, or custom label (all case-insensitive)."""
        q = selector.strip()
        if not q:
            return None
        q_low = q.lower()

        # 1. Exact alias match (case-insensitive)
        for alias, prof in self._accounts.items():
            if alias.lower() == q_low:
                return prof

        # 2. Exact phone match
        q_phone = _clean_phone_candidate(q) if _is_phone_like(q) else q
        phone_matches = [
            prof
            for prof in self._accounts.values()
            if prof.phone and prof.phone.lower() == q_phone.lower()
        ]
        if len(phone_matches) == 1:
            return phone_matches[0]
        if len(phone_matches) > 1:
            aliases = ", ".join(p.alias for p in phone_matches)
            raise ValueError(f"Multiple Signal accounts share phone '{selector}': {aliases}")

        # 3. Custom label match (case-insensitive)
        label_matches = [
            prof
            for prof in self._accounts.values()
            if any(lbl.lower() == q_low for lbl in prof.labels)
        ]
        if len(label_matches) == 1:
            return label_matches[0]
        if len(label_matches) > 1:
            aliases = ", ".join(p.alias for p in label_matches)
            raise ValueError(f"Multiple Signal accounts match label '{selector}': {aliases}")

        return None

    def _assert_label_available(self, label: str, owner_alias: str) -> str:
        clean = label.strip()
        if not clean:
            raise ValueError("Label cannot be empty.")
        low = clean.lower()
        for alias, prof in self._accounts.items():
            if alias.lower() == owner_alias.lower():
                continue
            if any(existing.lower() == low for existing in prof.labels):
                raise ValueError(
                    f"Label '{clean}' is already assigned to account '{alias}'. "
                    "Remove it from that account first or choose a distinct label."
                )
        return clean

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def list_accounts(
        self,
        discovered_cli_accounts: list[str] | None = None,
    ) -> dict[str, Any]:
        """List registered Signal account profiles and optional signal-cli discovered numbers."""
        self.reload()
        env_val, env_source = _get_env_account()
        discovered = list(dict.fromkeys(discovered_cli_accounts or []))
        discovered_set = set(discovered)

        registered_phones: set[str] = set()
        items: list[dict[str, Any]] = []
        for alias, prof in self._accounts.items():
            if prof.phone:
                registered_phones.add(prof.phone)
            entry = prof.to_dict()
            entry["is_default"] = alias == self._default_account
            if prof.signal_desktop_dir:
                entry["desktop_dir_exists"] = Path(prof.signal_desktop_dir).expanduser().exists()
            else:
                entry["desktop_dir_exists"] = None
            if discovered_cli_accounts is not None:
                entry["linked_in_signal_cli"] = bool(prof.phone and prof.phone in discovered_set)
            items.append(entry)

        unregistered_cli = [p for p in discovered if p not in registered_phones]

        return {
            "accounts_path": str(self.accounts_path),
            "default_account": self._default_account,
            "active_env_account": env_val,
            "active_env_source": env_source,
            "count": len(items),
            "accounts": items,
            "discovered_cli_accounts": discovered,
            "unregistered_cli_accounts": unregistered_cli,
        }

    def get_account(self, account: str | None = None) -> SignalAccountProfile | None:
        """Resolve a profile by explicit selector, env var (SIGNAL_ACCOUNT/ROSHI_ACCOUNT/AGY_ACCOUNT), or default."""
        self.reload()
        explicit = account.strip() if isinstance(account, str) and account.strip() else None
        if explicit is not None:
            return self._find_profile(explicit)

        env_val, _ = _get_env_account()
        if env_val is not None:
            return self._find_profile(env_val)

        if self._default_account:
            return self._accounts.get(self._default_account)
        return None

    def upsert_account(
        self,
        alias: str,
        *,
        phone: str | None = None,
        signal_desktop_dir: str | None = None,
        labels: list[str] | None = None,
        notes: str | None = None,
        make_default: bool = False,
    ) -> SignalAccountProfile:
        """Create or update a Signal account profile."""
        self.reload()
        clean_alias = (alias or "").strip()
        if not clean_alias:
            raise ValueError("Account alias cannot be empty.")

        existing_key = next(
            (k for k in self._accounts if k.lower() == clean_alias.lower()),
            None,
        )
        if existing_key is not None:
            prof = self._accounts[existing_key]
            target_alias = existing_key
        else:
            prof = SignalAccountProfile(alias=clean_alias)
            target_alias = clean_alias

        if phone is not None:
            prof.phone = _normalize_phone(phone)

        if signal_desktop_dir is not None:
            stripped_dir = signal_desktop_dir.strip()
            prof.signal_desktop_dir = stripped_dir or None

        if labels is not None:
            seen_low = {lbl.lower() for lbl in prof.labels}
            for raw_lbl in labels:
                clean_lbl = self._assert_label_available(raw_lbl, target_alias)
                if clean_lbl.lower() not in seen_low:
                    prof.labels.append(clean_lbl)
                    seen_low.add(clean_lbl.lower())

        if notes is not None:
            prof.notes = notes

        self._accounts[target_alias] = prof
        if make_default or self._default_account is None:
            self._default_account = target_alias

        self._save()
        return prof

    def set_default_account(self, account: str) -> SignalAccountProfile:
        """Set the default account by alias, phone number, or custom label."""
        self.reload()
        prof = self._find_profile(account)
        if prof is None:
            raise LookupError(f"Signal account '{account}' not found.")
        self._default_account = prof.alias
        self._save()
        return prof

    def add_label(self, account: str, label: str) -> SignalAccountProfile:
        """Attach a custom label (e.g. 'work', 'personal') to an account."""
        self.reload()
        prof = self._find_profile(account)
        if prof is None:
            raise LookupError(f"Signal account '{account}' not found.")
        clean_lbl = self._assert_label_available(label, prof.alias)
        if not any(existing.lower() == clean_lbl.lower() for existing in prof.labels):
            prof.labels.append(clean_lbl)
            self._save()
        return prof

    def remove_label(self, account: str, label: str) -> SignalAccountProfile:
        """Remove a custom label from an account."""
        self.reload()
        prof = self._find_profile(account)
        if prof is None:
            raise LookupError(f"Signal account '{account}' not found.")
        target = label.strip().lower()
        new_labels = [lbl for lbl in prof.labels if lbl.lower() != target]
        if len(new_labels) == len(prof.labels):
            raise LookupError(f"Label '{label}' not found on account '{prof.alias}'.")
        prof.labels = new_labels
        self._save()
        return prof

    def remove_account(self, account: str) -> dict[str, Any]:
        """Remove an account profile from the registry."""
        self.reload()
        prof = self._find_profile(account)
        if prof is None:
            raise LookupError(f"Signal account '{account}' not found.")
        del self._accounts[prof.alias]
        if self._default_account == prof.alias:
            self._default_account = next(iter(self._accounts), None)
        self._save()
        return {
            "removed": prof.alias,
            "default_account": self._default_account,
            "remaining_count": len(self._accounts),
        }

    def resolve_phone(
        self,
        account: str | None = None,
        discovered_cli_accounts: list[str] | None = None,
    ) -> str | None:
        """Resolve an account selector to a signal-cli E.164 phone number.

        Precedence:
        1. Explicit `account` argument (alias, phone, label, or raw E.164 phone)
        2. Environment variable (`SIGNAL_ACCOUNT`, `ROSHI_ACCOUNT`, `AGY_ACCOUNT`)
        3. Registered `default_account` phone number
        4. First phone number in `discovered_cli_accounts`
        """
        self.reload()
        explicit = account.strip() if isinstance(account, str) and account.strip() else None
        env_val, _ = _get_env_account()
        selector = explicit or env_val

        if selector is not None:
            prof = self._find_profile(selector)
            if prof is not None:
                if prof.phone:
                    return prof.phone
                raise ValueError(
                    f"Signal account '{prof.alias}' does not have a signal-cli phone number configured. "
                    f"Set one via manage_accounts(action='add', account='{prof.alias}', phone='+1...')."
                )
            if _is_phone_like(selector):
                return _normalize_phone(selector)
            raise LookupError(
                f"Unknown Signal account '{selector}'. Register it via manage_accounts(action='add', ...) "
                "or provide an E.164 phone number (+1...)."
            )

        if self._default_account and self._default_account in self._accounts:
            default_prof = self._accounts[self._default_account]
            if default_prof.phone:
                return default_prof.phone

        if discovered_cli_accounts:
            return discovered_cli_accounts[0]
        return None

    def resolve_desktop_dir(self, account: str | None = None) -> Path | None:
        """Resolve an account selector to a custom Signal Desktop profile directory (or None for OS default).

        Precedence:
        1. Explicit `account` argument (raises LookupError if unregistered)
        2. Environment variable (`SIGNAL_ACCOUNT`, `ROSHI_ACCOUNT`, `AGY_ACCOUNT`)
        3. Registered `default_account`
        """
        self.reload()
        explicit = account.strip() if isinstance(account, str) and account.strip() else None
        if explicit is not None:
            prof = self._find_profile(explicit)
            if prof is None:
                raise LookupError(
                    f"Unknown Signal account '{explicit}'. Use list_accounts or "
                    "manage_accounts(action='add', ...) to register it."
                )
            return Path(prof.signal_desktop_dir).expanduser() if prof.signal_desktop_dir else None

        env_val, _ = _get_env_account()
        if env_val is not None:
            prof = self._find_profile(env_val)
            if prof is not None:
                return Path(prof.signal_desktop_dir).expanduser() if prof.signal_desktop_dir else None
            if _is_phone_like(env_val):
                # Backwards compatibility: SIGNAL_ACCOUNT=+1... set for signal-cli without a profile entry
                return None
            raise LookupError(
                f"Unknown Signal account '{env_val}' from environment. "
                "Register it with manage_accounts or unset the environment variable."
            )

        if self._default_account and self._default_account in self._accounts:
            default_prof = self._accounts[self._default_account]
            return Path(default_prof.signal_desktop_dir).expanduser() if default_prof.signal_desktop_dir else None

        return None
