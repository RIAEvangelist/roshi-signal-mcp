# Roshi's Signal MCP (`roshi-signal-mcp`)

An **Antigravity plugin**, **MCP server** (works with Antigravity, Codex, Claude Desktop, Cursor, etc.), and **standalone CLI** for reading, searching, exporting, redacting, watching, and sending **Signal Desktop** messages and decrypted media.

## Features

- **Live Read-Only Signal Desktop Access (Signal Desktop 7.x / 8.x)**
  - Works while Signal Desktop is open (WAL-safe read-only SQLCipher 4 with temp-snapshot fallback).
  - Cross-platform key unwrapping in memory: **Windows** (DPAPI + `Local State` AES-GCM), **macOS** (Keychain), **Linux** (`secret-tool` / GNOME Keyring).
  - Decrypts Signal Desktop `version = 2` encrypted attachments (`attachments.noindex/`) and expands `long-message` attachments, quotes, and reactions.
- **Direct AI Message Search & Date Ranges**
  - `search_messages` queries SQLite directly (no need to export first) with inclusive date ranges (`since`/`until`), sender filter, `has_media`, regex matching, pagination (`offset`), and surrounding conversation context (`context_messages`).
- **Crash-Safe, Resumable & Repairable Media Exports**
  - Exports decrypted media atomically (`.part` → final file) with chronological filenames and original timestamps, plus `messages.json`, `chat.md`, a searchable `index.html` gallery, and `manifest.json`.
  - `resume_export` recovers from interrupted runs, repairs deleted/corrupt files, backfills attachments newly downloaded in Signal Desktop, and appends new messages.
- **Strict Ignore List & Text Redaction (`~/.roshi-signal-mcp/privacy_policy.json`)**
  - **Ignore list** blocks conversations (exact/glob/ID), senders (including their messages inside shared groups), keywords, and regexes across **all** reads, searches, exports, extractions, watch rules, and (by default) sending.
  - **Text & metadata redaction** with built-in presets (`ssn`, `credit_card` Luhn-validated, `email`, `phone`, `secrets`, `bank_account`, `ipv4`) plus custom terms and regexes — applied to message bodies, quotes, captions, filenames, transcripts, search anti-oracle filtering, and watch payloads. *(Note: redaction applies to text/metadata, not OCR inside binary images/PDFs; optional `blockMediaOnRedactedMessage` can exclude media on redacted messages.)*
  - **CLI Policy Lock (`policy lock`)**: prevents MCP/AI callers from removing ignore entries or weakening redaction rules unless unlocked from the CLI.
- **Watch & Trigger Automation Engine (`~/.roshi-signal-mcp/watch_rules.json`)**
  - Declarative rules ("when I get a Signal message from X or saying Y or with a photo → auto-reply, export, launch an Antigravity task, or run a CLI command like `codex exec`").
  - Supports both a live background watcher (`manage_signal_watcher start` / `watch run`) and cursor-tracked one-shot checks (`check_new_messages` / `run_watch_rules_once`) for `/schedule` or cron.
- **Optional Message & File Sending (`signal-cli`)**
  - One-step QR device linking (generates PNG + browser-ready HTML page), recipient resolution by conversation name / phone / group ID, and dry-run previews.

---

## Install as an Antigravity Plugin

### Windows (One-Command Installer)
```powershell
git clone <your-repo-url> roshi-signal-mcp
cd roshi-signal-mcp
.\setup.ps1 -InstallPlugin -InstallSignalCli
```
*(Omit `-InstallSignalCli` if you only want read/search/export/watch without sending.)*

### macOS / Linux / Manual Install
Copy this folder into `~/.gemini/config/plugins/roshi-signal-mcp/`. On first launch, `bootstrap_mcp.py` creates a private venv at `~/.cache/roshi-signal-mcp/venv` and installs all dependencies automatically.

---

## Use with Codex, Claude Desktop, Cursor, or Any MCP Client

```json
{
  "mcpServers": {
    "roshi-signal-mcp": {
      "command": "python",
      "args": ["/path/to/roshi-signal-mcp/bootstrap_mcp.py"]
    }
  }
}
```

---

## MCP Tools (21 Total)

| Category | Tools |
| :--- | :--- |
| **Read & Search** | `list_conversations`, `get_messages`, `search_messages`, `extract_attachment` |
| **Export & Resume** | `export_conversation`, `resume_export` |
| **Privacy Policy** | `get_privacy_policy`, `manage_ignore_list`, `manage_redaction_rules`, `test_redaction` |
| **Watch & Triggers** | `list_watch_rules`, `add_watch_rule`, `toggle_watch_rule`, `delete_watch_rule`, `check_new_messages`, `run_watch_rules_once`, `manage_signal_watcher` |
| **Sending (`signal-cli`)** | `signal_send_status`, `link_signal_device`, `sync_signal_account`, `send_signal_message` |

---

## CLI Quick Reference

```powershell
# Search directly with date range, media filter, and ±2 context messages
.\signal-cli-tool.ps1 search "invoice" --conversation "Family Chat" --since 2026-06-01 --until 2026-06-30 --context 2

# Export a date range and later resume/backfill newly downloaded media
.\signal-cli-tool.ps1 export "Family Chat" --since 2026-01-01 --until 2026-06-30 --output "C:\Exports\Family_H1"
.\signal-cli-tool.ps1 resume-export "C:\Exports\Family_H1" --expand-until-to-now

# Configure ignore list & redaction rules, then lock policy from AI tampering
.\signal-cli-tool.ps1 ignore add conversations "Attorney*"
.\signal-cli-tool.ps1 ignore add senders "+15551234567"
.\signal-cli-tool.ps1 redact preset-on ssn
.\signal-cli-tool.ps1 redact preset-on secrets
.\signal-cli-tool.ps1 redact add-term "ClientName" --replacement "[REDACTED:CLIENT]" --whole-word
.\signal-cli-tool.ps1 policy lock

# Watch rules & live daemon
.\signal-cli-tool.ps1 watch add --name "Urgent Ack" --contains "urgent" --reply "Got it, {sender}!"
.\signal-cli-tool.ps1 watch run --interval 3

# Link signal-cli via browser QR code & send
.\signal-cli-tool.ps1 link --open --wait
.\signal-cli-tool.ps1 sync
.\signal-cli-tool.ps1 send "Family Chat" "Hello!" --dry-run
```

## License

MIT — see [LICENSE](./LICENSE).
