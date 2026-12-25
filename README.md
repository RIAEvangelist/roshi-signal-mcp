<!-- mcp-name: io.github.RIAEvangelist/roshi-signal-mcp -->

<p align="center">
  <a href="https://riaevangelist.github.io/roshi-signal-mcp/">
    <img src="assets/roshi-signal-mcp-header.png" alt="Roshi's Signal MCP — Local Signal Export, Privacy Redaction, Watch Triggers &amp; Sending" width="100%">
  </a>
</p>

<h1 align="center">Roshi's Signal MCP</h1>

<p align="center">
  <strong>Read, search, export, redact, watch, and send Signal Desktop messages from any MCP-compatible AI.</strong><br>
  Live read-only access to encrypted Signal Desktop databases and media, enforced by a lockable local privacy policy and declarative trigger engine.
</p>

<p align="center">
  <a href="https://riaevangelist.github.io/roshi-signal-mcp/"><strong>Documentation Site</strong></a> &middot;
  <a href="https://riaevangelist.github.io/roshi-signal-mcp/#capabilities"><strong>Capabilities</strong></a> &middot;
  <a href="https://riaevangelist.github.io/roshi-signal-mcp/#tools"><strong>23 MCP Tools Reference</strong></a> &middot;
  <a href="https://github.com/RIAEvangelist/roshi-signal-mcp"><strong>GitHub Repository</strong></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-0.4.2-3A76F0" alt="Version 0.4.2">
  <img src="https://img.shields.io/badge/python-%3E%3D3.10-12d9c4?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/MCP-2.x%20stdio%20%2B%20HTTP-12d9c4" alt="MCP 2.x stdio + HTTP">
  <img src="https://img.shields.io/badge/Hermes%20%7C%20Antigravity%20%7C%20Claude%20%7C%20Codex%20%7C%20VS%20Code-plugin-3A76F0" alt="Multi-AI Plugin">
  <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-3A76F0" alt="Cross-platform">
  <img src="https://img.shields.io/badge/license-MIT-F5A623" alt="MIT License">
  <a href="https://pypi.org/project/roshi-signal-mcp/"><img src="https://img.shields.io/pypi/v/roshi-signal-mcp?color=00897B&label=PyPI" alt="PyPI"></a>
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.RIAEvangelist/roshi-signal-mcp"><img src="https://img.shields.io/badge/MCP%20Registry-listed-38bdf8" alt="Official MCP Registry"></a>
</p>

<p align="center">
  <strong>Directories &amp; Registries:</strong>
  <a href="https://pypi.org/project/roshi-signal-mcp/"><strong>PyPI</strong></a> &middot;
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.RIAEvangelist/roshi-signal-mcp"><strong>Official MCP Registry</strong></a> &middot;
  <a href="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-signal-mcp"><strong>Glama Directory</strong></a>
</p>

<p align="center">
  <a href="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-signal-mcp">
    <img width="380" height="200" src="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-signal-mcp/badge" alt="Roshi's Signal MCP on Glama" />
  </a>
</p>

> **100% Local-First Software:** Installed and run locally on **your own machine, device, or private server** — never a cloud SaaS. All data, vaults, and credentials remain on hardware you control (defaults to `local_only`; optional Bearer-authenticated Intranet/LAN hosting is opt-in).

---

## Install in seconds

