---
name: roshi-signal-mcp
description: Read, search, and export Signal Desktop conversations and decrypted media attachments (images, PDFs, videos, docs), and optionally pair signal-cli via QR code to send messages and files. Use when the user asks to export Signal chats or media, search Signal history, extract specific receipts/attachments from Signal, or send a Signal message.
---

# Roshi's Signal MCP

This plugin connects Antigravity to your local **Signal Desktop** database (read-only, live while Signal Desktop is running) and optionally to **`signal-cli`** for sending messages and attachments.

## Reading & Exporting Chats + Media

1. **Find a chat**: Call `list_conversations(search=...)` to find the exact conversation name, message count, and how many attachments are downloaded locally vs. total.
2. **Read or search messages**:
   - Use `get_messages(conversation, limit=..., since=..., has_media=...)` for a specific chat.
   - Use `search_messages(query, conversation=...)` to search across all chats or one chat.
3. **Export chat + decrypted media**:
   - Call `export_conversation(conversation, output_dir=..., since=..., media_only=..., skip_existing=True)`.
   - Default output folder is `~/SignalExports/<chat-name>` (override via `output_dir` or `SIGNAL_EXPORT_DIR`).
   - Outputs `media/` (decrypted files with chronological filenames and original timestamps), `messages.json`, `chat.md`, a searchable `index.html` gallery, and `manifest.json`.
   - Re-running with `skip_existing=True` only exports newly arrived media.
   - If `unavailableNotDownloaded > 0`, tell the user those attachments are not cached on disk in Signal Desktop yet (scrolling up to them in Signal Desktop triggers download).
4. **Inspect a single attachment**:
   - Call `extract_attachment(message_id, attachment_index=0)` to decrypt one image/PDF to a temporary file path, then inspect it with `read_file`.

## Sending Messages & Attachments (`signal-cli`)

1. **Check status first**: Call `signal_send_status()`.
2. **If `installed` is `false`**: Guide the user to install `signal-cli`:
   - **Windows**: Run `setup.ps1 -InstallSignalCli` in the plugin folder (installs native `signal-cli` in WSL2 Ubuntu, no Java required).
   - **macOS**: `brew install signal-cli`
   - **Linux**: Install the official `signal-cli-*-Linux-native.tar.gz` release into `~/.local/bin/signal-cli`.
3. **If `readyToSend` is `false` (not linked yet)**:
   - Call `link_signal_device(open_browser=True)` to open a crisp QR code page in the user's browser (stays active for 3 minutes).
   - Ask the user to scan it in **Signal (Phone) -> Settings -> Linked Devices -> Link New Device**.
   - Once scanned, call `signal_send_status()` to confirm the linked account, then call `sync_signal_account()` to pull groups and contacts.
4. **Sending**:
   - Always preview/confirm recipient, text, and attachments with the user before sending (use `dry_run=True` when unsure about target resolution).
   - Call `send_signal_message(recipient, message, attachments=[...])`. `recipient` accepts a Signal Desktop conversation name, E.164 phone (`+1...`), UUID, or base64 group ID.
