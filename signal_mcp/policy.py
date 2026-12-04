"""Privacy Policy Engine: strict ignore list (blocklist) and redaction rules.

Stored privately per-user at ~/.roshi-signal-mcp/privacy_policy.json (outside any repo).
Supports an optional `locked` mode (toggled only via CLI or editing the JSON file directly)
that blocks MCP callers from weakening redaction rules or removing ignore entries.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_STATE_DIR = Path(
    os.environ.get("ROSHI_SIGNAL_STATE_DIR") or (Path.home() / ".roshi-signal-mcp")
)
DEFAULT_POLICY_PATH = DEFAULT_STATE_DIR / "privacy_policy.json"


# Built-in redaction presets (compiled regex + replacement label)
REDACTION_PRESETS: dict[str, dict[str, str]] = {
    "ssn": {
        "description": "US Social Security Numbers / ITINs (XXX-XX-XXXX or XXX XX XXXX)",
        "pattern": r"(?<![A-Za-z0-9])(?!000|666)\d{3}[-\s](?!00)\d{2}[-\s](?!0000)\d{4}(?![A-Za-z0-9])",
        "replacement": "[REDACTED:SSN]",
    },
    "credit_card": {
        "description": "Payment card numbers (13-19 digits with optional spaces/dashes)",
        "pattern": r"(?<![A-Za-z0-9])(?:\d[ -]*?){13,19}(?![A-Za-z0-9])",
        "replacement": "[REDACTED:CARD]",
    },
    "email": {
        "description": "Email addresses",
        "pattern": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "replacement": "[REDACTED:EMAIL]",
    },
    "phone": {
        "description": "Phone numbers (US & international formats)",
        "pattern": r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b",
        "replacement": "[REDACTED:PHONE]",
    },
    "secrets": {
        "description": "API keys, bearer tokens, private key headers, AWS/GitHub/OpenAI keys",
        "pattern": (
            r"(?:-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
            r"|Bearer\s+[A-Za-z0-9\-._~+/]+=*"
            r"|\bsk-[A-Za-z0-9_-]{16,}\b"
            r"|\bgh[pousr]_[A-Za-z0-9]{20,}\b"
            r"|\bAKIA[0-9A-Z]{16}\b"
            r"|\bAIza[0-9A-Za-z\-_]{35}\b)"
        ),
        "replacement": "[REDACTED:SECRET]",
    },
    "bank_account": {
        "description": "Labeled bank account / routing numbers",
        "pattern": r"(?i)\b(?:routing|acct|account|iban|swift)\s*(?:#|no\.?|number)?\s*[:=-]?\s*[A-Z0-9-]{6,24}\b",
        "replacement": "[REDACTED:BANK]",
    },
    "ipv4": {
        "description": "IPv4 addresses",
        "pattern": r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b",
        "replacement": "[REDACTED:IP]",
    },
}


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    rev = digits[::-1]
    for i, ch in enumerate(rev):
        n = ord(ch) - 48
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _default_policy_dict() -> dict[str, Any]:
    return {
        "version": 1,
        "locked": False,
        "updatedAt": None,
        "ignore": {
            "conversations": [],
            "senders": [],
            "keywords": [],
            "regexes": [],
            "blockSendToIgnored": True,
        },
        "redaction": {
            "enabled": True,
            "presets": [],
            "terms": [],
            "regexes": [],
            "blockMediaOnRedactedMessage": False,
        },
    }


def _match_identifier(pattern: str, candidates: list[str | None]) -> bool:
    """Case-insensitive exact or glob match against any non-empty candidate identifier."""
    pat = pattern.strip().lower()
    if not pat:
        return False
    has_glob = any(c in pat for c in ("*", "?", "["))
    for c in candidates:
        if not c:
            continue
        val = str(c).strip().lower()
        if not val:
            continue
        if has_glob:
            if fnmatch.fnmatch(val, pat):
                return True
        else:
            if val == pat or pat in val:
                return True
    return False


class PolicyLockedError(PermissionError):
    """Raised when an MCP caller attempts to weaken a locked privacy policy."""


@dataclass
class CompiledRedactionRule:
    name: str
    regex: re.Pattern[str]
    replacement: str
    luhn_check: bool = False


class PrivacyPolicy:
    """Loads, persists, and enforces Signal ignore lists and redaction rules."""

    def __init__(self, policy_path: str | Path | None = None):
        self.policy_path = Path(policy_path) if policy_path else DEFAULT_POLICY_PATH
        self._mtime_ns: int | None = None
        self._data: dict[str, Any] = _default_policy_dict()
        self._compiled_ignore_regexes: list[re.Pattern[str]] = []
        self._compiled_redactions: list[CompiledRedactionRule] = []
        self.reload(force=True)

    def reload(self, force: bool = False) -> None:
        """Reload policy from disk if changed (safe for multi-process MCP + CLI)."""
        if not self.policy_path.exists():
            if force or self._mtime_ns is not None:
                self._data = _default_policy_dict()
                self._mtime_ns = None
                self._compile()
            return

        st = self.policy_path.stat()
        if not force and self._mtime_ns == st.st_mtime_ns:
            return

        raw = json.loads(self.policy_path.read_text(encoding="utf-8"))
        merged = _default_policy_dict()
        merged["locked"] = bool(raw.get("locked", False))
        merged["updatedAt"] = raw.get("updatedAt")
        if isinstance(raw.get("ignore"), dict):
            merged["ignore"].update(raw["ignore"])
        if isinstance(raw.get("redaction"), dict):
            merged["redaction"].update(raw["redaction"])

        self._data = merged
        self._mtime_ns = st.st_mtime_ns
        self._compile()

    def _save(self) -> None:
        self.policy_path.parent.mkdir(parents=True, exist_ok=True)
        self._data["updatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        tmp = self.policy_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.policy_path)
        self._mtime_ns = self.policy_path.stat().st_mtime_ns
        self._compile()

    def _compile(self) -> None:
        ig = self._data["ignore"]
        self._compiled_ignore_regexes = []
        for pat in ig.get("regexes", []):
            try:
                self._compiled_ignore_regexes.append(re.compile(pat, re.IGNORECASE))
            except re.error:
                continue

        rd = self._data["redaction"]
        self._compiled_redactions = []
        if not rd.get("enabled", True):
            return

        for preset_name in rd.get("presets", []):
            spec = REDACTION_PRESETS.get(preset_name)
            if spec:
                self._compiled_redactions.append(
                    CompiledRedactionRule(
                        name=f"preset:{preset_name}",
                        regex=re.compile(spec["pattern"]),
                        replacement=spec["replacement"],
                        luhn_check=(preset_name == "credit_card"),
                    )
                )

        for entry in rd.get("terms", []):
            if isinstance(entry, str):
                term = entry
                replacement = "[REDACTED]"
                case_sensitive = False
                whole_word = False
            elif isinstance(entry, dict):
                term = str(entry.get("term", ""))
                replacement = str(entry.get("replacement") or "[REDACTED]")
                case_sensitive = bool(entry.get("caseSensitive", False))
                whole_word = bool(entry.get("wholeWord", False))
            else:
                continue
            if not term:
                continue
            escaped = re.escape(term)
            if whole_word:
                escaped = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
            flags = 0 if case_sensitive else re.IGNORECASE
            self._compiled_redactions.append(
                CompiledRedactionRule(
                    name=f"term:{term[:24]}",
                    regex=re.compile(escaped, flags),
                    replacement=replacement,
                )
            )

        for entry in rd.get("regexes", []):
            if isinstance(entry, str):
                pat = entry
                replacement = "[REDACTED]"
                case_sensitive = False
                label = "regex"
            elif isinstance(entry, dict):
                pat = str(entry.get("pattern", ""))
                replacement = str(entry.get("replacement") or "[REDACTED]")
                case_sensitive = bool(entry.get("caseSensitive", False))
                label = str(entry.get("name") or "regex")
            else:
                continue
            if not pat:
                continue
            flags = 0 if case_sensitive else re.IGNORECASE
            try:
                self._compiled_redactions.append(
                    CompiledRedactionRule(
                        name=f"regex:{label}",
                        regex=re.compile(pat, flags),
                        replacement=replacement,
                    )
                )
            except re.error:
                continue

    # ------------------------------------------------------------------
    # Policy inspection & mutation
    # ------------------------------------------------------------------

    def get_summary(self) -> dict[str, Any]:
        self.reload()
        data = deepcopy(self._data)
        data["policyPath"] = str(self.policy_path)
        data["availablePresets"] = {
            k: v["description"] for k, v in REDACTION_PRESETS.items()
        }
        return data

    def _ensure_unlocked_for_weakening(self, allow_when_locked: bool) -> None:
        self.reload()
        if self._data.get("locked") and not allow_when_locked:
            raise PolicyLockedError(
                f"Privacy policy is locked ({self.policy_path}). "
                "Unlock via CLI (`policy unlock`) or edit the file manually to weaken or remove protections."
            )

    def set_locked(self, locked: bool) -> dict[str, Any]:
        self.reload()
        self._data["locked"] = bool(locked)
        self._save()
        return self.get_summary()

    def add_ignore(
        self,
        category: str,
        value: str,
    ) -> dict[str, Any]:
        """Add an entry to ignore list. Categories: conversations, senders, keywords, regexes."""
        self.reload()
        if category not in ("conversations", "senders", "keywords", "regexes"):
            raise ValueError(f"Invalid ignore category '{category}'. Use: conversations, senders, keywords, regexes.")
        val = value.strip()
        if not val:
            raise ValueError("Ignore value cannot be empty.")
        if category == "regexes":
            re.compile(val, re.IGNORECASE)  # validate regex syntax
        bucket: list[str] = self._data["ignore"][category]
        if val not in bucket:
            bucket.append(val)
            self._save()
        return self.get_summary()

    def remove_ignore(
        self,
        category: str,
        value: str,
        allow_when_locked: bool = False,
    ) -> dict[str, Any]:
        self._ensure_unlocked_for_weakening(allow_when_locked)
        if category not in ("conversations", "senders", "keywords", "regexes"):
            raise ValueError(f"Invalid ignore category '{category}'.")
        bucket: list[str] = self._data["ignore"][category]
        target = value.strip()
        new_bucket = [x for x in bucket if x != target and x.lower() != target.lower()]
        if len(new_bucket) == len(bucket):
            raise LookupError(f"'{value}' not found in ignore.{category}")
        self._data["ignore"][category] = new_bucket
        self._save()
        return self.get_summary()

    def set_block_send_to_ignored(
        self,
        enabled: bool,
        allow_when_locked: bool = False,
    ) -> dict[str, Any]:
        if not enabled:
            self._ensure_unlocked_for_weakening(allow_when_locked)
        else:
            self.reload()
        self._data["ignore"]["blockSendToIgnored"] = bool(enabled)
        self._save()
        return self.get_summary()

    def set_redaction_enabled(
        self,
        enabled: bool,
        allow_when_locked: bool = False,
    ) -> dict[str, Any]:
        if not enabled:
            self._ensure_unlocked_for_weakening(allow_when_locked)
        else:
            self.reload()
        self._data["redaction"]["enabled"] = bool(enabled)
        self._save()
        return self.get_summary()

    def set_block_media_on_redacted(
        self,
        enabled: bool,
        allow_when_locked: bool = False,
    ) -> dict[str, Any]:
        if not enabled:
            self._ensure_unlocked_for_weakening(allow_when_locked)
        else:
            self.reload()
        self._data["redaction"]["blockMediaOnRedactedMessage"] = bool(enabled)
        self._save()
        return self.get_summary()

    def enable_redaction_preset(self, preset: str) -> dict[str, Any]:
        self.reload()
        p = preset.strip().lower()
        if p not in REDACTION_PRESETS:
            raise ValueError(
                f"Unknown redaction preset '{preset}'. Available: {', '.join(REDACTION_PRESETS)}"
            )
        presets: list[str] = self._data["redaction"]["presets"]
        if p not in presets:
            presets.append(p)
            self._save()
        return self.get_summary()

    def disable_redaction_preset(self, preset: str, allow_when_locked: bool = False) -> dict[str, Any]:
        self._ensure_unlocked_for_weakening(allow_when_locked)
        p = preset.strip().lower()
        presets: list[str] = self._data["redaction"]["presets"]
        if p not in presets:
            raise LookupError(f"Preset '{preset}' is not currently enabled.")
        self._data["redaction"]["presets"] = [x for x in presets if x != p]
        self._save()
        return self.get_summary()

    def add_redaction_term(
        self,
        term: str,
        replacement: str = "[REDACTED]",
        case_sensitive: bool = False,
        whole_word: bool = False,
    ) -> dict[str, Any]:
        self.reload()
        t = term.strip()
        if not t:
            raise ValueError("Redaction term cannot be empty.")
        terms: list[dict[str, Any]] = self._data["redaction"]["terms"]
        # Replace if same term already present
        terms = [x for x in terms if not (isinstance(x, dict) and x.get("term") == t) and x != t]
        terms.append(
            {
                "term": t,
                "replacement": replacement or "[REDACTED]",
                "caseSensitive": bool(case_sensitive),
                "wholeWord": bool(whole_word),
            }
        )
        self._data["redaction"]["terms"] = terms
        self._save()
        return self.get_summary()

    def remove_redaction_term(self, term: str, allow_when_locked: bool = False) -> dict[str, Any]:
        self._ensure_unlocked_for_weakening(allow_when_locked)
        t = term.strip()
        terms = self._data["redaction"]["terms"]
        new_terms = [
            x
            for x in terms
            if not (
                (isinstance(x, str) and x.lower() == t.lower())
                or (isinstance(x, dict) and str(x.get("term", "")).lower() == t.lower())
            )
        ]
        if len(new_terms) == len(terms):
            raise LookupError(f"Redaction term '{term}' not found.")
        self._data["redaction"]["terms"] = new_terms
        self._save()
        return self.get_summary()

    def add_redaction_regex(
        self,
        name: str,
        pattern: str,
        replacement: str = "[REDACTED]",
        case_sensitive: bool = False,
    ) -> dict[str, Any]:
        self.reload()
        n = name.strip()
        if not n or not pattern:
            raise ValueError("Both 'name' and 'pattern' are required.")
        re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)  # validate
        regexes: list[dict[str, Any]] = self._data["redaction"]["regexes"]
        regexes = [x for x in regexes if not (isinstance(x, dict) and x.get("name") == n)]
        regexes.append(
            {
                "name": n,
                "pattern": pattern,
                "replacement": replacement or "[REDACTED]",
                "caseSensitive": bool(case_sensitive),
            }
        )
        self._data["redaction"]["regexes"] = regexes
        self._save()
        return self.get_summary()

    def remove_redaction_regex(self, name: str, allow_when_locked: bool = False) -> dict[str, Any]:
        self._ensure_unlocked_for_weakening(allow_when_locked)
        n = name.strip().lower()
        regexes = self._data["redaction"]["regexes"]
        new_regexes = [
            x
            for x in regexes
            if not (isinstance(x, dict) and str(x.get("name", "")).lower() == n)
        ]
        if len(new_regexes) == len(regexes):
            raise LookupError(f"Redaction regex '{name}' not found.")
        self._data["redaction"]["regexes"] = new_regexes
        self._save()
        return self.get_summary()

    # ------------------------------------------------------------------
    # Enforcement checks (always reload lazily if file changed on disk)
    # ------------------------------------------------------------------

    @property
    def block_send_to_ignored(self) -> bool:
        self.reload()
        return bool(self._data["ignore"].get("blockSendToIgnored", True))

    @property
    def block_media_on_redacted(self) -> bool:
        self.reload()
        return bool(self._data["redaction"].get("blockMediaOnRedactedMessage", False))

    def is_conversation_ignored(self, conv: dict[str, Any]) -> bool:
        """Return True if a conversation dict matches any ignored conversation or ignored DM sender."""
        self.reload()
        ig = self._data["ignore"]
        conv_patterns: list[str] = ig.get("conversations", [])
        sender_patterns: list[str] = ig.get("senders", [])

        candidates = [
            conv.get("id"),
            conv.get("displayName"),
            conv.get("name"),
            conv.get("profileFullName"),
            conv.get("profileName"),
            conv.get("e164"),
            conv.get("serviceId"),
            conv.get("groupId"),
        ]
        for pat in conv_patterns:
            if _match_identifier(pat, candidates):
                return True

        # For private DMs, ignoring the contact in ignore.senders also ignores the DM conversation
        if conv.get("type") == "private":
            for pat in sender_patterns:
                if _match_identifier(pat, candidates):
                    return True
        return False

    def is_sender_ignored(self, candidates: list[str | None]) -> bool:
        self.reload()
        for pat in self._data["ignore"].get("senders", []):
            if _match_identifier(pat, candidates):
                return True
        return False

    def is_text_ignored(self, *texts: str | None) -> bool:
        """Return True if any text matches an ignored keyword or regex."""
        self.reload()
        keywords: list[str] = self._data["ignore"].get("keywords", [])
        if not keywords and not self._compiled_ignore_regexes:
            return False
        for t in texts:
            if not t:
                continue
            low = t.lower()
            for kw in keywords:
                if kw and kw.lower() in low:
                    return True
            for rx in self._compiled_ignore_regexes:
                if rx.search(t):
                    return True
        return False

    def is_message_ignored(
        self,
        *,
        sender_candidates: list[str | None],
        body: str | None,
        quote_text: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Return True if a message must be completely excluded under ignore rules."""
        if self.is_sender_ignored(sender_candidates):
            return True
        texts: list[str | None] = [body, quote_text]
        for a in attachments or []:
            texts.append(a.get("caption"))
            texts.append(a.get("fileName"))
        return self.is_text_ignored(*texts)

    def redact_text(self, text: str | None) -> tuple[str | None, int]:
        """Apply all active redaction rules to a string. Returns (redacted_text, replacement_count)."""
        self.reload()
        if not text or not self._compiled_redactions:
            return text, 0

        out = text
        total_hits = 0
        for rule in self._compiled_redactions:
            if rule.luhn_check:
                def _card_sub(m: re.Match[str], repl: str = rule.replacement) -> str:
                    nonlocal total_hits
                    digits = re.sub(r"\D", "", m.group(0))
                    if _luhn_valid(digits):
                        total_hits += 1
                        return repl
                    return m.group(0)

                out = rule.regex.sub(_card_sub, out)
            else:
                out, n = rule.regex.subn(rule.replacement, out)
                total_hits += n
        return out, total_hits

    def redact_message(self, msg: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Return a redacted copy of an enriched message dict and count of redactions applied."""
        self.reload()
        if not self._compiled_redactions:
            return msg, 0

        mc = dict(msg)
        hits = 0

        if mc.get("body"):
            mc["body"], n = self.redact_text(mc["body"])
            hits += n

        if mc.get("sender"):
            mc["sender"], n = self.redact_text(mc["sender"])
            hits += n

        if isinstance(mc.get("quote"), dict):
            q = dict(mc["quote"])
            if q.get("text"):
                q["text"], n = self.redact_text(q["text"])
                hits += n
            if q.get("author"):
                q["author"], n = self.redact_text(q["author"])
                hits += n
            mc["quote"] = q

        if mc.get("attachments"):
            new_atts = []
            for a in mc["attachments"]:
                ac = dict(a)
                if ac.get("caption"):
                    ac["caption"], n = self.redact_text(ac["caption"])
                    hits += n
                if ac.get("fileName"):
                    ac["fileName"], n = self.redact_text(ac["fileName"])
                    hits += n
                new_atts.append(ac)
            mc["attachments"] = new_atts

        if hits > 0 and self.block_media_on_redacted:
            blocked_atts = []
            for a in mc.get("attachments", []):
                ac = dict(a)
                ac["availableLocally"] = False
                ac["blockedByRedaction"] = True
                ac.pop("_raw", None)
                blocked_atts.append(ac)
            mc["attachments"] = blocked_atts

        if hits > 0:
            mc["redactionsApplied"] = hits
        return mc, hits
