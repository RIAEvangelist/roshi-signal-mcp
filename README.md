# Roshi's Signal MCP (`roshi-signal-mcp`)

An **Antigravity plugin**, **MCP server**, and **standalone CLI** for reading, searching, and exporting **Signal Desktop** chats and decrypted media attachments live — plus optional message & file sending via `signal-cli`.

## Features

- **Live Read-Only Signal Desktop Access (Signal Desktop 7.x / 8.x)**
  - Works while Signal Desktop is running (WAL-safe read-only SQLCipher 4 connection with automatic temp-snapshot fallback).
  - Unwraps Signal Desktop's local database key in memory using your OS credential store:
    - **Windows**: DPAPI + `Local State` AES-256-GCM
    - **macOS**: Keychain (`Signal Safe Storage`)
    - **Linux**: GNOME Keyring / `secret-tool` (`v11`) or default (`v10`)
  - Decrypts `version = 2` encrypted attachments in `attachments.noindex/` (AES-256-CBC + HMAC-SHA256 + PKCS#7 unpadding + zero-padding trim).
  - Expands `long-message` text attachments, preserves quotes and reactions, and reports any attachments not cached locally on disk.
- **Full & Incremental Media Exports**
  - Saves decrypted media into `media/` with chronological filenames (`YYYY-MM-DD_HHMMSS_<sender>_<id>_<idx>.<ext>`) and original message timestamps (`mtime`).
  - Generates `messages.json`, `chat.md`, a self-contained searchable `index.html` gallery, and `manifest.json`.
  - Incremental by default (`skip_existing=True` and optional `--since`), so re-running only exports new media.
- **Optional Message & Attachment Sending (`signal-cli`)**
  - Generates a scannable QR code PNG + browser-ready HTML page (`link_signal_device` / `link --open --wait`) to pair as a Signal linked device.
  - Resolves recipients by Signal Desktop conversation name, E.164 phone number (`+1...`), UUID, or base64 group ID.
  - Auto-detects `signal-cli` on `PATH`, `SIGNAL_CLI_BIN`, Homebrew (`/opt/homebrew/bin/signal-cli`), `~/.local/bin/signal-cli`, or WSL2 Ubuntu on Windows.

---

## Install as an Antigravity Plugin

### Option A: One-command Windows installer
```powershell
git clone <your-repo-url> roshi-signal-mcp
cd roshi-signal-mcp
.\setup.ps1 -InstallPlugin -InstallSignalCli
```
*(Omit `-InstallSignalCli` if you only want read/export and don't need sending.)*

### Option B: Manual / Cross-Platform Plugin Install
Copy this folder into `~/.gemini/config/plugins/roshi-signal-mcp/`:
- **Windows**: `%USERPROFILE%\.gemini\config\plugins\roshi-signal-mcp`
- **macOS / Linux**: `~/.gemini/config/plugins/roshi-signal-mcp`

On first launch, `bootstrap_mcp.py` automatically creates a dedicated Python virtual environment at `~/.cache/roshi-signal-mcp/venv` and installs `sqlcipher3`, `cryptography`, `mcp`, and `qrcode[pil]`.

---

## Use with Other MCP Clients (Claude Desktop, Cursor, etc.)

Add to your MCP config file (replace `/path/to/roshi-signal-mcp` with your clone path):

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

## MCP Tools

| Tool | Description |
| :--- | :--- |
| `list_conversations` | List/filter Signal Desktop chats & groups with message and local media counts |
| `get_messages` | Read messages from a conversation (date filters, `has_media`, text search) |
| `search_messages` | Search message text, captions, and attachment filenames across chats |
| `export_conversation` | Export messages + decrypted media to JSON, Markdown, and an HTML gallery |
| `extract_attachment` | Decrypt a single attachment by `message_id` to disk for direct inspection |
| `signal_send_status` | Check `signal-cli` installation and linked account status |
| `link_signal_device` | Start Signal linked-device pairing and generate a QR PNG + HTML page |
| `sync_signal_account` | Sync contacts and groups from your phone into `signal-cli` |
| `send_signal_message` | Send text and/or file attachments to a chat name, group ID, or phone number |

---

## CLI Quick Reference

```powershell
# List conversations matching a keyword
.\signal-cli-tool.ps1 list --search "Family"

# Export a chat + all decrypted media to ~/SignalExports/<chat-name> (incremental)
.\signal-cli-tool.ps1 export "Family Chat"

# Export only media since a date into a custom folder
.\signal-cli-tool.ps1 export "Family Chat" --since 2026-09-01 --media-only --output "C:\Path\To\Receipts"

# Pair signal-cli as a linked device (opens QR code in your browser)
.\signal-cli-tool.ps1 link --open --wait

# Sync contacts and groups after scanning QR
.\signal-cli-tool.ps1 sync

# Preview (dry-run) sending a message
.\signal-cli-tool.ps1 send "Family Chat" "Hello!" --dry-run
```

## Security & Privacy

- All Signal Desktop reading and decryption happens **100% locally** on your machine under your own OS user session; keys are held in memory only and never written to disk.
- Exports default to `~/SignalExports/` (outside the plugin directory). Exported JSON/HTML/media files are unencrypted — store them in a secure location.
- Sending messages requires explicitly pairing `signal-cli` by scanning a QR code from your primary Signal mobile app, and can be revoked anytime in **Signal → Settings → Linked Devices**.

## License

MIT — see [LICENSE](./LICENSE).