> **Published & installable everywhere:** [PyPI (`uvx roshi-signal-mcp`)](https://pypi.org/project/roshi-signal-mcp/) · [Official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.RIAEvangelist/roshi-signal-mcp) · [Glama Directory](https://glama.ai/mcp/servers/@RIAEvangelist/roshi-signal-mcp) · [MCP.so](https://mcp.so/servers/roshi-mcp-server) · [GitHub Releases](https://github.com/RIAEvangelist/roshi-signal-mcp/releases/tag/v0.3.0)

### Antigravity (one command)

```bash
agy plugin install RIAEvangelist/roshi-signal-mcp
```

Installs the full bundle automatically—**all 23 MCP tools**, the **`roshi-signal-mcp` skill**, and the **bundled safety rules**—and bootstraps an isolated Python environment on first run via [`bootstrap_mcp.py`](./bootstrap_mcp.py).

On Windows, if you cloned the repo locally (or want to also install native `signal-cli` in WSL2 for sending messages):

```powershell
git clone https://github.com/RIAEvangelist/roshi-signal-mcp.git
cd roshi-signal-mcp
.\setup.ps1 -InstallPlugin -InstallSignalCli
```

*(Omit `-InstallSignalCli` if you only need read, search, export, redaction, and watching.)*

---

## Works with every major AI

Because **Roshi's Signal MCP** speaks the open **Model Context Protocol (MCP 2.x over stdio)**, the exact same 23 tools, multi-account profiles, ignore lists, redaction rules, and watch triggers work across every major AI coding and desktop assistant—plus standalone from your terminal with no AI at all.

| AI Client / Environment | Integration Type | Setup |
| --- | --- | --- |
| **Google Antigravity** (App, CLI, IDE) | Native Plugin (MCP + Skill + Rules) | `agy plugin install RIAEvangelist/roshi-signal-mcp` |
| **Claude Code** | Native Plugin Marketplace (`.claude-plugin/`) | `/plugin marketplace add RIAEvangelist/roshi-signal-mcp` then `/plugin install roshi-signal-mcp` |
| **OpenAI Codex** (CLI & App) | Native Plugin (`.codex-plugin/`) or MCP stdio | `codex plugin marketplace add RIAEvangelist/roshi-signal-mcp --sparse .agents/plugins` or `~/.codex/config.toml` |
| **Claude Desktop / Cursor / Windsurf / Cline / Zed / Gemini CLI** | Standard MCP stdio server | `uvx roshi-signal-mcp` or `pip install roshi-signal-mcp` |
| **Standalone CLI (No AI required)** | PowerShell / Python CLI | `.\signal-cli-tool.ps1 <cmd>` or `python -m signal_mcp.cli <cmd>` |

### Copy-paste MCP & plugin installs

<details>
<summary><strong>Claude Code</strong> (native plugin marketplace or CLI one-liner)</summary>

```bash
# Native plugin (bundles MCP server + skill)
/plugin marketplace add RIAEvangelist/roshi-signal-mcp
/plugin install roshi-signal-mcp

# Or register the MCP server directly via uvx (PyPI, zero clone)
claude mcp add roshi-signal-mcp -- uvx roshi-signal-mcp
```

</details>

<details>
<summary><strong>OpenAI Codex</strong> (native plugin or <code>~/.codex/config.toml</code>)</summary>

```bash
# Native plugin marketplace
codex plugin marketplace add RIAEvangelist/roshi-signal-mcp --sparse .agents/plugins
codex plugin install roshi-signal-mcp@roshi-signal-mcp-marketplace
```

Or add directly to `~/.codex/config.toml`:

```toml
[mcp_servers.roshi-signal-mcp]
command = "uvx"
args = ["roshi-signal-mcp"]
```

</details>

<details>
<summary><strong>Claude Desktop / Cursor / Windsurf / Gemini CLI</strong> (JSON MCP config)</summary>

Zero-clone via PyPI (`uvx`):

```json
{
  "mcpServers": {
    "roshi-signal-mcp": {
      "command": "uvx",
      "args": ["roshi-signal-mcp"]
    }
  }
}
```

Or from a local clone (no `uv` required):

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

</details>

<details>
<summary><strong>Manual Antigravity plugin install</strong> (macOS / Linux / Windows)</summary>

Copy the cloned `roshi-signal-mcp` directory into:
- **Windows**: `%USERPROFILE%\.gemini\config\plugins\roshi-signal-mcp`
- **macOS / Linux**: `~/.gemini/config/plugins/roshi-signal-mcp`

On first launch, [`bootstrap_mcp.py`](./bootstrap_mcp.py) creates an isolated venv at `~/.cache/roshi-signal-mcp/venv` and installs `sqlcipher3`, `cryptography`, `mcp`, and `qrcode[pil]` automatically (logging setup output to `stderr` so `stdout` stays clean MCP JSON-RPC).

</details>

---

**Roshi's Signal MCP** (`roshi-signal-mcp`) reads your local **Signal Desktop 7.x / 8.x** database live in read-only WAL mode (while Signal Desktop stays open), decrypts `version = 2` media attachments (`attachments.noindex/`), enforces strict per-user **ignore lists** and **text/metadata redaction rules** before any tool or export sees data, evaluates declarative **watch/trigger rules** for Antigravity or Codex, and optionally sends messages and files through a linked **`signal-cli`** device.

## Capabilities at a glance

| Do this | Start here |
| --- | --- |
| Search Signal chats directly with date ranges, regex, media filters, and `±N` surrounding messages | [`search_messages`](#direct-search-and-date-ranges), [`get_messages`](#mcp-tool-surface) |
| Export a chat and all decrypted images/PDFs/videos into JSON, Markdown, and a searchable HTML gallery | [`export_conversation`](#crash-safe-resumable-exports) |
| Resume an interrupted export, restore deleted/corrupt files, or backfill newly downloaded media | [`resume_export`](#crash-safe-resumable-exports) |
| Block sensitive chats, people, keywords, or regexes from ever being read, exported, watched, or messaged | [`manage_ignore_list`](#privacy-ignore-list-and-redaction), `policy lock` |
| Redact SSNs, cards, emails, phones, API keys, and custom terms across reads, exports, and filenames | [`manage_redaction_rules`](#privacy-ignore-list-and-redaction), [`test_redaction`](#mcp-tool-surface) |
| Trigger auto-replies, incremental exports, Antigravity tasks, or Codex/CLI commands on incoming Signal messages | [`add_watch_rule`](#watch-and-trigger-automation), [`manage_signal_watcher`](#mcp-tool-surface) |
| Manage multiple Signal Desktop profile directories and linked `signal-cli` numbers with custom labels (`work`, `personal`) and default switching | [`list_accounts`](#multi-account-profiles-and-labels), [`manage_accounts`](#mcp-tool-surface) |
| Link `signal-cli` via browser QR code and send text or local file attachments by conversation name | [`link_signal_device`](#sending-messages-optional), [`send_signal_message`](#mcp-tool-surface) |

---

## Multi-account profiles and labels

Manage multiple linked **`signal-cli` phone numbers** and multiple local **Signal Desktop profile directories** (e.g. `personal` and `work`) without duplicating configuration or leaking credentials:

- **Non-secret local registry**: stored atomically at `~/.roshi-signal-mcp/accounts.json` (`ROSHI_SIGNAL_STATE_DIR` override; `0600` on POSIX). Never stores Signal Desktop SQLCipher keys, attachment keys, or an `auth.json`.
- **Flexible case-insensitive lookup**: pass an **alias**, **E.164 phone number** (`+1...`), or **custom label** (e.g. `work`, `personal`, `oncall`) to `account=...` on `list_conversations`, `get_messages`, `search_messages`, `export_conversation`, `resume_export`, `extract_attachment`, `sync_signal_account`, and `send_signal_message`.
- **Environment selection precedence**: when `account` is omitted, checks `SIGNAL_ACCOUNT` → `ROSHI_ACCOUNT` → `AGY_ACCOUNT` → registered `default_account` → OS default Signal Desktop directory / first linked `signal-cli` account.
- **Cross-host CLI parity**: manage profiles identically from Antigravity, Hermes, Codex, Claude Code, or any shell with `python -m signal_mcp.cli accounts ...` (or `.\signal-cli-tool.ps1 accounts ...`).

---

## Direct search and date ranges

Exporting an entire chat just to find a few messages is slow and creates unnecessary plaintext copies on disk. `search_messages` queries the live Signal Desktop SQLCipher database directly while still passing every hit through the privacy ignore list and redaction engine:

- **Filters**: `query` (substring or `regex=True`), `conversation`, `sender`, `has_media=True`, `since`, `until`, `offset`, and `limit`.
- **Surrounding context**: pass `context_messages=2` (0–10) to include the non-ignored, redacted messages immediately before and after each match—useful when a receipt image and its description arrive in separate messages.
- **Inclusive date ranges**: date-only `until` filters (`YYYY-MM-DD`) automatically resolve to `23:59:59.999` local time so `since="2026-06-01", until="2026-06-30"` includes all of June 1 through all of June 30 across `get_messages`, `search_messages`, and `export_conversation`.
- **Anti-oracle protection**: search queries are re-verified post-redaction so searching for a redacted secret cannot be used to discover whether that secret exists in a chat.

---

## Crash-safe, resumable exports

`export_conversation` decrypts local attachments from `attachments.noindex/` into `<output_dir>/media/` with chronological, collision-free filenames (`YYYY-MM-DD_HHMMSS_<sender>_<id>_<idx>.<ext>`) and original message timestamps (`mtime`), alongside `messages.json`, `chat.md`, a self-contained searchable `index.html` gallery, and `manifest.json`.

- **Atomic writes**: each decrypted media file is written to `<name>.part` first and atomically renamed on completion, so interruptions never leave half-written corrupt images.
- **Interrupted & partial recovery**: `manifest.json` records `inProgress`, saved export options (`since`, `until`, `formats`, `mediaOnly`), exported file keys, and previously missing/undownloaded attachment keys.
- **One-call resume & backfill**: call `resume_export(output_dir)` (or `.\signal-cli-tool.ps1 resume-export <dir>`) to:
  1. Remove any leftover `.part` files from an interrupted run.
  2. Restore any exported media file that was deleted or corrupted on disk.
  3. Backfill attachments that were previously unavailable locally once Signal Desktop downloads them.
  4. Pick up newly arrived messages (pass `expand_until_to_now=True` to extend a previously date-bounded export).

---

## Privacy, ignore list, and redaction

All privacy rules live privately outside the repository at `~/.roshi-signal-mcp/privacy_policy.json` (override with `ROSHI_SIGNAL_STATE_DIR`) and are enforced at the lowest data-access layer (`desktop_db.py`, `exporter.py`, `watcher.py`, `sender.py`).

### Strict ignore list

Block anything you cannot or do not want read, searched, exported, extracted, watched, or messaged:

| Category | What it blocks |
| --- | --- |
| `conversations` | Exact name, glob (`Attorney*`), UUID, group ID, or phone — completely hidden from `list_conversations` and raises `PermissionError` on read, export, extract, watch, or send. |
| `senders` | Person's name, phone, or ACI — hides their private DM **and** strips their messages and reactions from shared group chats. |
| `keywords` | Any message whose body, quote, caption, or attachment filename contains the term is omitted entirely. |
| `regexes` | Any message matching the pattern is omitted entirely. |

### Text and metadata redaction

- **Built-in presets**: `ssn` (SSN/ITIN), `credit_card` (Luhn-validated to avoid false positives on order/tracking numbers), `email`, `phone`, `secrets` (API keys, Bearer tokens, private key blocks), `bank_account`, and `ipv4`.
- **Custom rules**: literal terms (`add_term`, optional `whole_word` and `case_sensitive`) and custom regexes (`add_regex`) with custom replacement labels such as `[REDACTED:CLIENT]`.
- **Text-only scope**: redaction applies to message bodies, expanded long messages, quotes, attachment captions, attachment filenames, sender/conversation labels, exported transcripts (`messages.json`, `chat.md`, `index.html`), exported media filenames, and watch payloads. **Binary images and PDFs are not OCR-redacted.** If you need to exclude media whenever a message triggers redaction, enable `set_block_media_on_redacted(True)` or place the chat/sender on the ignore list.

### Tamper-resistant CLI lock

```powershell
.\signal-cli-tool.ps1 policy lock
```

While locked, AI agents calling MCP tools can inspect the policy and **add** new ignore entries or redaction rules, but **cannot** remove ignore entries, disable redaction, or weaken presets (`PolicyLockedError`). Unlocking requires running `.\signal-cli-tool.ps1 policy unlock` directly from your shell (or editing `~/.roshi-signal-mcp/privacy_policy.json`).

---

## Watch and trigger automation

Store declarative rules in `~/.roshi-signal-mcp/watch_rules.json` so Antigravity or Codex can react to incoming Signal messages automatically:

- **Matchers**: `conversation`, `sender`, `contains`, `regex`, `has_media`, `include_outgoing` (`false` by default to prevent reply loops), and `cooldown_seconds`.
- **Actions** (one or more per rule; all template variables `{sender}`, `{conversation}`, `{body}`, `{timestamp}`, `{attachment_paths}` and `SIGNAL_*` env vars are redacted first):
  - `reply` — auto-reply on Signal via `signal-cli`
  - `export` — incrementally export the chat and decrypted media
  - `antigravity_task` — start a new Antigravity conversation via the local `ConversationService` API with your prompt template and extracted attachment paths
  - `command` — run any local CLI or script (e.g. `codex exec`, Python script, or webhook)
- **Two ways to run**:
  - **Live background watcher**: `manage_signal_watcher(action="start", poll_interval_seconds=3)` or `.\signal-cli-tool.ps1 watch run`
  - **Scheduled / cursor-based check**: `check_new_messages()` or `run_watch_rules_once(dry_run=...)` (pairs cleanly with Antigravity `/schedule` or Task Scheduler/cron)

---

## Sending messages (optional)

Reading, searching, exporting, privacy filtering, and watching require **only Signal Desktop**. Sending messages and attachments uses **`signal-cli`** linked to your account as a secondary device:

1. Ensure `signal-cli` is installed (`.\setup.ps1 -InstallSignalCli` on Windows WSL2, `brew install signal-cli` on macOS, or `~/.local/bin/signal-cli` on Linux).
2. Start pairing and scan the browser QR code in **Signal (Phone) → Settings → Linked Devices → Link New Device**:
   ```powershell
   .\signal-cli-tool.ps1 link --open --wait
   ```
   *(Or ask Antigravity to call `link_signal_device(open_browser=True)`.)*
3. Sync your contacts and groups:
   ```powershell
   .\signal-cli-tool.ps1 sync
   ```
4. Preview target resolution safely with `--dry-run` (or `dry_run=True` in MCP) before sending.

---

## MCP tool surface

All **23 tools** are exposed over standard MCP stdio (`server.py`):

| Category | Tool | Purpose |
| --- | --- | --- |
| **Accounts** | `list_accounts` | List registered Signal account profiles, labels, defaults, active env selection, and linked `signal-cli` numbers |
| | `manage_accounts` | Add/update profiles (phone & custom Signal Desktop dir), switch default, add/remove labels, or remove profiles |
| **Read & Search** | `list_conversations` | List/filter non-ignored Signal Desktop chats & groups with message and local media counts (optional `account`) |
| | `get_messages` | Read messages from a chat with inclusive date range (`since`/`until`), `has_media`, and search (optional `account`) |
| | `search_messages` | Search directly in SQLite with date range, sender, media, regex, pagination, and `±N` context (optional `account`) |
| | `extract_attachment` | Decrypt a single attachment by `message_id` to disk for direct inspection (optional `account`) |
| **Export & Resume** | `export_conversation` | Export messages + decrypted media to JSON, Markdown, and a searchable HTML gallery (optional `account`) |
| | `resume_export` | Recover interrupted exports, repair missing/corrupt files, and backfill newly downloaded media (optional `account`) |
| **Privacy Policy** | `get_privacy_policy` | Inspect active ignore lists, redaction presets/rules, lock status, and policy path |
| | `manage_ignore_list` | Add/remove ignored conversations, senders, keywords, or regexes (respects CLI lock) |
| | `manage_redaction_rules` | Toggle presets, literal terms, regexes, and `block_media_on_redacted` (respects CLI lock) |
| | `test_redaction` | Preview redaction and ignore matching on sample text without touching Signal |
| **Watch & Triggers** | `list_watch_rules` | List configured Signal watch/trigger rules |
| | `add_watch_rule` | Create a rule matching conversation/sender/text/media -> reply/export/task/command |
| | `toggle_watch_rule` | Enable or disable a watch rule by ID or name |
| | `delete_watch_rule` | Delete a watch rule by ID or name |
| | `check_new_messages` | Return only brand-new messages since the saved cursor |
| | `run_watch_rules_once` | Evaluate enabled rules once against new messages (supports `dry_run=True`) |
| | `manage_signal_watcher` | Start, stop, inspect, or reset the cursor of the live background watcher |
| **Sending** | `signal_send_status` | Check `signal-cli` backend availability and linked account(s) |
| | `link_signal_device` | Start Signal linked-device pairing and generate QR PNG + browser HTML page |
| | `sync_signal_account` | Sync contacts and groups from your primary phone into `signal-cli` |
| | `send_signal_message` | Send text and/or local file attachments by chat name, phone, UUID, or group ID |

---

## CLI reference

Run commands on Windows with `.\signal-cli-tool.ps1 <command>` (or cross-platform with `python -m signal_mcp.cli <command>`):

```powershell
# Register & label multiple Signal accounts (cross-platform: `python -m signal_mcp.cli accounts ...`)
.\signal-cli-tool.ps1 accounts add personal --phone "+15551112222" --label home --default
.\signal-cli-tool.ps1 accounts add work --phone "+15553334444" --signal-dir "$HOME\SignalWork" --label office
.\signal-cli-tool.ps1 accounts label work oncall
.\signal-cli-tool.ps1 accounts list
.\signal-cli-tool.ps1 accounts default office

# Route reads, sync, and sends by alias or label (or set SIGNAL_ACCOUNT / ROSHI_ACCOUNT / AGY_ACCOUNT)
.\signal-cli-tool.ps1 list --account office --search "Standup"
.\signal-cli-tool.ps1 sync --account office
.\signal-cli-tool.ps1 send "Engineering Standup" "Hello!" --account office --dry-run

# List chats (default account)
.\signal-cli-tool.ps1 list --search "Family"

# Search directly with date range, sender filter, and ±2 context messages
.\signal-cli-tool.ps1 search "invoice" --conversation "Family Chat" --since 2026-06-01 --until 2026-06-30 --context 2

# Export a date range and later resume/backfill newly downloaded media
.\signal-cli-tool.ps1 export "Family Chat" --since 2026-01-01 --until 2026-06-30 --output "C:\Exports\Family_H1"
.\signal-cli-tool.ps1 resume-export "C:\Exports\Family_H1" --expand-until-to-now

# Configure ignore list & redaction, then lock policy from AI tampering
.\signal-cli-tool.ps1 ignore add conversations "Attorney*"
.\signal-cli-tool.ps1 ignore add senders "+15551234567"
.\signal-cli-tool.ps1 redact preset-on ssn
.\signal-cli-tool.ps1 redact preset-on secrets
.\signal-cli-tool.ps1 redact add-term "ClientName" --replacement "[REDACTED:CLIENT]" --whole-word
.\signal-cli-tool.ps1 policy lock

# Add a watch rule and run the live daemon
.\signal-cli-tool.ps1 watch add --name "Urgent Ack" --contains "urgent" --reply "Got it, {sender}!"
.\signal-cli-tool.ps1 watch run --interval 3

# Link signal-cli via browser QR and preview a send
.\signal-cli-tool.ps1 link --open --wait
.\signal-cli-tool.ps1 sync
.\signal-cli-tool.ps1 send "Family Chat" "Hello!" --dry-run
```

---

## Storage, security, and trust boundary

- **100% local execution**: Signal Desktop reading, SQLCipher decryption, attachment decryption, ignore-list filtering, and redaction run locally under your OS user session. Database keys (`encryptedKey` / SQLCipher hex key) and attachment `localKey` values stay in memory only and are never written to logs, exports, or config files.
- **External state paths**: user exports default to `~/SignalExports/` (override via `SIGNAL_EXPORT_DIR`), privacy policies, account profiles (`accounts.json`, `0600` on POSIX, metadata only), and watch state live in `~/.roshi-signal-mcp/` (override via `ROSHI_SIGNAL_STATE_DIR`), and `signal-cli` keys remain in `signal-cli`'s own data directory—keeping the plugin repository free of personal data.
- **Unencrypted exports**: exported `messages.json`, `chat.md`, `index.html`, and `media/` files are plaintext on disk once exported; store them in an appropriately protected folder.
- **Revocable sending**: `signal-cli` operates as a standard Signal linked device and can be unlinked at any time from **Signal → Settings → Linked Devices**. The bundled plugin safety rules ([`rules/AGENTS.md`](./rules/AGENTS.md)) instruct agents to confirm recipient, text, and attachments before sending and never attempt to bypass ignore-list errors.

---

## Verification

The test suite uses an isolated temporary SQLCipher profile and never touches your real Signal Desktop data or `~/.roshi-signal-mcp/` configuration:

```powershell
pytest -v
# or standard library:
python -m unittest discover -s tests -v
```

Current automated suite (`14` tests across [`tests/test_privacy_and_watch.py`](./tests/test_privacy_and_watch.py) and [`tests/test_accounts.py`](./tests/test_accounts.py)) verifies:

1. Multi-account registry CRUD, case-insensitive lookup (alias/phone/label), env precedence (`SIGNAL_ACCOUNT` > `ROSHI_ACCOUNT` > `AGY_ACCOUNT` > default), non-secret persistence (DB keys stripped), multi-profile MCP routing, `signal-cli` sender/sync resolution, and CLI parity.
2. Ignore-list enforcement across `list_conversations`, `get_messages`, `search_messages`, `extract_attachment`, `send_message`, and `add_watch_rule`.
3. Text/metadata redaction presets (including Luhn card validation and SSN/ITIN), custom terms/regexes, export leak checks (JSON, Markdown, HTML, media filenames), anti-oracle search behavior, and optional `blockMediaOnRedactedMessage`.
4. CLI policy lock enforcement preventing MCP-level weakening while still allowing stricter additions.
5. Watch rule matching, loop protection (`includeOutgoing=False`), deduplication, and redacted command payloads.
6. Direct search filters (`since`/`until` inclusive end-of-day, `sender`, `has_media`, `regex`, `context_messages`).
7. Crash-safe `resume_export` recovery of `.part` leftovers, deleted media files, and backfilled newly downloaded attachments.

---

## License

MIT — see [`LICENSE`](./LICENSE).

<!-- ROSHI-ECOSYSTEM-INTEGRATION -->
<!-- ROSHI-AGENT-BOARD-HERMES-V2 -->
## Roshi & TWiN Local MCP Ecosystem (`https://roshi.signal.local`)

- **First-Class Open-Source & Local AI Support:** Works out of the box with **Hermes**, **OpenClaw**, **goose**, **Cline**, **Continue**, **VS Code / GitHub Copilot**, **Ollama / local open-source stacks**, **Antigravity**, **Codex**, and **Claude Code** via standard `stdio` MCP (`bootstrap_mcp.py`) with zero vendor lock-in.
- **Canonical Local Hostname:** `https://roshi.signal.local` (`roshi.signal.local`)
- **Server Manager Preference (`roshi-server-manager-mcp`):** Automatically detects and registers with `https://roshi.servers.local` whenever installed, and proceeds gracefully standalone if you opt not to install it.
- **Agent Board Preference (`roshi-agent-board-mcp`):** Prefers `https://roshi.board.local` (plus optional Git-backed sync boards) for all inter-task, inter-project, inter-agent, inter-system, and cross-machine/team communication, notifications, handoffs, and resource locks.
- **Preferred Sibling Roshi MCPs:** `roshi-server-manager-mcp` (`https://roshi.servers.local`), `roshi-speech-mcp` (`https://roshi.speech.local`), `roshi-agent-board-mcp` (`https://roshi.board.local`)

### Multi-Host Install (Hermes · VS Code / GitHub Copilot · OpenClaw · goose · Antigravity · Codex · Claude Code)

- **Nous Research Hermes Agent** (`config.yaml`):
  ```yaml
  mcp_servers:
    roshi-signal-mcp:
      command: python
      args: ["bootstrap_mcp.py"]
  ```
- **VS Code / GitHub Copilot** (`.vscode/mcp.json` included in this repo):
  ```json
  {
    "servers": {
      "roshi-signal-mcp": {
        "type": "stdio",
        "command": "python",
        "args": ["bootstrap_mcp.py"]
      }
    }
  }
  ```
- **Official MCP Registry / GitHub MCP Registry / PyPI:** `io.github.RIAEvangelist/roshi-signal-mcp` (`pip install roshi-signal-mcp`)

### Local-Only / Intranet (LAN) Hosting & Sanctuary Status Dashboard (`https://roshi.signal.local/`)

- **Local-Only by Default:** Runs over `stdio` MCP by default with hosting locked strictly to `local_only` (`127.0.0.1`).
- **Sanctuary Status & Hosting Dashboard:** Visit `https://roshi.signal.local/` (or manage from [Roshi Server Manager](https://roshi.servers.local/)) to view safe account/privacy/Signal Desktop readiness, toggle **Local Only / Intranet (LAN)** access, reveal/rotate the Bearer token (`rsh_...`, local loopback reveal only), and view multi-device connect instructions.
- **MCP Tool:** `manage_hosting(action="status"|"enable_intranet"|"disable_intranet"|"start"|"stop"|"rotate_token", require_auth=True)`
- **CLI Commands:**
  ```bash
  roshi-signal-export hosting status
  roshi-signal-export hosting start
  roshi-signal-export hosting enable-intranet
  roshi-signal-export hosting disable-intranet
  roshi-signal-export hosting rotate-token
  roshi-signal-export hosting serve --mcp-http   # optional Streamable HTTP MCP (/mcp) for LAN clients
  ```
- **Security:** Enabling `intranet` mode auto-generates a `rsh_...` Bearer token stored privately in `~/.roshi-signal-mcp/hosting.json` (`0600` on POSIX), requires `Authorization: Bearer <token>` on all non-loopback `/api/v1/hosting` requests, never leaks raw tokens in status outputs, and syncs exposure with `https://roshi.servers.local/`.

---

## Accessibility & Internationalization (WAI-ARIA 1.2 + 10 Locales)

Both the documentation site ([`site/app.js`](site/app.js)) and the Sanctuary Status / Intranet sign-in UI ([`signal_mcp/hosting.py`](signal_mcp/hosting.py), [`signal_mcp/lan_share.py`](signal_mcp/lan_share.py)) support standards-based accessibility and browser locale detection:

- **WAI-ARIA 1.2 & Keyboard Ergonomics:** Semantic landmarks, skip-to-content navigation, accessible status announcements/labels, and keyboard focus flows.
- **10 Languages with RTL Support (`Intl.Locale`):** Browser auto-detection and switcher support for `en`, `es`, `fr`, `de`, `pt`, `ar` (RTL `dir="rtl"`), `zh`, `ja`, `hi`, and `vi`.

---

## The Wizard Nexus & Roshi Ecosystem

**Roshi's Signal MCP** is built by **RIAEvangelist (Roshi)** as part of **The Wizard Nexus (TWiN)** local-first AI & litigation transparency ecosystem:

- **The Wizard Nexus:** [https://thewizardnexus.com/](https://thewizardnexus.com/) · **Technology & Architecture:** [https://thewizardnexus.com/technology.html](https://thewizardnexus.com/technology.html)
- **Roshi MCP Environment & Storefront:** [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/)
- **Companion TWiN Platforms:** **Redress** ([https://redress.thewizardnexus.com/](https://redress.thewizardnexus.com/)) · **Sentinel** ([https://sentinel.thewizardnexus.com/](https://sentinel.thewizardnexus.com/)) · **PreCrisis** ([https://precrisis.ai/](https://precrisis.ai/))
- **Documentation Site:** [https://riaevangelist.github.io/roshi-signal-mcp/](https://riaevangelist.github.io/roshi-signal-mcp/)

## License

MIT © 2026 RIAEvangelist (Roshi) — see [LICENSE](LICENSE). Commercial storefront & ecosystem information: [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/).
