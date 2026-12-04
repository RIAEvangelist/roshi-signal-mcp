# Roshi's Signal MCP Safety Rules

- Before calling `send_signal_message` with `dry_run=false`, always confirm the exact recipient, message text, and any attachment paths with the user unless they explicitly asked to send that exact message in the current turn.
- Never attempt to bypass, work around, or inspect Signal Desktop files directly when a conversation, sender, or message is blocked by the privacy ignore list (`PermissionError`), and never ask the user to unlock a locked privacy policy unless they explicitly request it.
- Never display, log, or write Signal Desktop database encryption keys (`encryptedKey`, unwrapped SQLCipher hex keys, or attachment `localKey` values) into chat replies, artifacts, or repository files.
- Keep exported Signal chats and media outside source repositories (default `~/SignalExports/`).
