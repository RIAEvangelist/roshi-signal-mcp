---
name: roshi-signal-mcp
description: Read, search, and export Signal Desktop conversations and decrypted media attachments (images, PDFs, videos, docs), enforce strict ignore lists and text redaction policies, watch incoming Signal messages with automated trigger rules, resume interrupted exports, and optionally send Signal messages via signal-cli. Use when the user asks to search, read, export, resume, watch, redact, ignore, or send Signal messages.
---

# Roshi's Signal MCP

Connects Antigravity (and any MCP client such as Codex or Claude Desktop) to your local **Signal Desktop** database (read-only, live while Signal Desktop is running), with strict privacy controls, automated watch/trigger rules, resumable exports, and optional **`signal-cli`** sending.

## 1. Searching & Reading Messages (Fast — No Full Export Needed)

- **List chats**: `list_conversations(search=..., conv_type=..., limit=...)`
- **Search directly in SQLite**: `search_messages(query, conversation=..., since=..., until=..., sender=..., has_media=..., regex=..., context_messages=2, offset=0, limit=50)`
  - Prefer `search_messages` over exporting an entire chat when the user wants to find specific messages, receipts, keywords, or threads.
  - Set `context_messages=2` to include ±2 surrounding messages around each hit (useful when a receipt photo and its text caption are sent in adjacent messages).
- **Read by date range**: `get_messages(conversation, since="2026-06-01", until="2026-06-30", has_media=..., limit=...)`
  - Date-only `until` values (`YYYY-MM-DD`) are inclusive of the entire day (`23:59:59.999` local time).
- **Inspect a single attachment**: `extract_attachment(message_id, attachment_index=0)` decrypts one image/PDF to a temporary file path so it can be inspected directly.

## 2. Exporting & Resuming Interrupted/Incomplete Exports

- **Export a chat + decrypted media**: `export_conversation(conversation, output_dir=..., since=..., until=..., media_only=..., skip_existing=True)`
  - Default output folder is `~/SignalExports/<chat-name>`.
  - Writes media atomically (`.part` -> final file) with chronological filenames and original timestamps, plus `messages.json`, `chat.md`, searchable `index.html`, and `manifest.json`.
- **Resume / repair / backfill**: `resume_export(output_dir, expand_until_to_now=False)`
  - Automatically reads `<output_dir>/manifest.json`, cleans leftover `.part` files from any interrupted run, restores deleted/corrupt media files, backfills attachments that Signal Desktop downloaded since the previous export, and picks up newly arrived messages.

## 3. Privacy Policy: Strict Ignore List & Text Redaction

Stored privately per-user at `~/.roshi-signal-mcp/privacy_policy.json`:
- **Inspect policy**: `get_privacy_policy()`
- **Strict Ignore List**: `manage_ignore_list(action="add"|"remove"|"set_block_send", category="conversations"|"senders"|"keywords"|"regexes", value=...)`
  - Enforced across ALL reads, searches, exports, attachment extractions, watch rules, and (by default) sending.
- **Text & Metadata Redaction**: `manage_redaction_rules(action=..., ...)` + `test_redaction(sample_text)`
  - Presets: `ssn`, `credit_card` (Luhn-validated), `email`, `phone`, `secrets`, `bank_account`, `ipv4`.
  - Custom literal terms (`add_term`) and regex patterns (`add_regex`) with custom labels (e.g. `[REDACTED:CLIENT]`).
  - Redaction applies to text, quotes, captions, sender/chat names, exported transcripts, and exported media filenames. Binary images/PDFs are not OCR-redacted (use `set_block_media_on_redacted` or the ignore list if binary media must also be excluded).
- **Lock mode (CLI-only unlock)**: Users can lock their policy via `.\signal-cli-tool.ps1 policy lock`. While locked, MCP tools can still add protections but cannot remove ignore entries or weaken redaction rules.

## 4. Watching Signal & Triggering Automations

Stored privately at `~/.roshi-signal-mcp/watch_rules.json` and `watch_state.json`:
- **Manage rules**: `add_watch_rule`, `list_watch_rules`, `toggle_watch_rule`, `delete_watch_rule`.
  - Matchers: `conversation`, `sender`, `contains`, `regex`, `has_media`, `include_outgoing` (default `False` to prevent reply loops), `cooldown_seconds`.
  - Actions: `reply` (auto-reply on Signal), `export` (incremental media export), `antigravity_task` (spawn an Antigravity conversation via `ConversationService`), `command` (run any CLI script such as `codex exec`).
  - All template variables (`{sender}`, `{conversation}`, `{body}`, `{attachment_paths}`) and `SIGNAL_*` env vars are automatically redacted first, and ignored chats/senders/messages never trigger rules.
