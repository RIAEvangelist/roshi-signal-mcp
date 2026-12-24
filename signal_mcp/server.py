"""Roshi's Signal MCP — Antigravity / MCP 2.x Server for Signal Desktop.

Capabilities:
- Read, search, and export Signal Desktop chats & decrypted media (live, read-only)
- Strict privacy policy enforcement: ignore list (conversations, senders, keywords, regexes)
  and text/metadata redaction rules (built-in presets + custom terms/regexes) with optional CLI lock
- Watch & trigger automation rules (match incoming Signal messages -> reply, export,
  spawn Antigravity tasks, or run CLI commands like Codex)
- Send Signal messages & attachments via linked signal-cli
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .accounts import SignalAccountStore
from .companion import ensure_signal_desktop_running
from .desktop_app import open_dashboard_window
from .desktop_db import SignalDesktopDB, strip_internal_fields
from .exporter import export_conversation as run_export
from .exporter import resume_export as run_resume_export
from .hosting import get_hosting_manager
from .policy import PrivacyPolicy
from .sender import SignalSender
from .watcher import WatchEngine

policy = PrivacyPolicy()
account_store = SignalAccountStore()
db = SignalDesktopDB(policy=policy)
sender = SignalSender(desktop_db=db, account_store=account_store)
watcher = WatchEngine(db=db, sender=sender, policy=policy)
_db_cache: dict[Path, SignalDesktopDB] = {}


def _get_db(account: str | None = None) -> SignalDesktopDB:
    """Resolve the SignalDesktopDB instance for an optional account alias, phone, or label."""
    resolved_dir = account_store.resolve_desktop_dir(account)
    if resolved_dir is None:
        return db
    norm = resolved_dir.resolve()
    if norm == db.signal_dir.resolve():
        return db
    cached = _db_cache.get(norm)
    if cached is None:
        cached = SignalDesktopDB(signal_dir=resolved_dir, policy=policy)
        _db_cache[norm] = cached
    return cached

mcp = MCPServer(
    name="roshi-signal-mcp",
    instructions=(
        "Read, search, and export Signal Desktop conversations and decrypted media attachments "
        "(live, read-only), manage multiple Signal Desktop profiles and signal-cli accounts with "
        "aliases/labels, enforce ignore lists and text redaction policies, watch for incoming "
        "Signal messages with trigger rules, and send Signal messages/media via linked signal-cli."
    ),
)


# ----------------------------------------------------------------------
# Multi-Account Registry (Profiles, Labels & Defaults)
# ----------------------------------------------------------------------


@mcp.tool(
    title="List Signal Accounts",
    description=(
        "List all registered Signal account profiles (aliases, signal-cli phone numbers, "
        "custom Signal Desktop profile directories, custom labels, and default selection), "
        "cross-referenced with linked signal-cli accounts when signal-cli is installed."
    ),
    annotations=ToolAnnotations(
        title="List Signal Accounts",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def list_accounts() -> dict[str, Any]:
    """Return registered Signal account profiles, active env selection, and linked signal-cli accounts."""
    discovered: list[str] | None = None
    try:
        discovered = sender.list_accounts()
    except Exception:
        discovered = None
    return account_store.list_accounts(discovered_cli_accounts=discovered)


@mcp.tool(
    title="Manage Signal Accounts",
    description=(
        "Register, label, switch default, or remove Signal account profiles (supporting multiple "
        "signal-cli linked phone numbers and multiple local Signal Desktop profile directories). "
        "Stores non-secret metadata only (~/.roshi-signal-mcp/accounts.json); never stores DB keys."
    ),
    annotations=ToolAnnotations(
        title="Manage Signal Accounts",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def manage_accounts(
    action: str = "list",
    account: str | None = None,
    phone: str | None = None,
    signal_desktop_dir: str | None = None,
    label: str | None = None,
    notes: str | None = None,
    make_default: bool = False,
) -> dict[str, Any]:
    """Manage named Signal account profiles, labels, and default selection.

    Args:
        action: One of 'list', 'add', 'set_default', 'add_label', 'remove_label', 'remove'.
        account: Profile alias (for 'add') or alias/phone/label selector (for other actions).
        phone: Optional E.164 phone number (+1...) for signal-cli sending/syncing.
        signal_desktop_dir: Optional custom Signal Desktop profile directory path.
        label: Optional custom label (e.g. 'work', 'personal') for 'add', 'add_label', or 'remove_label'.
        notes: Optional human-readable notes for 'add'.
        make_default: If True on 'add', set this account as the default account.
    """
    act = action.strip().lower()
    if act == "list":
        return list_accounts()
    if act == "add":
        if not account or not account.strip():
            raise ValueError("Provide 'account' (profile alias) for action='add'.")
        prof = account_store.upsert_account(
            alias=account,
            phone=phone,
            signal_desktop_dir=signal_desktop_dir,
            labels=[label] if label else None,
            notes=notes,
            make_default=make_default,
        )
        return {
            "action": "add",
            "account": prof.to_dict(),
            "default_account": account_store.default_account,
        }
    if act == "set_default":
        if not account or not account.strip():
            raise ValueError("Provide 'account' (alias, phone, or label) for action='set_default'.")
        prof = account_store.set_default_account(account)
        return {
            "action": "set_default",
            "account": prof.to_dict(),
            "default_account": account_store.default_account,
        }
    if act == "add_label":
        if not account or not account.strip() or not label or not label.strip():
            raise ValueError("Provide both 'account' and 'label' for action='add_label'.")
        prof = account_store.add_label(account, label)
        return {
            "action": "add_label",
            "account": prof.to_dict(),
            "default_account": account_store.default_account,
        }
    if act == "remove_label":
        if not account or not account.strip() or not label or not label.strip():
            raise ValueError("Provide both 'account' and 'label' for action='remove_label'.")
        prof = account_store.remove_label(account, label)
        return {
            "action": "remove_label",
            "account": prof.to_dict(),
            "default_account": account_store.default_account,
        }
    if act == "remove":
        if not account or not account.strip():
            raise ValueError("Provide 'account' (alias, phone, or label) for action='remove'.")
        res = account_store.remove_account(account)
        return {"action": "remove", **res}
    raise ValueError(
        "Invalid action. Use 'list', 'add', 'set_default', 'add_label', 'remove_label', or 'remove'."
    )


# ----------------------------------------------------------------------
# Reading, Searching & Exporting
# ----------------------------------------------------------------------


@mcp.tool(
    title="List Signal Conversations",
    description=(
        "List non-ignored Signal Desktop conversations (chats and groups) ordered by most recent "
        "activity, including message counts and local attachment counts."
    ),
    annotations=ToolAnnotations(
        title="List Signal Conversations",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def list_conversations(
    search: str | None = None,
    conv_type: str | None = None,
    limit: int = 50,
    account: str | None = None,
) -> list[dict[str, Any]]:
    """List conversations from Signal Desktop (automatically omits ignored conversations).

    Args:
        search: Optional case-insensitive filter matched against chat name, phone number, or ID.
        conv_type: Optional filter: 'group' or 'private'.
        limit: Max conversations to return (default 50).
        account: Optional account alias, phone, or label to select a Signal Desktop profile.
    """
    return _get_db(account).list_conversations(search=search, conv_type=conv_type, limit=limit)


@mcp.tool(
    title="Get Signal Messages",
    description=(
        "Fetch messages from a Signal Desktop conversation (matched by name, ID, groupId, or phone). "
        "Enforces ignore list and text/metadata redaction rules automatically."
    ),
    annotations=ToolAnnotations(
        title="Get Signal Messages",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def get_messages(
    conversation: str,
    limit: int = 50,
    since: str | None = None,
    until: str | None = None,
    has_media: bool = False,
    search: str | None = None,
    ascending: bool = False,
    account: str | None = None,
) -> dict[str, Any]:
    """Read messages from a conversation.

    Args:
        conversation: Conversation name (e.g. 'Family Chat'), ID, groupId, or E.164 phone.
        limit: Max messages to return (default 50).
        since: Optional start filter (ISO date '2026-06-01', relative '30d', or epoch ms).
        until: Optional end filter (ISO date or epoch ms).
        has_media: If True, only return messages that have media/file attachments.
        search: Optional case-insensitive substring filter on message body/captions/filenames.
        ascending: If True, oldest-first; otherwise newest-first (default False).
        account: Optional account alias, phone, or label to select a Signal Desktop profile.
    """
    result = _get_db(account).get_messages(
        conversation=conversation,
        limit=limit,
        since=since,
        until=until,
        has_media=has_media,
        search=search,
        ascending=ascending,
    )
    result["messages"] = strip_internal_fields(result["messages"])
    return result


@mcp.tool(
    title="Search Signal Messages",
    description=(
        "Search non-ignored Signal Desktop messages directly in the database (faster and cleaner than "
        "exporting first). Supports date ranges (since/until inclusive), sender filter, media filter, "
        "regex matching, pagination, and surrounding context messages (±N), with automatic redaction."
    ),
    annotations=ToolAnnotations(
        title="Search Signal Messages",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def search_messages(
    query: str = "",
    conversation: str | None = None,
    limit: int = 50,
    since: str | None = None,
    until: str | None = None,
    sender: str | None = None,
    has_media: bool = False,
    regex: bool = False,
    context_messages: int = 0,
    offset: int = 0,
    account: str | None = None,
) -> list[dict[str, Any]]:
    """Search message text, captions, and attachment filenames with rich filters.

    Args:
        query: Case-insensitive substring or regex pattern (can be empty when filtering by date/sender/media).
        conversation: Optional conversation name/ID to restrict search.
        limit: Max matching messages (default 50).
        since: Optional inclusive start date/time ('2026-06-01', '30d', or epoch ms).
        until: Optional inclusive end date/time ('2026-06-30' includes all of June 30).
        sender: Optional sender name, phone number, or 'me'.
        has_media: If True, only match messages that contain attachments.
        regex: If True, treat query as a regular expression.
        context_messages: Number of surrounding messages before & after each hit (0-10, default 0).
        offset: Pagination offset (default 0).
        account: Optional account alias, phone, or label to select a Signal Desktop profile.
    """
    return _get_db(account).search_messages(
        query=query,
        conversation=conversation,
        limit=limit,
        since=since,
        until=until,
        sender=sender,
        has_media=has_media,
        regex=regex,
        context_messages=context_messages,
        offset=offset,
    )


@mcp.tool(
    title="Export Signal Conversation",
    description=(
        "Export a Signal Desktop conversation and decrypt all local media attachments (images, PDFs, "
        "videos, documents) into a folder with JSON, Markdown, and a searchable HTML gallery. "
        "Strictly enforces ignore lists and text/metadata redaction rules."
    ),
    annotations=ToolAnnotations(
        title="Export Signal Conversation",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def export_conversation(
    conversation: str,
    output_dir: str | None = None,
    since: str | None = None,
    until: str | None = None,
    include_media: bool = True,
    media_only: bool = False,
    formats: list[str] | None = None,
    skip_existing: bool = True,
    account: str | None = None,
) -> dict[str, Any]:
    """Export messages and decrypted media for a conversation.

    Args:
        conversation: Conversation name (e.g. 'Family Chat'), ID, groupId, or phone.
        output_dir: Destination folder path (defaults to ~/SignalExports/<chat-name>).
        since: Optional start date/time ('2026-06-01', '30d', or epoch ms).
        until: Optional end date/time.
        include_media: Decrypt and save media files into <output_dir>/media/ (default True).
        media_only: Only export messages that contain attachments (default False).
        formats: Output transcript formats; default ['json', 'markdown', 'html'].
        skip_existing: Skip already-exported media files for fast incremental runs (default True).
        account: Optional account alias, phone, or label to select a Signal Desktop profile.
    """
    return run_export(
        db=_get_db(account),
        conversation=conversation,
        output_dir=output_dir,
        since=since,
        until=until,
        include_media=include_media,
        media_only=media_only,
        formats=formats or ["json", "markdown", "html"],
        skip_existing=skip_existing,
    )


@mcp.tool(
    title="Resume Signal Export",
    description=(
        "Resume an interrupted export, repair deleted or corrupt media files, backfill attachments "
        "that Signal Desktop has newly downloaded since the last run, and pick up any new messages. "
        "Reads conversation and options directly from <output_dir>/manifest.json."
    ),
    annotations=ToolAnnotations(
        title="Resume Signal Export",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def resume_export(
    output_dir: str,
    since: str | None = None,
    until: str | None = None,
    expand_until_to_now: bool = False,
    account: str | None = None,
) -> dict[str, Any]:
    """Resume, repair, or backfill an existing Signal export folder.

    Args:
        output_dir: Path to an existing export folder containing manifest.json.
        since: Optional override for start date filter (defaults to saved manifest option).
        until: Optional override for end date filter (defaults to saved manifest option).
        expand_until_to_now: If True, clear any saved `until` cap so newly arrived messages are included.
        account: Optional account alias, phone, or label to select a Signal Desktop profile.
    """
    return run_resume_export(
        db=_get_db(account),
        output_dir=output_dir,
        since=since,
        until=until,
        expand_until_to_now=expand_until_to_now,
    )


@mcp.tool(
    title="Extract Signal Attachment",
    description=(
        "Decrypt and save a single attachment from a Signal message by message_id so it can be "
        "opened or inspected directly (blocked if conversation/message is ignored)."
    ),
    annotations=ToolAnnotations(
        title="Extract Signal Attachment",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def extract_attachment(
    message_id: str,
    attachment_index: int = 0,
    output_path: str | None = None,
    account: str | None = None,
) -> dict[str, Any]:
    """Decrypt a single message attachment to disk.

    Args:
        message_id: The Signal message ID returned by get_messages or search_messages.
        attachment_index: Zero-based attachment index within the message (default 0).
        output_path: Optional destination file or directory path (defaults to temp folder).
        account: Optional account alias, phone, or label to select a Signal Desktop profile.
    """
    return _get_db(account).extract_attachment(
        message_id=message_id,
        attachment_index=attachment_index,
        output_path=output_path,
    )


# ----------------------------------------------------------------------
# Privacy Policy: Strict Ignore List & Text Redaction
# ----------------------------------------------------------------------


@mcp.tool(
    title="Get Privacy Policy",
    description=(
        "Inspect the active Signal privacy policy: ignore list (blocked conversations, senders, "
        "keywords, regexes), redaction rules & presets, lock state, and policy file path."
    ),
    annotations=ToolAnnotations(
        title="Get Privacy Policy",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def get_privacy_policy() -> dict[str, Any]:
    """Return the active privacy policy configuration and available built-in redaction presets."""
    return policy.get_summary()


@mcp.tool(
    title="Manage Ignore List",
    description=(
        "Add or remove entries from the strict Signal ignore list (things that must NEVER be read, "
        "searched, exported, extracted, watched, or optionally messaged). "
        "If the policy is locked via CLI, entries can still be added but cannot be removed."
    ),
    annotations=ToolAnnotations(
        title="Manage Ignore List",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def manage_ignore_list(
    action: str,
    category: str = "conversations",
    value: str = "",
    block_send_to_ignored: bool | None = None,
) -> dict[str, Any]:
    """Manage the strict ignore list.

    Args:
        action: 'add', 'remove', or 'set_block_send'.
        category: One of 'conversations', 'senders', 'keywords', 'regexes' (for add/remove).
        value: Conversation name/ID/glob, sender name/phone/UUID, keyword, or regex pattern.
        block_send_to_ignored: For action='set_block_send', True to block sending to ignored targets.
    """
    act = action.strip().lower()
    if act == "add":
        return policy.add_ignore(category=category, value=value)
    if act == "remove":
        return policy.remove_ignore(category=category, value=value, allow_when_locked=False)
    if act == "set_block_send":
        if block_send_to_ignored is None:
            raise ValueError("Provide block_send_to_ignored=True/False for action='set_block_send'.")
        return policy.set_block_send_to_ignored(block_send_to_ignored, allow_when_locked=False)
    raise ValueError("Invalid action. Use 'add', 'remove', or 'set_block_send'.")


@mcp.tool(
    title="Manage Redaction Rules",
    description=(
        "Configure Signal text/metadata redaction rules (applies to all reads, searches, exports, "
        "filenames, and watch payloads; note that binary images/PDFs are not OCR-redacted, though "
        "block_media_on_redacted can block media on redacted messages). "
        "When the policy is locked via CLI, rules can be strengthened/added but not weakened."
    ),
    annotations=ToolAnnotations(
        title="Manage Redaction Rules",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def manage_redaction_rules(
    action: str,
    preset: str | None = None,
    term: str | None = None,
    name: str | None = None,
    pattern: str | None = None,
    replacement: str = "[REDACTED]",
    case_sensitive: bool = False,
    whole_word: bool = False,
    enabled: bool | None = None,
) -> dict[str, Any]:
    """Configure redaction presets, literal terms, and custom regexes.

    Args:
        action: One of 'enable_preset', 'disable_preset', 'add_term', 'remove_term',
            'add_regex', 'remove_regex', 'set_enabled', 'set_block_media_on_redacted'.
        preset: Preset name: 'ssn', 'credit_card', 'email', 'phone', 'secrets', 'bank_account', 'ipv4'.
        term: Literal text term to redact (for add_term/remove_term).
        name: Custom regex rule label (for add_regex/remove_regex).
        pattern: Regex pattern (for add_regex).
        replacement: Replacement label (default '[REDACTED]').
        case_sensitive: Match case sensitively (default False).
        whole_word: For add_term, match whole words only (default False).
        enabled: Boolean value for set_enabled or set_block_media_on_redacted.
    """
    act = action.strip().lower()
    if act == "enable_preset":
        if not preset:
            raise ValueError("Provide 'preset' name.")
        return policy.enable_redaction_preset(preset)
    if act == "disable_preset":
        if not preset:
            raise ValueError("Provide 'preset' name.")
        return policy.disable_redaction_preset(preset, allow_when_locked=False)
    if act == "add_term":
        if not term:
            raise ValueError("Provide 'term'.")
        return policy.add_redaction_term(
            term=term,
            replacement=replacement,
            case_sensitive=case_sensitive,
            whole_word=whole_word,
        )
    if act == "remove_term":
        if not term:
            raise ValueError("Provide 'term'.")
        return policy.remove_redaction_term(term, allow_when_locked=False)
    if act == "add_regex":
        if not name or not pattern:
            raise ValueError("Provide both 'name' and 'pattern'.")
        return policy.add_redaction_regex(
            name=name,
            pattern=pattern,
            replacement=replacement,
            case_sensitive=case_sensitive,
        )
    if act == "remove_regex":
        if not name:
            raise ValueError("Provide 'name'.")
        return policy.remove_redaction_regex(name, allow_when_locked=False)
    if act == "set_enabled":
        if enabled is None:
            raise ValueError("Provide enabled=True/False.")
        return policy.set_redaction_enabled(enabled, allow_when_locked=False)
    if act == "set_block_media_on_redacted":
        if enabled is None:
            raise ValueError("Provide enabled=True/False.")
        return policy.set_block_media_on_redacted(enabled, allow_when_locked=False)
    raise ValueError(f"Unknown action '{action}'.")


@mcp.tool(
    title="Test Redaction Rules",
    description="Test sample text against the active redaction rules and ignore keywords without touching Signal.",
    annotations=ToolAnnotations(
        title="Test Redaction Rules",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def test_redaction(sample_text: str) -> dict[str, Any]:
    """Preview how sample text will be redacted or ignored under the current privacy policy."""
    redacted, hits = policy.redact_text(sample_text)
    ignored = policy.is_text_ignored(sample_text)
    return {
        "ignoredByKeywordOrRegex": ignored,
        "redactionsApplied": hits,
        "redactedText": redacted,
    }


# ----------------------------------------------------------------------
# Watch & Trigger Automation Engine
# ----------------------------------------------------------------------


@mcp.tool(
    title="List Watch Rules",
    description="List all configured Signal watch/trigger rules (matchers and actions).",
    annotations=ToolAnnotations(
        title="List Watch Rules",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def list_watch_rules() -> list[dict[str, Any]]:
    """Return all saved watch rules from ~/.roshi-signal-mcp/watch_rules.json."""
    return watcher.list_rules()


@mcp.tool(
    title="Add Watch Rule",
    description=(
        "Create a Signal watch/trigger rule (e.g. 'when I get a message from X or containing Y, "
        "reply / export / launch an Antigravity task / run a CLI command like Codex'). "
        "Supports optional `cadence` registration with roshi-emissary-mcp (https://roshi.emissary.local/) "
        "and `auto_star` on the owning Antigravity conversation. Refuses rules targeting ignored conversations or senders."
    ),
    annotations=ToolAnnotations(
        title="Add Watch Rule",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
def add_watch_rule(
    name: str,
    actions: list[dict[str, Any]],
    conversation: str | None = None,
    sender: str | None = None,
    contains: str | None = None,
    regex: str | None = None,
    has_media: bool = False,
    include_outgoing: bool = False,
    cooldown_seconds: int = 0,
    enabled: bool = True,
    cadence: bool | dict[str, Any] = False,
    auto_star: bool = False,
    conversation_id: str | None = None,
    hot_conversation: bool = False,
) -> dict[str, Any]:
    """Add a new Signal watch rule.

    Args:
        name: Human-readable rule name.
        actions: List of action objects. Supported types:
            - {"type": "reply", "message": "Got it, {sender}!", "attachments": []}
            - {"type": "export", "outputDir": "...", "mediaOnly": false}
            - {"type": "antigravity_task", "title": "...", "prompt": "...", "model": "flash"}
            - {"type": "command", "command": "codex exec ...", "timeoutSeconds": 60}
            Template vars available: {sender}, {conversation}, {body}, {timestamp}, {attachment_paths}.
        conversation: Optional conversation name/ID filter (omit to watch all non-ignored chats).
        sender: Optional sender name, phone (+1...), or 'me'.
        contains: Optional case-insensitive substring filter.
        regex: Optional regex filter.
        has_media: Only trigger if the message has attachments (default False).
        include_outgoing: Allow matching your own sent messages (default False to prevent loops).
        cooldown_seconds: Minimum seconds between triggers for this rule (default 0).
        enabled: Whether the rule is active immediately (default True).
    """
    return watcher.add_rule(
        name=name,
        actions=actions,
        conversation=conversation,
        sender=sender,
        contains=contains,
        regex=regex,
        has_media=has_media,
        include_outgoing=include_outgoing,
        cooldown_seconds=cooldown_seconds,
        enabled=enabled,
        cadence=cadence,
        auto_star=auto_star,
        conversation_id=conversation_id,
        hot_conversation=hot_conversation,
    )


@mcp.tool(
    title="Toggle Watch Rule",
    description="Enable or disable an existing Signal watch rule by ID or name.",
    annotations=ToolAnnotations(
        title="Toggle Watch Rule",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def toggle_watch_rule(rule_id: str, enabled: bool) -> dict[str, Any]:
    """Toggle a watch rule on or off."""
    return watcher.set_rule_enabled(rule_id, enabled)


@mcp.tool(
    title="Delete Watch Rule",
    description="Delete a Signal watch rule by ID or name.",
    annotations=ToolAnnotations(
        title="Delete Watch Rule",
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def delete_watch_rule(rule_id: str) -> dict[str, Any]:
    """Delete a watch rule."""
    return watcher.delete_rule(rule_id)


@mcp.tool(
    title="Check New Messages",
    description=(
        "Return ONLY brand-new (non-ignored, redacted) Signal messages received since the last "
        "check cursor. Ideal for scheduled Antigravity automations or Codex polling."
    ),
    annotations=ToolAnnotations(
        title="Check New Messages",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
def check_new_messages(
    conversation: str | None = None,
    advance_cursor: bool = True,
    limit: int = 50,
    include_outgoing: bool = False,
) -> dict[str, Any]:
    """Fetch messages strictly newer than the persisted watch cursor."""
    return watcher.check_new_messages(
        conversation=conversation,
        advance_cursor=advance_cursor,
        limit=limit,
        include_outgoing=include_outgoing,
    )


@mcp.tool(
    title="Run Watch Rules Once",
    description=(
        "Evaluate all enabled Signal watch rules once against newly arrived messages since the cursor. "
        "Use dry_run=True to preview matches and actions without executing them."
    ),
    annotations=ToolAnnotations(
        title="Run Watch Rules Once",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=True,
    ),
)
def run_watch_rules_once(dry_run: bool = False, limit: int = 100) -> dict[str, Any]:
    """Run one evaluation pass of all enabled watch rules."""
    return watcher.run_once(dry_run=dry_run, limit=limit)


@mcp.tool(
    title="Manage Signal Watcher",
    description=(
        "Start, stop, inspect, delta-probe, or reset the live background Signal watcher inside the MCP server."
    ),
    annotations=ToolAnnotations(
        title="Manage Signal Watcher",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def manage_signal_watcher(
    action: str = "status",
    poll_interval_seconds: float = 3.0,
    since: str | None = None,
    hot_conversations: list[str] | None = None,
    force_all: bool = False,
    advance_cursor: bool = False,
) -> dict[str, Any]:
    """Control the live background Signal watcher.

    Args:
        action: 'status', 'start', 'stop', 'delta_probe', or 'reset_cursor'.
        poll_interval_seconds: Poll interval for 'start' (min 1.0s, default 3.0s).
        since: For 'reset_cursor', ISO date/relative duration ('10m') or omit to set cursor to now.
        hot_conversations: Optional conversation names/IDs pinned during 'delta_probe'.
        force_all: If True, bypass watermark skip cache during 'delta_probe'.
        advance_cursor: If True, advance watch cursor after returning unseen messages in 'delta_probe'.
    """
    act = action.strip().lower()
    if act == "status":
        return watcher.get_status()
    if act == "start":
        return watcher.start_background(poll_interval=poll_interval_seconds)
    if act == "stop":
        return watcher.stop_background()
    if act == "delta_probe":
        return watcher.delta_probe(
            hot_conversations=hot_conversations,
            force_all=force_all,
            advance_cursor=advance_cursor,
        )
    if act == "reset_cursor":
        return watcher.reset_cursor(since=since)
    raise ValueError("Invalid action. Use 'status', 'start', 'stop', 'delta_probe', or 'reset_cursor'.")


# ----------------------------------------------------------------------
# Sending & Device Linking (signal-cli)
# ----------------------------------------------------------------------


@mcp.tool(
    title="Ensure Signal Desktop Running",
    description=(
        "Detect if Signal Desktop is running and auto-start it cleanly in the background/tray "
        "(--start-in-tray, detached) if closed, waiting briefly for SQLite WAL sync. "
        "Note: read/search/export/watch tools already invoke this automatically."
    ),
    annotations=ToolAnnotations(
        title="Ensure Signal Desktop Running",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def ensure_signal_desktop(
    account: str | None = None,
    sync_wait_seconds: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Ensure the Signal Desktop companion app is running for live database reads."""
    target_db = _get_db(account)
    return ensure_signal_desktop_running(
        signal_dir=target_db.signal_dir,
        sync_wait_seconds=sync_wait_seconds,
        force=force,
    )


