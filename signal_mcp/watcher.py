"""Signal Watch & Trigger Engine.

Allows declarative automation rules ("when I get a new Signal message from X or saying Y,
reply / export / launch an Antigravity task / run a CLI command such as Codex").

Enforces PrivacyPolicy strictly:
- Ignored conversations, senders, and keyword/regex-blocked messages are NEVER seen or acted on.
- All message text passed to templates, prompts, replies, and env vars is redacted first.
- Outgoing messages are ignored by default (`includeOutgoing=False`) to prevent reply loops.
- Tracks a persistent timestamp cursor + processed message IDs so messages never fire twice.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .desktop_db import SignalDesktopDB, format_timestamp, strip_internal_fields
from .exporter import export_conversation
from .policy import DEFAULT_STATE_DIR, PrivacyPolicy
from .sender import SignalSender

DEFAULT_RULES_PATH = DEFAULT_STATE_DIR / "watch_rules.json"
DEFAULT_WATCH_STATE_PATH = DEFAULT_STATE_DIR / "watch_state.json"
DEFAULT_WATCH_ATTACHMENTS_DIR = DEFAULT_STATE_DIR / "watch_attachments"

VALID_ACTION_TYPES = ("reply", "export", "antigravity_task", "command")


class _SafeDict(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _render_template(template: str, ctx: dict[str, Any]) -> str:
    safe = _SafeDict({k: ("" if v is None else str(v)) for k, v in ctx.items()})
    return template.format_map(safe)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class WatchEngine:
    """Manages watch rules, persistent cursor state, rule evaluation, and background polling."""

    def __init__(
        self,
        db: SignalDesktopDB,
        sender: SignalSender,
        policy: PrivacyPolicy | None = None,
        rules_path: str | Path | None = None,
        state_path: str | Path | None = None,
        attachments_dir: str | Path | None = None,
    ):
        self.db = db
        self.sender = sender
        self.policy = policy or db.policy
        self.rules_path = Path(rules_path) if rules_path else DEFAULT_RULES_PATH
        self.state_path = Path(state_path) if state_path else DEFAULT_WATCH_STATE_PATH
        self.attachments_dir = Path(attachments_dir) if attachments_dir else DEFAULT_WATCH_ATTACHMENTS_DIR

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._poll_interval: float = 3.0
        self._started_at: str | None = None
        self._last_poll_at: str | None = None
        self._last_error: str | None = None
        self._polls_completed: int = 0

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_rules(self) -> list[dict[str, Any]]:
        if not self.rules_path.exists():
            return []
        try:
            data = json.loads(self.rules_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("rules"), list):
                return data["rules"]
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def _save_rules(self, rules: list[dict[str, Any]]) -> None:
        self.rules_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "updatedAt": _now_iso(), "rules": rules}
        tmp = self.rules_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.rules_path)

    def _load_state(self) -> dict[str, Any]:
        default = {
            "version": 1,
            "cursorMs": None,
            "processedIds": [],
            "ruleLastFired": {},
            "recentEvents": [],
        }
        if not self.state_path.exists():
            return default
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                default.update(raw)
        except Exception:
            pass
        return default

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        # Cap history lists cleanly
        if len(state.get("processedIds", [])) > 2000:
            state["processedIds"] = state["processedIds"][-2000:]
        if len(state.get("recentEvents", [])) > 100:
            state["recentEvents"] = state["recentEvents"][-100:]
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    # ------------------------------------------------------------------
    # Rule CRUD
    # ------------------------------------------------------------------

    def list_rules(self) -> list[dict[str, Any]]:
        return self._load_rules()

    def add_rule(
        self,
        name: str,
        actions: list[dict[str, Any]],
        *,
        conversation: str | None = None,
        sender: str | None = None,
        contains: str | None = None,
        regex: str | None = None,
        has_media: bool = False,
        include_outgoing: bool = False,
        cooldown_seconds: int = 0,
        enabled: bool = True,
    ) -> dict[str, Any]:
        if not name or not name.strip():
            raise ValueError("Rule 'name' cannot be empty.")
        if not actions or not isinstance(actions, list):
            raise ValueError("Rule must include at least one action.")

        # Validate regex if provided
        if regex:
            re.compile(regex, re.IGNORECASE)

        # Refuse to create a rule targeting an ignored conversation or sender
        if conversation and self.policy.is_conversation_ignored({"displayName": conversation, "name": conversation, "id": conversation}):
            raise PermissionError(
                f"Cannot create watch rule for '{conversation}': it is blocked by the privacy ignore list."
            )
        if sender and self.policy.is_sender_ignored([sender]):
            raise PermissionError(
                f"Cannot create watch rule for sender '{sender}': they are blocked by the privacy ignore list."
            )

        # Validate actions
        clean_actions: list[dict[str, Any]] = []
        for act in actions:
            if not isinstance(act, dict):
                raise ValueError("Each action must be an object with a 'type' field.")
            atype = str(act.get("type", "")).strip().lower()
            if atype not in VALID_ACTION_TYPES:
                raise ValueError(
                    f"Unsupported action type '{atype}'. Valid types: {', '.join(VALID_ACTION_TYPES)}"
                )
            if atype == "reply" and not act.get("message") and not act.get("attachments"):
                raise ValueError("Action 'reply' requires 'message' or 'attachments'.")
            if atype == "antigravity_task" and not act.get("prompt"):
                raise ValueError("Action 'antigravity_task' requires 'prompt'.")
            if atype == "command" and not act.get("command"):
                raise ValueError("Action 'command' requires 'command'.")
            ac = dict(act)
            ac["type"] = atype
            clean_actions.append(ac)

        rule = {
            "id": f"rule-{uuid.uuid4().hex[:8]}",
            "name": name.strip(),
            "enabled": bool(enabled),
            "createdAt": _now_iso(),
            "match": {
                "conversation": conversation.strip() if conversation else None,
                "sender": sender.strip() if sender else None,
                "contains": contains if contains else None,
                "regex": regex if regex else None,
                "hasMedia": bool(has_media),
                "includeOutgoing": bool(include_outgoing),
            },
            "cooldownSeconds": max(0, int(cooldown_seconds)),
            "actions": clean_actions,
        }

        with self._lock:
            rules = self._load_rules()
            rules.append(rule)
            self._save_rules(rules)
            # Initialize cursor to "now" if no cursor exists yet, so old history doesn't flood-trigger
            state = self._load_state()
            if state.get("cursorMs") is None:
                state["cursorMs"] = int(time.time() * 1000)
                self._save_state(state)
        return rule

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> dict[str, Any]:
        with self._lock:
            rules = self._load_rules()
            for r in rules:
                if r.get("id") == rule_id or r.get("name", "").lower() == rule_id.lower():
                    r["enabled"] = bool(enabled)
                    self._save_rules(rules)
                    return r
        raise LookupError(f"Watch rule '{rule_id}' not found.")

    def delete_rule(self, rule_id: str) -> dict[str, Any]:
        with self._lock:
            rules = self._load_rules()
            kept = []
            removed = None
            for r in rules:
                if removed is None and (r.get("id") == rule_id or r.get("name", "").lower() == rule_id.lower()):
                    removed = r
                else:
                    kept.append(r)
            if removed is None:
                raise LookupError(f"Watch rule '{rule_id}' not found.")
            self._save_rules(kept)
            return {"deleted": True, "rule": removed}

    def reset_cursor(self, since: str | int | None = None) -> dict[str, Any]:
        """Set the watcher cursor to 'now' (if since is None) or a specific timestamp."""
        from .desktop_db import parse_timestamp_filter

        ts_ms = parse_timestamp_filter(since) if since is not None else int(time.time() * 1000)
        with self._lock:
            state = self._load_state()
            state["cursorMs"] = ts_ms
            state["processedIds"] = []
            self._save_state(state)
        return {"cursorMs": ts_ms, "cursor": format_timestamp(ts_ms)}

    # ------------------------------------------------------------------
    # Message polling & matching
    # ------------------------------------------------------------------

    def check_new_messages(
        self,
        conversation: str | None = None,
        *,
        advance_cursor: bool = True,
        limit: int = 50,
        include_outgoing: bool = False,
    ) -> dict[str, Any]:
        """Return only brand-new (non-ignored, redacted) messages since the saved cursor."""
        with self._lock:
            state = self._load_state()
            cursor_ms = state.get("cursorMs")
            processed = set(state.get("processedIds", []))

            if cursor_ms is None:
                now_ms = int(time.time() * 1000)
                if advance_cursor:
                    state["cursorMs"] = now_ms
                    self._save_state(state)
                return {
                    "initialized": True,
                    "cursorMs": now_ms,
                    "cursor": format_timestamp(now_ms),
                    "count": 0,
                    "messages": [],
                }

            try:
                raw_msgs = self.db.get_recent_messages_since(
                    since_ms=cursor_ms,
                    conversation=conversation,
                    limit=limit,
                    include_outgoing=include_outgoing,
                )
            except FileNotFoundError:
                try:
                    cli_res = self.sender.receive_cli_messages(include_outgoing=include_outgoing)
                except Exception:
                    raise
                conv_q = conversation.strip().lower() if conversation else None
                raw_msgs = [
                    m
                    for m in cli_res.get("messages", [])
                    if (m.get("timestampMs") or 0) > cursor_ms
                    and (
                        not conv_q
                        or conv_q in (m.get("conversationName") or "").lower()
                        or conv_q == str(m.get("conversationId") or "").lower()
                        or conv_q == str(m.get("conversationE164") or "").lower()
                    )
                ]
            new_msgs = [m for m in raw_msgs if m["id"] not in processed]

            if advance_cursor and new_msgs:
                max_ts = max(
                    [cursor_ms] + [m["timestampMs"] for m in new_msgs if m.get("timestampMs")]
                )
                state["cursorMs"] = max_ts
                state["processedIds"].extend(m["id"] for m in new_msgs)
                self._save_state(state)

            return {
                "initialized": False,
                "cursorMs": state.get("cursorMs"),
                "cursor": format_timestamp(state.get("cursorMs")),
                "count": len(new_msgs),
                "messages": strip_internal_fields(new_msgs),
            }

    @staticmethod
    def _rule_matches(rule: dict[str, Any], msg: dict[str, Any]) -> bool:
        m = rule.get("match") or {}
        if not m.get("includeOutgoing", False) and msg.get("type") == "outgoing":
            return False

        conv_filter = m.get("conversation")
        if conv_filter:
            cf = conv_filter.lower()
            conv_cands = [
                msg.get("conversationName"),
                msg.get("conversationId"),
                msg.get("conversationGroupId"),
                msg.get("conversationE164"),
            ]
            if not any(c and (cf == str(c).lower() or cf in str(c).lower()) for c in conv_cands):
                return False

        sender_filter = m.get("sender")
        if sender_filter:
            sf = sender_filter.lower()
            sender_cands = [
                msg.get("sender"),
                msg.get("senderId"),
                msg.get("senderE164"),
            ]
            if not any(c and (sf == str(c).lower() or sf in str(c).lower()) for c in sender_cands):
                return False

        if m.get("hasMedia") and not msg.get("attachments"):
            return False

        body_text = msg.get("body") or ""
        att_text = " ".join(
            f"{a.get('caption') or ''} {a.get('fileName') or ''}" for a in msg.get("attachments", [])
        )
        searchable = f"{body_text}\n{att_text}".strip()

        contains = m.get("contains")
        if contains and contains.lower() not in searchable.lower():
            return False

        regex = m.get("regex")
        if regex and not re.search(regex, searchable, re.IGNORECASE):
            return False

        return True

    def _extract_message_attachments(self, msg: dict[str, Any]) -> list[str]:
        paths: list[str] = []
        atts = msg.get("attachments") or []
        if not atts:
            return paths
        msg_dir = self.attachments_dir / msg["id"][-12:]
        for a in atts:
            if not a.get("availableLocally") or a.get("blockedByRedaction"):
                continue
            try:
                res = self.db.extract_attachment(
                    message_id=msg["id"],
                    attachment_index=a["index"],
                    output_path=msg_dir,
                )
                paths.append(res["outputPath"])
            except Exception:
                continue
        return paths

    def _execute_action(
        self,
        action: dict[str, Any],
        msg: dict[str, Any],
        attachment_paths: list[str],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        atype = action["type"]
        ctx = {
            "id": msg.get("id", ""),
            "conversation": msg.get("conversationName", ""),
            "conversation_id": msg.get("conversationId", ""),
            "sender": msg.get("sender", ""),
            "sender_id": msg.get("senderId", ""),
            "body": msg.get("body", ""),
            "timestamp": msg.get("timestamp", ""),
            "attachment_count": len(msg.get("attachments", [])),
            "attachment_paths": ", ".join(attachment_paths),
        }

        if atype == "reply":
            reply_text = _render_template(action.get("message", ""), ctx)
            target = action.get("recipient") or msg.get("conversationGroupId") or msg.get("conversationE164") or msg.get("conversationId")
            res = self.sender.send_message(
                recipient=str(target),
                message=reply_text,
                attachments=action.get("attachments"),
                dry_run=dry_run,
            )
            return {"type": "reply", "ok": True, "result": res}

        if atype == "export":
            conv_target = action.get("conversation") or msg.get("conversationId")
            if dry_run:
                return {
                    "type": "export",
                    "ok": True,
                    "dryRun": True,
                    "conversation": conv_target,
                    "outputDir": action.get("outputDir"),
                }
            res = export_conversation(
                db=self.db,
                conversation=str(conv_target),
                output_dir=action.get("outputDir"),
                media_only=bool(action.get("mediaOnly", False)),
                skip_existing=True,
            )
            return {"type": "export", "ok": True, "result": res}

        if atype == "antigravity_task":
            prompt = _render_template(action["prompt"], ctx)
            title = _render_template(action.get("title") or "Signal: {conversation}", ctx)
            model = action.get("model") or "flash"
            tags = list(action.get("tags") or ["signal-watch"])
            if dry_run:
                return {
                    "type": "antigravity_task",
                    "ok": True,
                    "dryRun": True,
                    "title": title,
                    "model": model,
                    "prompt": prompt,
                }
            return self._trigger_antigravity_conversation(
                title=title,
                prompt=prompt,
                model=model,
                tags=tags,
                project_id=action.get("projectId") or os.environ.get("ANTIGRAVITY_PROJECT_ID"),
            )

        if atype == "command":
            cmd_str = _render_template(action["command"], ctx)
            timeout = int(action.get("timeoutSeconds") or 60)
            if dry_run:
                return {"type": "command", "ok": True, "dryRun": True, "command": cmd_str}
            env = dict(os.environ)
            env.update(
                {
                    "SIGNAL_MESSAGE_ID": str(msg.get("id", "")),
                    "SIGNAL_CONVERSATION": str(msg.get("conversationName", "")),
                    "SIGNAL_CONVERSATION_ID": str(msg.get("conversationId", "")),
                    "SIGNAL_SENDER": str(msg.get("sender", "")),
                    "SIGNAL_BODY": str(msg.get("body", "")),
                    "SIGNAL_TIMESTAMP": str(msg.get("timestamp", "")),
                    "SIGNAL_ATTACHMENT_PATHS": json.dumps(attachment_paths),
                }
            )
            proc = subprocess.run(
                cmd_str,
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=timeout,
            )
            return {
                "type": "command",
                "ok": proc.returncode == 0,
                "returnCode": proc.returncode,
                "stdout": proc.stdout[-2000:],
                "stderr": proc.stderr[-2000:],
            }

        raise ValueError(f"Unknown action type: {atype}")

    @staticmethod
    def _trigger_antigravity_conversation(
        *,
        title: str,
        prompt: str,
        model: str = "flash",
        tags: list[str] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
        csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
        if not addr or not csrf:
            return {
                "type": "antigravity_task",
                "ok": False,
                "error": (
                    "ANTIGRAVITY_LS_ADDRESS / ANTIGRAVITY_CSRF_TOKEN not set in watcher environment. "
                    "Start the watcher inside Antigravity or use a 'command' action."
                ),
            }

        body: dict[str, Any] = {
            "title": title,
            "model": model,
            "tags": tags or ["signal-watch"],
            "prompt": [{"text": prompt}],
        }
        if project_id:
            body["projectId"] = project_id

        req = urllib.request.Request(
            f"http://{addr}/product.v1.ConversationService/CreateConversation",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": csrf,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                parsed = json.loads(resp.read().decode("utf-8"))
                conv_id = (parsed.get("conversation") or {}).get("id")
                return {
                    "type": "antigravity_task",
                    "ok": True,
                    "conversationId": conv_id,
                    "title": title,
                }
        except urllib.error.URLError as exc:
            return {"type": "antigravity_task", "ok": False, "error": str(exc)}

    def run_once(self, *, dry_run: bool = False, limit: int = 100) -> dict[str, Any]:
        """Evaluate all enabled watch rules once against brand-new messages since the saved cursor."""
        with self._lock:
            rules = [r for r in self._load_rules() if r.get("enabled", True)]
            state = self._load_state()
            cursor_ms = state.get("cursorMs")
            processed = set(state.get("processedIds", []))
            rule_last_fired: dict[str, float] = dict(state.get("ruleLastFired", {}))

            if cursor_ms is None:
                now_ms = int(time.time() * 1000)
                if not dry_run:
                    state["cursorMs"] = now_ms
                    self._save_state(state)
                return {
                    "initialized": True,
                    "cursorMs": now_ms,
                    "checkedMessages": 0,
                    "triggeredEvents": [],
                }

            need_outgoing = any(bool((r.get("match") or {}).get("includeOutgoing")) for r in rules)
            raw_msgs = self.db.get_recent_messages_since(
                since_ms=cursor_ms,
                limit=limit,
                include_outgoing=need_outgoing,
            )
            new_msgs = [m for m in raw_msgs if m["id"] not in processed]

            events: list[dict[str, Any]] = []
            now_sec = time.time()

            for msg in new_msgs:
                att_paths_cache: list[str] | None = None
                for rule in rules:
                    if not self._rule_matches(rule, msg):
                        continue

                    cooldown = int(rule.get("cooldownSeconds") or 0)
                    last_t = float(rule_last_fired.get(rule["id"], 0.0))
                    if cooldown > 0 and (now_sec - last_t) < cooldown:
                        continue

                    needs_att_extract = any(
                        a.get("type") in ("antigravity_task", "command") for a in rule.get("actions", [])
                    )
                    if needs_att_extract and att_paths_cache is None and not dry_run:
                        att_paths_cache = self._extract_message_attachments(msg)

                    action_results = []
                    for act in rule.get("actions", []):
                        try:
                            ar = self._execute_action(
                                act,
                                msg,
                                att_paths_cache or [],
                                dry_run=dry_run,
                            )
                        except Exception as exc:
                            ar = {"type": act.get("type"), "ok": False, "error": str(exc)}
                        action_results.append(ar)

                    event = {
                        "timestamp": _now_iso(),
                        "ruleId": rule["id"],
                        "ruleName": rule["name"],
                        "messageId": msg["id"],
                        "conversation": msg.get("conversationName"),
                        "sender": msg.get("sender"),
                        "dryRun": dry_run,
                        "actions": action_results,
                    }
                    events.append(event)
                    if not dry_run:
                        rule_last_fired[rule["id"]] = now_sec
                        state["recentEvents"].append(event)

            if not dry_run and new_msgs:
                max_ts = max(
                    [cursor_ms] + [m["timestampMs"] for m in new_msgs if m.get("timestampMs")]
                )
                state["cursorMs"] = max_ts
                state["processedIds"].extend(m["id"] for m in new_msgs)
                state["ruleLastFired"] = rule_last_fired
                self._save_state(state)

            self._last_poll_at = _now_iso()
            self._polls_completed += 1

            return {
                "initialized": False,
                "dryRun": dry_run,
                "cursorMs": state.get("cursorMs"),
                "cursor": format_timestamp(state.get("cursorMs")),
                "activeRuleCount": len(rules),
                "checkedMessages": len(new_msgs),
                "triggeredEvents": events,
            }

    # ------------------------------------------------------------------
    # Background watcher thread
    # ------------------------------------------------------------------

    def start_background(self, poll_interval: float = 3.0) -> dict[str, Any]:
        poll_interval = max(1.0, float(poll_interval))
        if self._thread is not None and self._thread.is_alive():
            return {"alreadyRunning": True, **self.get_status()}

        # Ensure cursor is initialized before starting loop
        with self._lock:
            state = self._load_state()
            if state.get("cursorMs") is None:
                state["cursorMs"] = int(time.time() * 1000)
                self._save_state(state)

        self._poll_interval = poll_interval
        self._stop_event.clear()
        self._started_at = _now_iso()
        self._last_error = None

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.run_once(dry_run=False)
                except Exception as exc:
                    self._last_error = str(exc)
                self._stop_event.wait(self._poll_interval)

        self._thread = threading.Thread(target=_loop, name="signal-watcher", daemon=True)
        self._thread.start()
        return {"started": True, **self.get_status()}

    def stop_background(self) -> dict[str, Any]:
        if self._thread is None or not self._thread.is_alive():
            return {"stopped": True, "wasRunning": False}
        self._stop_event.set()
        self._thread.join(timeout=5.0)
        return {"stopped": True, "wasRunning": True, **self.get_status()}

    def get_status(self) -> dict[str, Any]:
        state = self._load_state()
        rules = self._load_rules()
        return {
            "running": bool(self._thread is not None and self._thread.is_alive()),
            "pollIntervalSeconds": self._poll_interval,
            "startedAt": self._started_at,
            "lastPollAt": self._last_poll_at,
            "pollsCompleted": self._polls_completed,
            "lastError": self._last_error,
            "cursorMs": state.get("cursorMs"),
            "cursor": format_timestamp(state.get("cursorMs")),
            "totalRules": len(rules),
            "enabledRules": sum(1 for r in rules if r.get("enabled", True)),
            "recentEvents": state.get("recentEvents", [])[-10:],
            "rulesPath": str(self.rules_path),
            "statePath": str(self.state_path),
        }
