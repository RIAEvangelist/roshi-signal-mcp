"""Standalone CLI for Signal Desktop exporting, searching, linking, and sending."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .desktop_db import SignalDesktopDB, strip_internal_fields
from .exporter import export_conversation
from .sender import SignalSender


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="signal-mcp-cli",
        description="Export Signal Desktop chats & decrypted media, search messages, and send via signal-cli.",
    )
    parser.add_argument("--signal-dir", default=None, help="Override Signal Desktop data directory")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List Signal Desktop conversations")
    p_list.add_argument("--search", "-s", default=None)
    p_list.add_argument("--type", choices=["group", "private"], default=None)
    p_list.add_argument("--limit", type=int, default=50)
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

    p_search = sub.add_parser("search", help="Search messages")
    p_search.add_argument("query")
    p_search.add_argument("--conversation", "-c", default=None)
    p_search.add_argument("--limit", type=int, default=30)

    p_msgs = sub.add_parser("messages", help="Print recent messages from a conversation")
    p_msgs.add_argument("conversation")
    p_msgs.add_argument("--limit", type=int, default=20)
    p_msgs.add_argument("--since", default=None)
    p_msgs.add_argument("--media-only", action="store_true")

    sub.add_parser("send-status", help="Check signal-cli linking/sending status")

    p_link = sub.add_parser("link", help="Link signal-cli as a Signal device (generates QR PNG + HTML)")
    p_link.add_argument("--name", default="Antigravity-Signal-MCP")
    p_link.add_argument("--qr-out", default=None)
    p_link.add_argument("--open", action="store_true", help="Open the generated QR HTML page in your browser")
    p_link.add_argument("--wait", action="store_true", help="Wait for scan to finish before exiting")

    p_sync = sub.add_parser("sync", help="Sync contacts/groups in signal-cli")
    p_sync.add_argument("--account", default=None)

    p_send = sub.add_parser("send", help="Send a Signal message via linked signal-cli")
    p_send.add_argument("recipient", help="Conversation name, phone (+1...), UUID, or groupId")
    p_send.add_argument("message", nargs="?", default="")
    p_send.add_argument("--attach", "-a", action="append", default=[])
    p_send.add_argument("--account", default=None)
    p_send.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    db = SignalDesktopDB(args.signal_dir)
    sender = SignalSender(desktop_db=db)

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

    if args.cmd == "search":
        res = db.search_messages(args.query, conversation=args.conversation, limit=args.limit)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "messages":
        res = db.get_messages(
            args.conversation,
            limit=args.limit,
            since=args.since,
            has_media=args.media_only,
        )
        res["messages"] = strip_internal_fields(res["messages"])
        print(json.dumps(res, indent=2, ensure_ascii=False))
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

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