@mcp.tool(
    title="Signal Send Status",
    description=(
        "Check whether signal-cli is installed and linked to a Signal account so messages can be sent, "
        "plus live Signal Desktop companion process status."
    ),
    annotations=ToolAnnotations(
        title="Signal Send Status",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def signal_send_status() -> dict[str, Any]:
    """Return signal-cli installation status, linked accounts, active linking info, and Signal Desktop status."""
    return sender.get_status()


@mcp.tool(
    title="Link Signal Device",
    description=(
        "Start linking signal-cli as a Signal linked device (just like Signal Desktop). "
        "Returns a linking URI and saves a scannable QR code PNG and browser-ready HTML page "
        "for the user to scan in Signal -> Settings -> Linked Devices -> Link New Device."
    ),
    annotations=ToolAnnotations(
        title="Link Signal Device",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=True,
    ),
)
def link_signal_device(
    device_name: str = "Roshi-Signal-MCP",
    qr_output_path: str | None = None,
    open_browser: bool = False,
) -> dict[str, Any]:
    """Generate a Signal linked-device QR code (PNG + HTML) and wait in the background for phone scan.

    Args:
        device_name: Name shown in Signal's Linked Devices list.
        qr_output_path: Optional path to save the QR code PNG (HTML is saved alongside it).
        open_browser: If True, open the generated QR HTML page in the default browser.
    """
    return sender.start_linking(
        device_name=device_name,
        qr_output_path=qr_output_path,
        open_browser=open_browser,
    )


@mcp.tool(
    title="Receive Headless Signal CLI Messages",
    description=(
        "Receive and return pending Signal messages directly via `signal-cli -o json receive` "
        "(enforcing ignore lists and redaction rules, and caching to cli_inbox.jsonl). "
        "Useful as a headless fallback when Signal Desktop is unavailable."
    ),
    annotations=ToolAnnotations(
        title="Receive Headless Signal CLI Messages",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=True,
    ),
)
def receive_signal_cli_messages(
    account: str | None = None,
    receive_timeout: int = 3,
    include_outgoing: bool = False,
) -> dict[str, Any]:
    """Fetch pending incoming messages via signal-cli headless receive."""
    return sender.receive_cli_messages(
        account=account,
        receive_timeout=receive_timeout,
        include_outgoing=include_outgoing,
    )


@mcp.tool(
    title="Sync Signal Account",
    description=(
        "Sync contacts and groups from your primary Signal phone to signal-cli after linking."
    ),
    annotations=ToolAnnotations(
        title="Sync Signal Account",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
def sync_signal_account(account: str | None = None, receive_timeout: int = 3) -> dict[str, Any]:
    """Run sendSyncRequest + receive on signal-cli to populate group and contact metadata.

    Args:
        account: Optional account alias, custom label, or E.164 phone number (+1...).
            Defaults to SIGNAL_ACCOUNT/ROSHI_ACCOUNT/AGY_ACCOUNT, registered default account, or first linked number.
        receive_timeout: Seconds to listen for sync messages (default 3).
    """
    return sender.sync_account(account=account, receive_timeout=receive_timeout)


@mcp.tool(
    title="Send Signal Message",
    description=(
        "Send a Signal text message and/or file attachments to a person or group via linked signal-cli. "
        "Recipient can be a conversation name (e.g. 'Family Chat'), an E.164 phone number (+1...), "
        "a UUID, or a base64 Signal group ID. Blocked if recipient is on the privacy ignore list."
    ),
    annotations=ToolAnnotations(
        title="Send Signal Message",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=True,
    ),
)
def send_signal_message(
    recipient: str,
    message: str = "",
    attachments: list[str] | None = None,
    account: str | None = None,
    quote_timestamp: int | None = None,
    quote_author: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send a Signal message via signal-cli.

    Args:
        recipient: Conversation name, E.164 phone number (+1...), UUID, or base64 group ID.
        message: Message text body.
        attachments: Optional list of local file paths to attach.
        account: Optional account alias, custom label (e.g. 'work'), or E.164 phone number (+1...).
            Defaults to SIGNAL_ACCOUNT/ROSHI_ACCOUNT/AGY_ACCOUNT, registered default account, or first linked number.
        quote_timestamp: Optional timestampMs of a message to reply to.
        quote_author: Optional author E.164/UUID when replying with quote_timestamp.
        dry_run: If True, resolve recipient and validate attachments without sending.
    """
    return sender.send_message(
        recipient=recipient,
        message=message,
        attachments=attachments,
        account=account,
        quote_timestamp=quote_timestamp,
        quote_author=quote_author,
        dry_run=dry_run,
    )



@mcp.tool(
    title="Manage Local / Intranet Hosting",
    description=(
        "Inspect or control Roshi's Signal MCP Sanctuary Status & Hosting Dashboard "
        "(https://roshi.signal.local/). Defaults strictly to `local_only` (127.0.0.1); "
        "supports opting into `intranet` (LAN) access with mandatory Bearer token authentication "
        "(`rsh_...`, masked preview only — never returns raw tokens) and Server Manager exposure sync."
    ),
    annotations=ToolAnnotations(
        title="Manage Local / Intranet Hosting",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
def manage_hosting(
    action: str = "status",
    require_auth: bool = True,
    port: int | None = None,
) -> dict[str, Any]:
    """Manage local-only / intranet (LAN) hosting and Sanctuary Status Dashboard.

    Args:
        action: One of 'status', 'enable_intranet', 'disable_intranet', 'start', 'stop', 'rotate_token'.
        require_auth: Require Bearer token authentication on non-loopback requests in intranet mode (default True).
        port: Optional port override when starting or enabling intranet hosting (default 8787).
    """
    mgr = get_hosting_manager()
    act = action.strip().lower()
    if act == "status":
        return mgr.status()
    if act == "enable_intranet":
        return mgr.enable_intranet(require_auth=require_auth, port=port)
    if act == "disable_intranet":
        return mgr.disable_intranet()
    if act == "start":
        return mgr.start(port=port)
    if act == "stop":
        return mgr.stop()
    if act == "rotate_token":
        return mgr.rotate_token()
    raise ValueError(
        "Invalid action. Use 'status', 'enable_intranet', 'disable_intranet', 'start', 'stop', or 'rotate_token'."
    )


@mcp.tool(
    title="Open Sanctuary Dashboard App",
    description=(
        "Start Roshi's Signal Sanctuary Status & Hosting Dashboard (https://roshi.signal.local/) "
        "if not already running and open it on the user's desktop. Prefers the installed local PWA / "
        "Desktop App first, falling back to a standalone chromeless Edge/Chrome desktop window."
    ),
    annotations=ToolAnnotations(
        title="Open Sanctuary Dashboard App",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
def open_dashboard(
    prefer_installed: bool = True,
    port: int | None = None,
) -> dict[str, Any]:
    """Start the Sanctuary Dashboard server if needed and launch it as a native desktop app window.

    Args:
        prefer_installed: Launch the installed local PWA / desktop app shortcut first when present (default True).
        port: Optional port override for the Sanctuary Dashboard server (default 8787).
    """
    return open_dashboard_window(prefer_installed=prefer_installed, port=port)


# Roshi / TWiN ecosystem auto-registration (non-blocking; no-op if roshi-server-manager-mcp not installed)
def _register_roshi_ecosystem() -> None:
    try:
        from .roshi_ecosystem import register_async

        cfg = get_hosting_manager().load_config()
        register_async(
            server_id='roshi-signal-mcp',
            name="Roshi's Signal MCP",
            blurb='Read, search, export, watch, redact, and send Signal Desktop messages with privacy policies.',
            local_hostname='roshi.signal.local',
            port=cfg.port,
            bind_host=cfg.bind_host,
            expected_exposure=cfg.mode,
            category='mcp',
            avatar_preset='mcp-bridge',
            health_url='https://roshi.signal.local/api/v1/health',
        )
    except Exception:
        pass

def main() -> None:
    try:
        from .process_identity import apply_current_process_identity
        apply_current_process_identity("roshi-signal-mcp", "Roshi's Signal MCP")
    except Exception:
        pass
    _register_roshi_ecosystem()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
