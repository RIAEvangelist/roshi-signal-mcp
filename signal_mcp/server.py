"""Antigravity / MCP 2.x Server for Signal Desktop export, reading, and sending."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from .desktop_db import SignalDesktopDB, strip_internal_fields
from .exporter import export_conversation as run_export
from .sender import SignalSender

db = SignalDesktopDB()
sender = SignalSender(desktop_db=db)

mcp = MCPServer(
    name="signal-mcp",
    instructions=(
        "Read, search, and export Signal Desktop conversations and decrypted media attachments "
        "(live, read-only), and optionally send Signal messages/media via linked signal-cli."
    ),
)


@mcp.tool(
    description=(
        "List Signal Desktop conversations (chats and groups) ordered by most recent activity, "
        "including message counts and local attachment counts."
    )
)
def list_conversations(
    search: str | None = None,
    conv_type: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List conversations from Signal Desktop.

    Args:
        search: Optional case-insensitive filter matched against chat name, phone number, or ID.
        conv_type: Optional filter: 'group' or 'private'.
        limit: Max conversations to return (default 50).
    """
    return db.list_conversations(search=search, conv_type=conv_type, limit=limit)


@mcp.tool(
    description=(
        "Fetch messages from a Signal Desktop conversation (matched by name, ID, groupId, or phone). "
        "Includes sender names, timestamps, expanded long messages, quotes, reactions, and attachment metadata."
    )
)
def get_messages(
    conversation: str,
    limit: int = 50,
    since: str | None = None,
    until: str | None = None,
    has_media: bool = False,
    search: str | None = None,
    ascending: bool = False,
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
    """
    result = db.get_messages(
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
    description="Search Signal Desktop messages across all chats or within a specific chat."
)
def search_messages(
    query: str,
    conversation: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Search message text, captions, and attachment filenames.

    Args:
        query: Case-insensitive search string.
        conversation: Optional conversation name/ID to restrict search.
        limit: Max matching messages (default 50).
    """
    return db.search_messages(query=query, conversation=conversation, limit=limit)


@mcp.tool(
    description=(
        "Export a Signal Desktop conversation and decrypt all local media attachments (images, PDFs, "
        "videos, documents) into a folder with JSON, Markdown, and a searchable HTML gallery. "
        "Supports incremental syncing via skip_existing=True and optional since/until date filters."
    )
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
    """
    return run_export(
        db=db,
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
    description=(
        "Decrypt and save a single attachment from a Signal message by message_id so it can be "
        "opened or inspected directly."
    )
)
def extract_attachment(
    message_id: str,
    attachment_index: int = 0,
    output_path: str | None = None,
) -> dict[str, Any]:
    """Decrypt a single message attachment to disk.

    Args:
        message_id: The Signal message ID returned by get_messages or search_messages.
        attachment_index: Zero-based attachment index within the message (default 0).
        output_path: Optional destination file or directory path (defaults to temp folder).
    """
    return db.extract_attachment(
        message_id=message_id,
        attachment_index=attachment_index,
        output_path=output_path,
    )


@mcp.tool(
    description=(
        "Check whether signal-cli is installed and linked to a Signal account so messages can be sent."
    )
)
def signal_send_status() -> dict[str, Any]:
    """Return signal-cli installation status, linked accounts, and active linking session info."""
    return sender.get_status()


@mcp.tool(
    description=(
        "Start linking signal-cli as a Signal linked device (just like Signal Desktop). "
        "Returns a linking URI and saves a scannable QR code PNG and browser-ready HTML page "
        "for the user to scan in Signal -> Settings -> Linked Devices -> Link New Device."
    )
)
def link_signal_device(
    device_name: str = "Antigravity-Signal-MCP",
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
    description=(
        "Sync contacts and groups from your primary Signal phone to signal-cli after linking."
    )
)
def sync_signal_account(account: str | None = None, receive_timeout: int = 3) -> dict[str, Any]:
    """Run sendSyncRequest + receive on signal-cli to populate group and contact metadata."""
    return sender.sync_account(account=account, receive_timeout=receive_timeout)


@mcp.tool(
    description=(
        "Send a Signal text message and/or file attachments to a person or group via linked signal-cli. "
        "Recipient can be a conversation name (e.g. 'Family Chat'), an E.164 phone number (+1...), "
        "a UUID, or a base64 Signal group ID."
    )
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
        attachments: Optional list of local Windows file paths to attach.
        account: Optional sender phone number (defaults to first linked signal-cli account).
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


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