- **Run modes**:
  - `check_new_messages()` / `run_watch_rules_once(dry_run=...)`: cursor-based one-shot check (ideal for `/schedule` or cron).
  - `manage_signal_watcher(action="start"|"stop"|"status"|"reset_cursor", poll_interval_seconds=3.0)`: live background polling watcher.

## 5. Multi-Account Profiles & Labels (`accounts.json`)

Supports multiple linked `signal-cli` phone numbers and multiple local Signal Desktop profile directories (metadata only in `~/.roshi-signal-mcp/accounts.json`, `0600` on POSIX — never stores DB encryption keys or `auth.json`):

- **Inspect accounts**: `list_accounts()` lists all registered profiles, labels, default account, active env var, and discovered `signal-cli` linked numbers.
- **Manage profiles**: `manage_accounts(action="list"|"add"|"set_default"|"add_label"|"remove_label"|"remove", account=..., phone=..., signal_desktop_dir=..., label=..., notes=..., make_default=...)`.
- **Route by alias, phone, or label**: pass `account="work"` (case-insensitive alias, phone, or custom label) to `list_conversations`, `get_messages`, `search_messages`, `export_conversation`, `resume_export`, `extract_attachment`, `sync_signal_account`, or `send_signal_message`.
- **Env selection**: when `account` is omitted, resolves `SIGNAL_ACCOUNT` → `ROSHI_ACCOUNT` → `AGY_ACCOUNT` → registered `default_account`.
- **CLI parity**: `python -m signal_mcp.cli accounts list|add|default|label|unlabel|remove` and `--account <alias|label|phone>` on `list`, `search`, `messages`, `export`, `sync`, and `send`.

## 6. Auto-Starting Signal Desktop & Sending / Receiving (`signal-cli`)

- **Automatic Companion Launch (Rule 17)**: All read, search, export, and watch tools automatically detect when **Signal Desktop** is closed and launch it detached in the tray (`--start-in-tray`), waiting briefly for SQLite WAL sync so post-reboot queries never return stale data (disable with `ROSHI_SIGNAL_AUTO_START=0`, or invoke explicitly via `ensure_signal_desktop()` / `roshi-signal-export ensure-desktop`).
- **Headless Receive & Send (`signal-cli`)**: `signal_send_status()` -> `link_signal_device(open_browser=True)` -> `sync_signal_account(account=...)` / `receive_signal_cli_messages(account=...)` -> `send_signal_message(recipient, message, attachments=[...], account=..., dry_run=...)`.
- Always confirm recipient, account, message text, and attachments with the user before sending (`dry_run=False`).

## 7. Local-Only / Intranet (LAN) Hosting & Sanctuary Dashboard (`https://roshi.signal.local/`)

- Defaults strictly to `local_only` (`127.0.0.1`) while continuing to run over `stdio` MCP by default.
- **MCP Tool**: `manage_hosting(action="status"|"enable_intranet"|"disable_intranet"|"start"|"stop"|"rotate_token", require_auth=True)`.
- **Sanctuary Dashboard & Control API**: `https://roshi.signal.local/` (`GET/POST /api/v1/hosting`, `GET /api/v1/health`) with automatic Bearer token enforcement (`rsh_...`, masked previews only) on non-loopback requests, local-only token reveal, and exposure sync with `https://roshi.servers.local/`.
- **CLI & Optional Streamable HTTP MCP**: `roshi-signal-export hosting status|start|stop|enable-intranet|disable-intranet|rotate-token|serve` (add `--mcp-http` or use `serve-mcp-http` to expose `/mcp` for remote LAN MCP clients).

<!-- ROSHI-ECOSYSTEM-INTEGRATION -->
<!-- ROSHI-AGENT-BOARD-HERMES-V2 -->
## Roshi / TWiN Ecosystem & Hostname (`https://roshi.signal.local`)

- Canonical local hostname: `https://roshi.signal.local` (prefers `roshi-server-manager-mcp` at `https://roshi.servers.local` when installed; degrades cleanly standalone if declined).
- Inter-agent / inter-project / cross-machine communication: prefers `roshi-agent-board-mcp` (`https://roshi.board.local`, plus Git-backed sync boards).
- First-class support across **Hermes**, **OpenClaw**, **goose**, **Cline**, **Continue**, **VS Code / GitHub Copilot**, **Antigravity**, **Codex**, and **Claude Code**.
- Preferred sibling Roshi MCPs: `roshi-server-manager-mcp` (`https://roshi.servers.local`), `roshi-speech-mcp` (`https://roshi.speech.local`), `roshi-agent-board-mcp` (`https://roshi.board.local`).
