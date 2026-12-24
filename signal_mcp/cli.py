"""Standalone CLI for Roshi's Signal MCP: export, search, privacy policy, watch daemon, and sending."""

from __future__ import annotations

import argparse
import json
import sys
import time

from .accounts import SignalAccountStore
from .companion import ensure_signal_desktop_running
from .desktop_app import install_local_desktop_app, open_dashboard_window
from .desktop_db import SignalDesktopDB, strip_internal_fields
from .exporter import export_conversation, resume_export
from .hosting import DEFAULT_MCP_HTTP_PORT, DEFAULT_PORT, get_hosting_manager
from .policy import PrivacyPolicy
from .sender import SignalSender
from .watcher import WatchEngine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roshi-signal-mcp",
        description="Export Signal Desktop chats & media, manage ignore/redaction policies, watch for triggers, and send via signal-cli.",
    )
    parser.add_argument("--signal-dir", default=None, help="Override Signal Desktop data directory")
    parser.add_argument("--account", default=None, help="Select Signal account profile by alias, phone, or label")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # --- Multi-account registry ---
    p_acct = sub.add_parser("accounts", help="Manage Signal account profiles, labels, and default selection")
    asub = p_acct.add_subparsers(dest="acmd", required=True)
    asub.add_parser("list", help="List registered Signal accounts and discovered signal-cli numbers")

    pa_add = asub.add_parser("add", help="Add or update a Signal account profile")
    pa_add.add_argument("alias", help="Profile alias (e.g. 'personal', 'work')")
    pa_add.add_argument("--phone", default=None, help="Linked signal-cli phone number in E.164 format (+1...)")
    pa_add.add_argument("--signal-dir", dest="profile_signal_dir", default=None, help="Custom Signal Desktop profile directory")
    pa_add.add_argument("--label", action="append", default=None, help="Custom label (repeatable, e.g. --label work)")
    pa_add.add_argument("--notes", default=None, help="Optional profile notes")
    pa_add.add_argument("--default", action="store_true", dest="make_default", help="Set as the default account")

    pa_def = asub.add_parser("default", help="Switch the default Signal account")
    pa_def.add_argument("account_selector", help="Account alias, phone, or label")

    pa_lbl = asub.add_parser("label", help="Add a custom label to an account")
    pa_lbl.add_argument("account_selector", help="Account alias, phone, or label")
    pa_lbl.add_argument("label", help="Label to add (e.g. 'work', 'personal')")

    pa_unlbl = asub.add_parser("unlabel", help="Remove a custom label from an account")
    pa_unlbl.add_argument("account_selector", help="Account alias, phone, or label")
    pa_unlbl.add_argument("label", help="Label to remove")

    pa_rm = asub.add_parser("remove", help="Remove an account profile from the registry")
    pa_rm.add_argument("account_selector", help="Account alias, phone, or label")

    # --- Core read/export ---
    p_list = sub.add_parser("list", help="List non-ignored Signal Desktop conversations")
    p_list.add_argument("--search", "-s", default=None)
    p_list.add_argument("--type", choices=["group", "private"], default=None)
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, phone, or label")
    p_list.add_argument("--json", action="store_true", dest="as_json")

    p_exp = sub.add_parser("export", help="Export a conversation and its decrypted media")
    p_exp.add_argument("conversation", help="Chat name, ID, groupId, or phone number")
    p_exp.add_argument("--output", "-o", default=None, help="Output directory")
    p_exp.add_argument("--since", default=None, help="Start date (e.g. 2026-06-01 or 30d)")
    p_exp.add_argument("--until", default=None, help="End date")
    p_exp.add_argument("--no-media", action="store_true", help="Skip media export")
    p_exp.add_argument("--media-only", action="store_true", help="Only include messages with attachments")
    p_exp.add_argument("--formats", default="json,markdown,html", help="Comma-separated: json,markdown,html")
    p_exp.add_argument("--overwrite", action="store_true", help="Re-decrypt existing media files")
    p_exp.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, phone, or label")

    p_res = sub.add_parser("resume-export", help="Resume an interrupted export, repair missing files, or backfill newly downloaded media")
    p_res.add_argument("output_dir", help="Path to existing export folder containing manifest.json")
    p_res.add_argument("--since", default=None, help="Override start date")
    p_res.add_argument("--until", default=None, help="Override end date")
    p_res.add_argument("--expand-until-to-now", action="store_true", help="Drop saved until cap to include newer messages")
    p_res.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, phone, or label")

    p_search = sub.add_parser("search", help="Search non-ignored messages with date, sender, media, regex, and context filters")
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("--conversation", "-c", default=None)
    p_search.add_argument("--since", default=None)
    p_search.add_argument("--until", default=None)
    p_search.add_argument("--sender", default=None)
    p_search.add_argument("--has-media", action="store_true")
    p_search.add_argument("--regex", action="store_true")
    p_search.add_argument("--context", type=int, default=0, help="Surrounding messages before & after each match (0-10)")
    p_search.add_argument("--offset", type=int, default=0)
    p_search.add_argument("--limit", type=int, default=30)
    p_search.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, phone, or label")

    p_msgs = sub.add_parser("messages", help="Print messages from a conversation (supports date range)")
    p_msgs.add_argument("conversation")
    p_msgs.add_argument("--limit", type=int, default=20)
    p_msgs.add_argument("--since", default=None)
    p_msgs.add_argument("--until", default=None)
    p_msgs.add_argument("--media-only", action="store_true")
    p_msgs.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, phone, or label")

    # --- Sending / Linking / Companion ---
    p_ens = sub.add_parser("ensure-desktop", help="Detect if Signal Desktop is running and auto-start it in tray if closed")
    p_ens.add_argument("--wait", type=float, default=None, help="Max seconds to wait for WAL sync")
    p_ens.add_argument("--force", action="store_true", help="Ignore cooldown / ROSHI_SIGNAL_AUTO_START")

    sub.add_parser("send-status", help="Check signal-cli linking/sending status and Signal Desktop status")

    p_recv = sub.add_parser("receive-cli", help="Receive pending messages headlessly via signal-cli -o json receive")
    p_recv.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, label, or E.164 phone number")
    p_recv.add_argument("--timeout", type=int, default=3, help="Receive timeout in seconds")
    p_recv.add_argument("--include-outgoing", action="store_true")

    p_link = sub.add_parser("link", help="Link signal-cli as a Signal device (generates QR PNG + HTML)")
    p_link.add_argument("--name", default="Roshi-Signal-MCP")
    p_link.add_argument("--qr-out", default=None)
    p_link.add_argument("--open", action="store_true", help="Open the generated QR HTML page in your browser")
    p_link.add_argument("--wait", action="store_true", help="Wait for scan to finish before exiting")

    p_sync = sub.add_parser("sync", help="Sync contacts/groups in signal-cli")
    p_sync.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, label, or E.164 phone number")

    p_send = sub.add_parser("send", help="Send a Signal message via linked signal-cli")
    p_send.add_argument("recipient", help="Conversation name, phone (+1...), UUID, or groupId")
    p_send.add_argument("message", nargs="?", default="")
    p_send.add_argument("--attach", "-a", action="append", default=[])
    p_send.add_argument("--account", default=argparse.SUPPRESS, help="Account alias, label, or E.164 phone number")
    p_send.add_argument("--dry-run", action="store_true")

    # --- Privacy Policy (Lock / Ignore / Redact) ---
    p_pol = sub.add_parser("policy", help="Show, lock, or unlock the privacy policy")
    p_pol.add_argument("action", choices=["show", "lock", "unlock"])

    p_ign = sub.add_parser("ignore", help="Manage the strict ignore list")
    p_ign.add_argument("action", choices=["list", "add", "remove"])
    p_ign.add_argument("category", nargs="?", choices=["conversations", "senders", "keywords", "regexes"], default="conversations")
    p_ign.add_argument("value", nargs="?", default="")

    p_red = sub.add_parser("redact", help="Manage text/metadata redaction rules")
    p_red.add_argument(
        "action",
        choices=["list", "preset-on", "preset-off", "add-term", "remove-term", "add-regex", "remove-regex", "enable", "disable", "test"],
    )
    p_red.add_argument("arg1", nargs="?", default="")
    p_red.add_argument("arg2", nargs="?", default="")
    p_red.add_argument("--replacement", default="[REDACTED]")
    p_red.add_argument("--case-sensitive", action="store_true")
    p_red.add_argument("--whole-word", action="store_true")

    # --- Watch & Triggers ---
    p_watch = sub.add_parser("watch", help="Manage and run Signal watch/trigger rules")
    wsub = p_watch.add_subparsers(dest="wcmd", required=True)
    wsub.add_parser("list", help="List watch rules")
    wsub.add_parser("status", help="Show watcher cursor and recent events")

    pw_add = wsub.add_parser("add", help="Add a watch rule")
    pw_add.add_argument("--name", required=True)
    pw_add.add_argument("--conversation", default=None)
    pw_add.add_argument("--sender", default=None)
    pw_add.add_argument("--contains", default=None)
    pw_add.add_argument("--regex", default=None)
    pw_add.add_argument("--has-media", action="store_true")
    pw_add.add_argument("--include-outgoing", action="store_true")
    pw_add.add_argument("--cooldown", type=int, default=0)
    pw_add.add_argument("--reply", default=None, help="Auto-reply message template")
    pw_add.add_argument("--export-dir", default=None, help="Auto-export chat/media into this directory")
    pw_add.add_argument("--command", default=None, help="Shell command template to execute")
    pw_add.add_argument("--antigravity-prompt", default=None, help="Prompt template to launch an Antigravity conversation")
    pw_add.add_argument("--cadence", action="store_true", help="Register adaptive burst cadence in roshi-emissary-mcp")
    pw_add.add_argument("--auto-star", action="store_true", help="Star owning Antigravity conversation while rule is enabled")
    pw_add.add_argument("--conversation-id", default=None, help="Optional Antigravity conversation ID for --auto-star")
    pw_add.add_argument("--hot-conversation", action="store_true", help="Pin matched conversation in delta probes")

    pw_probe = wsub.add_parser("probe", help="Run a cheap SQLCipher watermark delta probe (Emissary-compatible JSON)")
    pw_probe.add_argument("--hot-conversation", action="append", dest="hot_conversations", default=[])
    pw_probe.add_argument("--force-all", action="store_true")
    pw_probe.add_argument("--advance-cursor", action="store_true")

    pw_en = wsub.add_parser("enable", help="Enable a watch rule")
    pw_en.add_argument("rule_id")
    pw_dis = wsub.add_parser("disable", help="Disable a watch rule")
    pw_dis.add_argument("rule_id")
    pw_del = wsub.add_parser("delete", help="Delete a watch rule")
    pw_del.add_argument("rule_id")

    pw_chk = wsub.add_parser("check", help="Print brand-new messages since last cursor")
    pw_chk.add_argument("--conversation", default=None)
    pw_chk.add_argument("--no-advance", action="store_true")
    pw_chk.add_argument("--include-outgoing", action="store_true")

    pw_once = wsub.add_parser("run-once", help="Evaluate all enabled watch rules once")
    pw_once.add_argument("--dry-run", action="store_true")

    pw_run = wsub.add_parser("run", help="Run the live foreground watcher daemon (Ctrl+C to stop)")
    pw_run.add_argument("--interval", type=float, default=3.0)

    pw_rst = wsub.add_parser("reset-cursor", help="Reset watch cursor to now or a specific timestamp")
    pw_rst.add_argument("--since", default=None)

    # --- Local-Only / Intranet (LAN) Hosting ---
    p_host = sub.add_parser("hosting", help="Manage Local-Only / Intranet (LAN) hosting, Sanctuary Dashboard, and Streamable HTTP MCP")
    hsub = p_host.add_subparsers(dest="hcmd", required=True)
    hsub.add_parser("status", help="Show safe hosting status (masked token preview only)")
    ph_start = hsub.add_parser("start", help="Start the Sanctuary Status & Hosting Dashboard server")
    ph_start.add_argument("--port", type=int, default=None, help=f"Dashboard port (default {DEFAULT_PORT})")
    ph_start.add_argument("--foreground", action="store_true", help="Run in foreground instead of detached background")
    hsub.add_parser("stop", help="Stop the Sanctuary Status & Hosting Dashboard server")
    ph_en = hsub.add_parser("enable-intranet", help="Enable opt-in Intranet (LAN) access with Bearer token auth")
    ph_en.add_argument("--no-auth", action="store_true", help="Disable Bearer auth (not recommended)")
    ph_en.add_argument("--port", type=int, default=None, help=f"Optional port override (default {DEFAULT_PORT})")
    hsub.add_parser("disable-intranet", help="Switch back to strictly local_only (127.0.0.1)")
    hsub.add_parser("rotate-token", help="Rotate the Intranet Bearer token (rsh_...)")
    ph_serve = hsub.add_parser("serve", help="Run the Sanctuary Dashboard (or Streamable HTTP MCP with --mcp-http) in foreground")
    ph_serve.add_argument("--port", type=int, default=None, help=f"Dashboard port (default {DEFAULT_PORT})")
    ph_serve.add_argument("--mcp-http", action="store_true", help="Also run MCP over Streamable HTTP for remote LAN clients")
    ph_serve.add_argument("--mcp-port", type=int, default=None, help=f"Streamable HTTP MCP port (default {DEFAULT_MCP_HTTP_PORT})")
    ph_serve.add_argument("--mcp-path", default="/mcp", help="Streamable HTTP MCP mount path (default /mcp)")
    ph_mcp = hsub.add_parser("serve-mcp-http", help="Run MCP server over Streamable HTTP transport")
    ph_mcp.add_argument("--port", type=int, default=None, help=f"Streamable HTTP MCP port (default {DEFAULT_MCP_HTTP_PORT})")
    ph_mcp.add_argument("--dashboard-port", type=int, default=None, help=f"Dashboard port (default {DEFAULT_PORT})")
    ph_mcp.add_argument("--path", default="/mcp", help="Streamable HTTP MCP mount path (default /mcp)")
    ph_mcp.add_argument("--no-dashboard", action="store_true", help="Do not start companion Sanctuary Dashboard")
    ph_open = hsub.add_parser("open-dashboard", help="Start the Sanctuary Dashboard if needed and open it as a native desktop app window")
    ph_open.add_argument("--port", type=int, default=None, help=f"Dashboard port (default {DEFAULT_PORT})")
    ph_open.add_argument("--no-prefer-installed", action="store_true", help="Open chromeless Edge/Chrome --app window instead of installed PWA/shortcut")
    ph_inst = hsub.add_parser("install-app", help="Install Roshi's Signal as a native local desktop app shortcut")
    ph_inst.add_argument("--port", type=int, default=None, help=f"Dashboard port (default {DEFAULT_PORT})")
    ph_inst.add_argument("--no-desktop-shortcut", action="store_true", help="Skip creating a Desktop shortcut")

    p_smcp = sub.add_parser("serve-mcp-http", help="Run MCP server over Streamable HTTP transport (alias for hosting serve-mcp-http)")
    p_smcp.add_argument("--port", type=int, default=None, help=f"Streamable HTTP MCP port (default {DEFAULT_MCP_HTTP_PORT})")
    p_smcp.add_argument("--dashboard-port", type=int, default=None, help=f"Dashboard port (default {DEFAULT_PORT})")
    p_smcp.add_argument("--path", default="/mcp", help="Streamable HTTP MCP mount path (default /mcp)")
    p_smcp.add_argument("--no-dashboard", action="store_true", help="Do not start companion Sanctuary Dashboard")

    args = parser.parse_args(argv)
    policy = PrivacyPolicy()
    account_store = SignalAccountStore()

    signal_dir = args.signal_dir
    if signal_dir is None and args.cmd in ("list", "export", "resume-export", "search", "messages", "watch", "ensure-desktop"):
        signal_dir = account_store.resolve_desktop_dir(args.account)

    db = SignalDesktopDB(signal_dir, policy=policy)
    sender = SignalSender(desktop_db=db, account_store=account_store)
    watcher = WatchEngine(db=db, sender=sender, policy=policy)

    if args.cmd == "accounts":
        ac = args.acmd
        if ac == "list":
            discovered = None
            try:
                discovered = sender.list_accounts()
            except Exception:
                discovered = None
            print(json.dumps(account_store.list_accounts(discovered_cli_accounts=discovered), indent=2, ensure_ascii=False))
        elif ac == "add":
            prof = account_store.upsert_account(
                alias=args.alias,
                phone=args.phone,
                signal_desktop_dir=args.profile_signal_dir,
                labels=args.label,
                notes=args.notes,
                make_default=args.make_default,
            )
            print(
                json.dumps(
                    {
                        "action": "add",
                        "account": prof.to_dict(),
                        "default_account": account_store.default_account,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif ac == "default":
            prof = account_store.set_default_account(args.account_selector)
            print(
                json.dumps(
                    {
                        "action": "set_default",
                        "account": prof.to_dict(),
                        "default_account": account_store.default_account,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif ac == "label":
            prof = account_store.add_label(args.account_selector, args.label)
            print(
                json.dumps(
                    {
                        "action": "add_label",
                        "account": prof.to_dict(),
                        "default_account": account_store.default_account,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif ac == "unlabel":
            prof = account_store.remove_label(args.account_selector, args.label)
            print(
                json.dumps(
                    {
                        "action": "remove_label",
                        "account": prof.to_dict(),
                        "default_account": account_store.default_account,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif ac == "remove":
            res = account_store.remove_account(args.account_selector)
            print(json.dumps({"action": "remove", **res}, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "list":
        convs = db.list_conversations(search=args.search, conv_type=args.type, limit=args.limit)
        if args.as_json:
            print(json.dumps(convs, indent=2, ensure_ascii=False))
        else:
            for c in convs:
                print(
                    f"[{c['type'] or '?':7}] {c['name']} | msgs={c['messageCount']} "
                    f"| media={c['localAttachmentCount']}/{c['attachmentCount']} | last={c['lastActivity']}"
                )
        return 0

    if args.cmd == "export":
        res = export_conversation(
            db=db,
            conversation=args.conversation,
            output_dir=args.output,
            since=args.since,
            until=args.until,
            include_media=not args.no_media,
            media_only=args.media_only,
            formats=[f.strip() for f in args.formats.split(",") if f.strip()],
            skip_existing=not args.overwrite,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "resume-export":
        res = resume_export(
            db=db,
            output_dir=args.output_dir,
            since=args.since,
            until=args.until,
            expand_until_to_now=args.expand_until_to_now,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "search":
        res = db.search_messages(
            args.query,
            conversation=args.conversation,
            limit=args.limit,
            since=args.since,
            until=args.until,
            sender=args.sender,
            has_media=args.has_media,
            regex=args.regex,
            context_messages=args.context,
            offset=args.offset,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "messages":
        res = db.get_messages(
            args.conversation,
            limit=args.limit,
            since=args.since,
            until=args.until,
            has_media=args.media_only,
        )
        res["messages"] = strip_internal_fields(res["messages"])
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "ensure-desktop":
        print(
            json.dumps(
                ensure_signal_desktop_running(
                    signal_dir=db.signal_dir,
                    sync_wait_seconds=args.wait,
                    force=args.force,
                ),
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    if args.cmd == "receive-cli":
        print(
            json.dumps(
                sender.receive_cli_messages(
                    account=args.account,
                    receive_timeout=args.timeout,
                    include_outgoing=args.include_outgoing,
                ),
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    if args.cmd == "send-status":
        print(json.dumps(sender.get_status(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "link":
        res = sender.start_linking(
            device_name=args.name,
            qr_output_path=args.qr_out,
            open_browser=args.open,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        if args.wait and sender._active_link is not None:
            print("Waiting for phone scan...", file=sys.stderr)
            sender._active_link._thread.join()
            print(json.dumps(sender.get_status(), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "sync":
        print(json.dumps(sender.sync_account(account=args.account), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "send":
        res = sender.send_message(
            recipient=args.recipient,
            message=args.message,
            attachments=args.attach,
            account=args.account,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "policy":
        if args.action == "show":
            print(json.dumps(policy.get_summary(), indent=2, ensure_ascii=False))
        elif args.action == "lock":
            print(json.dumps(policy.set_locked(True), indent=2, ensure_ascii=False))
        elif args.action == "unlock":
            print(json.dumps(policy.set_locked(False), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "ignore":
        if args.action == "list":
            print(json.dumps(policy.get_summary()["ignore"], indent=2, ensure_ascii=False))
        elif args.action == "add":
            print(json.dumps(policy.add_ignore(args.category, args.value), indent=2, ensure_ascii=False))
        elif args.action == "remove":
            # CLI operator is allowed to edit even if locked via CLI
            print(json.dumps(policy.remove_ignore(args.category, args.value, allow_when_locked=True), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "redact":
        act = args.action
        if act == "list":
            print(json.dumps(policy.get_summary()["redaction"], indent=2, ensure_ascii=False))
        elif act == "preset-on":
            print(json.dumps(policy.enable_redaction_preset(args.arg1), indent=2, ensure_ascii=False))
        elif act == "preset-off":
            print(json.dumps(policy.disable_redaction_preset(args.arg1, allow_when_locked=True), indent=2, ensure_ascii=False))
        elif act == "add-term":
            print(json.dumps(policy.add_redaction_term(args.arg1, args.replacement, args.case_sensitive, args.whole_word), indent=2, ensure_ascii=False))
        elif act == "remove-term":
            print(json.dumps(policy.remove_redaction_term(args.arg1, allow_when_locked=True), indent=2, ensure_ascii=False))
        elif act == "add-regex":
            print(json.dumps(policy.add_redaction_regex(args.arg1, args.arg2, args.replacement, args.case_sensitive), indent=2, ensure_ascii=False))
        elif act == "remove-regex":
            print(json.dumps(policy.remove_redaction_regex(args.arg1, allow_when_locked=True), indent=2, ensure_ascii=False))
        elif act == "enable":
            print(json.dumps(policy.set_redaction_enabled(True, allow_when_locked=True), indent=2, ensure_ascii=False))
        elif act == "disable":
            print(json.dumps(policy.set_redaction_enabled(False, allow_when_locked=True), indent=2, ensure_ascii=False))
        elif act == "test":
            red, hits = policy.redact_text(args.arg1)
            print(json.dumps({"ignored": policy.is_text_ignored(args.arg1), "hits": hits, "redacted": red}, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "watch":
        wc = args.wcmd
        if wc == "list":
            print(json.dumps(watcher.list_rules(), indent=2, ensure_ascii=False))
        elif wc == "status":
            print(json.dumps(watcher.get_status(), indent=2, ensure_ascii=False))
        elif wc == "add":
            actions = []
            if args.reply:
                actions.append({"type": "reply", "message": args.reply})
            if args.export_dir:
                actions.append({"type": "export", "outputDir": args.export_dir})
            if args.command:
                actions.append({"type": "command", "command": args.command})
            if args.antigravity_prompt:
                actions.append({"type": "antigravity_task", "prompt": args.antigravity_prompt})
            if not actions:
                parser.error("Provide at least one action: --reply, --export-dir, --command, or --antigravity-prompt")
            rule = watcher.add_rule(
                name=args.name,
                actions=actions,
                conversation=args.conversation,
                sender=args.sender,
                contains=args.contains,
                regex=args.regex,
                has_media=args.has_media,
                include_outgoing=args.include_outgoing,
                cooldown_seconds=args.cooldown,
                cadence=bool(args.cadence),
                auto_star=bool(args.auto_star),
                conversation_id=args.conversation_id,
                hot_conversation=bool(args.hot_conversation),
            )
            print(json.dumps(rule, indent=2, ensure_ascii=False))
        elif wc == "probe":
            res = watcher.delta_probe(
                hot_conversations=args.hot_conversations or None,
                force_all=bool(args.force_all),
                advance_cursor=bool(args.advance_cursor),
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res.get("status") == "ok" else 1
        elif wc == "enable":
            print(json.dumps(watcher.set_rule_enabled(args.rule_id, True), indent=2, ensure_ascii=False))
        elif wc == "disable":
            print(json.dumps(watcher.set_rule_enabled(args.rule_id, False), indent=2, ensure_ascii=False))
        elif wc == "delete":
            print(json.dumps(watcher.delete_rule(args.rule_id), indent=2, ensure_ascii=False))
        elif wc == "check":
            print(
                json.dumps(
                    watcher.check_new_messages(
                        conversation=args.conversation,
                        advance_cursor=not args.no_advance,
                        include_outgoing=args.include_outgoing,
                    ),
                    indent=2,
                    ensure_ascii=False,
                )
            )
        elif wc == "run-once":
            print(json.dumps(watcher.run_once(dry_run=args.dry_run), indent=2, ensure_ascii=False))
        elif wc == "reset-cursor":
            print(json.dumps(watcher.reset_cursor(since=args.since), indent=2, ensure_ascii=False))
        elif wc == "run":
            print(f"Watching Signal Desktop every {args.interval}s (Ctrl+C to stop)...", file=sys.stderr)
            watcher.start_background(poll_interval=args.interval)
            try:
                while True:
                    time.sleep(1.0)
            except KeyboardInterrupt:
                watcher.stop_background()
                print("Watcher stopped.", file=sys.stderr)
        return 0

    if args.cmd == "hosting":
        mgr = get_hosting_manager()
        hc = args.hcmd
        if hc == "status":
            print(json.dumps(mgr.status(), indent=2, ensure_ascii=False))
            return 0
        if hc == "enable-intranet":
            print(json.dumps(mgr.enable_intranet(require_auth=not args.no_auth, port=args.port), indent=2, ensure_ascii=False))
            return 0
        if hc == "disable-intranet":
            print(json.dumps(mgr.disable_intranet(), indent=2, ensure_ascii=False))
            return 0
        if hc == "rotate-token":
            print(json.dumps(mgr.rotate_token(), indent=2, ensure_ascii=False))
            return 0
        if hc == "stop":
            print(json.dumps(mgr.stop(), indent=2, ensure_ascii=False))
            return 0
        if hc == "start":
            if args.foreground:
                mgr.serve_forever(port=args.port)
                return 0
            print(json.dumps(mgr.start_background_process(port=args.port), indent=2, ensure_ascii=False))
            return 0
        if hc == "serve":
            if args.mcp_http:
                from .server import mcp

                mgr.serve_mcp_http(
                    mcp,
                    port=args.mcp_port,
                    dashboard_port=args.port,
                    streamable_http_path=args.mcp_path,
                    start_dashboard=True,
                )
            else:
                mgr.serve_forever(port=args.port)
            return 0
        if hc == "serve-mcp-http":
            from .server import mcp

            mgr.serve_mcp_http(
                mcp,
                port=args.port,
                dashboard_port=args.dashboard_port,
                streamable_http_path=args.path,
                start_dashboard=not args.no_dashboard,
            )
            return 0
        if hc == "open-dashboard":
            print(
                json.dumps(
                    open_dashboard_window(
                        port=args.port,
                        prefer_installed=not args.no_prefer_installed,
                    ),
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
        if hc == "install-app":
            print(
                json.dumps(
                    install_local_desktop_app(
                        port=args.port if args.port is not None else mgr.load_config().port,
                        state_dir=mgr.state_dir,
                        create_desktop_shortcut=not args.no_desktop_shortcut,
                    ),
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0

    if args.cmd == "serve-mcp-http":
        from .server import mcp

        get_hosting_manager().serve_mcp_http(
            mcp,
            port=args.port,
            dashboard_port=args.dashboard_port,
            streamable_http_path=args.path,
            start_dashboard=not args.no_dashboard,
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
