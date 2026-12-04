"""Conversation & media exporter for Signal Desktop.

Supports:
- Full and incremental exports (skip_existing + manifest.json)
- Decrypted media saved with chronological, collision-free filenames and original mtime
- JSON transcript, Markdown transcript, and standalone searchable HTML gallery
- Detailed reporting of locally available vs. not-yet-downloaded attachments
"""

from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .desktop_db import SignalDesktopDB, format_timestamp, guess_extension, strip_internal_fields

DEFAULT_EXPORT_ROOT = Path(
    os.environ.get("SIGNAL_EXPORT_DIR") or (Path.home() / "SignalExports")
)


def _slugify(text: str, max_len: int = 32) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", (text or "").strip()).strip("_.-")
    return (s[:max_len] or "item")


def _build_media_filename(msg: dict[str, Any], att: dict[str, Any]) -> str:
    ts_ms = msg.get("timestampMs") or 0
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone()
    date_prefix = dt.strftime("%Y-%m-%d_%H%M%S")
    sender_slug = _slugify(msg.get("sender", "unknown"), max_len=20)
    short_id = _slugify(str(msg.get("id", "msg"))[-8:], max_len=8)
    idx = att.get("index", 0)
    ext = guess_extension(att.get("contentType"), att.get("fileName"))

    orig = att.get("fileName")
    if orig:
        stem = _slugify(Path(orig).stem, max_len=30)
        return f"{date_prefix}_{sender_slug}_{short_id}_{idx}_{stem}{ext}"
    return f"{date_prefix}_{sender_slug}_{short_id}_{idx}{ext}"


def _render_markdown(conv: dict[str, Any], messages: list[dict[str, Any]], missing: list[dict[str, Any]]) -> str:
    lines = [
        f"# Signal Export: {conv['name']}",
        "",
        f"- **Conversation ID**: `{conv['id']}`",
        f"- **Type**: `{conv.get('type')}`",
        f"- **Exported At**: {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- **Messages**: {len(messages)}",
        "",
        "---",
        "",
    ]
    for m in messages:
        lines.append(f"### {m['timestamp'] or ''} — {m['sender']}")
        if m.get("quote") and m["quote"].get("text"):
            q = m["quote"]
            lines.append(f"> *{q.get('author', '')}*: {q.get('text', '')}")
            lines.append("")
        if m.get("body"):
            lines.append(m["body"])
            lines.append("")
        for a in m.get("attachments", []):
            rel = a.get("exportedRelPath")
            cap = a.get("caption") or a.get("fileName") or a.get("contentType") or "attachment"
            if rel:
                ctype = (a.get("contentType") or "").lower()
                if ctype.startswith("image/"):
                    lines.append(f"![{cap}]({rel})")
                else:
                    lines.append(f"[{cap}]({rel})")
                if a.get("caption"):
                    lines.append(f"*Caption:* {a['caption']}")
            else:
                reason = "pending download" if a.get("pending") else (a.get("error") or "not downloaded locally")
                lines.append(f"- *(Attachment unavailable locally: {cap} — {reason})*")
            lines.append("")
        if m.get("reactions"):
            rx = " ".join(f"{r['emoji']} ({r['from']})" for r in m["reactions"])
            lines.append(f"*Reactions:* {rx}")
            lines.append("")

    if missing:
        lines.extend(["---", "", f"## Undownloaded Attachments ({len(missing)})", ""])
        for item in missing:
            lines.append(
                f"- `{item['timestamp']}` ({item['sender']}): {item.get('contentType')} "
                f"— status: `{item['status']}`"
            )
    return "\n".join(lines) + "\n"


def _render_html(conv: dict[str, Any], messages: list[dict[str, Any]], missing: list[dict[str, Any]]) -> str:
    title = html.escape(f"Signal Export — {conv['name']}")
    cards = []
    media_count = 0
    for m in messages:
        body_html = html.escape(m.get("body") or "").replace("\n", "<br>")
        att_parts = []
        for a in m.get("attachments", []):
            rel = a.get("exportedRelPath")
            ctype = (a.get("contentType") or "").lower()
            cap = html.escape(a.get("caption") or a.get("fileName") or "")
            if rel:
                media_count += 1
                rel_esc = html.escape(rel)
                if ctype.startswith("image/"):
                    att_parts.append(
                        f'<div class="att"><a href="{rel_esc}" target="_blank">'
                        f'<img loading="lazy" src="{rel_esc}" alt="{cap}"></a>'
                        f'<div class="cap">{cap or html.escape(Path(rel).name)}</div></div>'
                    )
                elif ctype.startswith("video/"):
                    att_parts.append(
                        f'<div class="att"><video controls preload="metadata" src="{rel_esc}"></video>'
                        f'<div class="cap">{cap or html.escape(Path(rel).name)}</div></div>'
                    )
                else:
                    att_parts.append(
                        f'<div class="att"><a class="file" href="{rel_esc}" target="_blank">'
                        f'📄 {cap or html.escape(Path(rel).name)}</a></div>'
                    )
            else:
                reason = "pending" if a.get("pending") else (a.get("error") or "not downloaded")
                att_parts.append(
                    f'<div class="att missing">Unavailable locally ({html.escape(str(ctype))}: {html.escape(str(reason))})</div>'
                )

        role_cls = "outgoing" if m.get("type") == "outgoing" else "incoming"
        search_text = html.escape(
            f"{m.get('timestamp','')} {m.get('sender','')} {m.get('body','')} "
            + " ".join((a.get("caption") or "") + " " + (a.get("fileName") or "") for a in m.get("attachments", []))
        ).lower()
        has_media_attr = "1" if any(a.get("exportedRelPath") for a in m.get("attachments", [])) else "0"
        cards.append(
            f'<article class="msg {role_cls}" data-search="{search_text}" data-media="{has_media_attr}">'
            f'<header><span class="sender">{html.escape(m["sender"])}</span>'
            f'<time>{html.escape(m["timestamp"] or "")}</time></header>'
            + (f'<div class="body">{body_html}</div>' if body_html else "")
            + (f'<div class="atts">{"".join(att_parts)}</div>' if att_parts else "")
            + "</article>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --bg:#0f1419; --card:#19212a; --out:#1b3352; --fg:#e7edf5; --muted:#93a4b8; --border:#273444; --accent:#3a86ff; }}
@media (prefers-color-scheme: light) {{
  :root {{ --bg:#f5f7fa; --card:#ffffff; --out:#e3f0ff; --fg:#141a21; --muted:#5a6978; --border:#dce3ec; --accent:#2563eb; }}
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif; background:var(--bg); color:var(--fg); }}
.top {{ position:sticky; top:0; z-index:10; background:var(--card); border-bottom:1px solid var(--border); padding:14px 20px; display:flex; gap:12px; flex-wrap:wrap; align-items:center; }}
.top h1 {{ margin:0; font-size:18px; }}
.meta {{ color:var(--muted); font-size:13px; }}
.controls {{ margin-left:auto; display:flex; gap:10px; align-items:center; }}
input[type=search] {{ padding:7px 10px; border-radius:8px; border:1px solid var(--border); background:var(--bg); color:var(--fg); min-width:220px; }}
label {{ font-size:13px; color:var(--muted); display:flex; gap:6px; align-items:center; cursor:pointer; }}
main {{ max-width:960px; margin:20px auto; padding:0 16px 40px; display:flex; flex-direction:column; gap:12px; }}
.msg {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:12px 14px; }}
.msg.outgoing {{ background:var(--out); }}
.msg header {{ display:flex; justify-content:space-between; gap:12px; margin-bottom:6px; font-size:12px; color:var(--muted); }}
.sender {{ font-weight:600; color:var(--fg); }}
.body {{ margin-bottom:8px; white-space:pre-wrap; word-break:break-word; }}
.atts {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(220px, 1fr)); gap:10px; }}
.att img, .att video {{ width:100%; max-height:360px; object-fit:contain; border-radius:8px; background:#0002; border:1px solid var(--border); }}
.att .cap {{ font-size:12px; color:var(--muted); margin-top:4px; word-break:break-all; }}
.att .file {{ display:inline-block; padding:8px 10px; border:1px solid var(--border); border-radius:8px; color:var(--accent); text-decoration:none; }}
.att.missing {{ font-size:12px; color:var(--muted); font-style:italic; padding:8px; border:1px dashed var(--border); border-radius:8px; }}
.hidden {{ display:none !important; }}
</style>
</head>
<body>
<div class="top">
  <div>
    <h1>{title}</h1>
    <div class="meta">{len(messages)} messages · {media_count} exported media files · {len(missing)} unavailable locally</div>
  </div>
  <div class="controls">
    <input id="q" type="search" placeholder="Filter messages / filenames...">
    <label><input id="mediaOnly" type="checkbox"> Media only</label>
  </div>
</div>
<main>
{"".join(cards)}
</main>
<script>
const q = document.getElementById('q');
const mo = document.getElementById('mediaOnly');
const msgs = [...document.querySelectorAll('.msg')];
function filter() {{
  const term = q.value.trim().toLowerCase();
  const only = mo.checked;
  for (const el of msgs) {{
    const okText = !term || el.dataset.search.includes(term);
    const okMedia = !only || el.dataset.media === '1';
    el.classList.toggle('hidden', !(okText && okMedia));
  }}
}}
q.addEventListener('input', filter);
mo.addEventListener('change', filter);
</script>
</body>
</html>
"""


def _write_manifest(manifest_path: Path, payload: dict[str, Any]) -> None:
    tmp = manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(manifest_path)


def export_conversation(
    db: SignalDesktopDB,
    conversation: str,
    output_dir: str | Path | None = None,
    since: str | int | None = None,
    until: str | int | None = None,
    include_media: bool = True,
    media_only: bool = False,
    formats: list[str] | tuple[str, ...] = ("json", "markdown", "html"),
    skip_existing: bool = True,
) -> dict[str, Any]:
    """Export messages and decrypted media for a conversation (crash-safe & resumable)."""
    data = db.get_messages(
        conversation=conversation,
        limit=None,
        since=since,
        until=until,
        has_media=media_only,
        ascending=True,
        include_system=False,
    )
    conv = data["conversation"]
    messages = data["messages"]
    privacy_stats = data.get("privacy", {"ignoredMessagesOmitted": 0, "redactionsApplied": 0})

    if output_dir is None:
        out_path = DEFAULT_EXPORT_ROOT / _slugify(conv["name"], max_len=60)
    else:
        out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    media_dir = out_path / "media"
    if include_media:
        media_dir.mkdir(parents=True, exist_ok=True)
        # Clean up any leftover .part files from a previously interrupted export
        for part_file in media_dir.glob("*.part"):
            try:
                part_file.unlink()
            except OSError:
                pass

    manifest_path = out_path / "manifest.json"
    prev_manifest: dict[str, Any] = {}
    if manifest_path.exists():
        try:
            prev_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            prev_manifest = {}

    was_interrupted = bool(prev_manifest.get("inProgress", False))
    prev_exported_map: dict[str, str] = dict(prev_manifest.get("exportedFiles", {}))
    prev_missing_keys: set[str] = set(prev_manifest.get("missingAttachmentKeys", []))
    prev_message_ids: set[str] = set(prev_manifest.get("exportedMessageIds", []))

    exported_map: dict[str, str] = dict(prev_exported_map)
    fmt_list = [f.lower().strip() for f in formats]

    # Checkpoint: mark export in-progress before decrypting media
    _write_manifest(
        manifest_path,
        {
            "version": 2,
            "inProgress": True,
            "conversation": conv,
            "options": {
                "since": since,
                "until": until,
                "includeMedia": include_media,
                "mediaOnly": media_only,
                "formats": fmt_list,
            },
            "startedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
            "exportedFiles": exported_map,
            "exportedMessageIds": list(prev_message_ids),
            "missingAttachmentKeys": list(prev_missing_keys),
        },
    )

    new_files: list[str] = []
    backfilled_previously_missing: list[str] = []
    repaired_missing_on_disk: list[str] = []
    skipped_existing = 0
    missing_local: list[dict[str, Any]] = []
    missing_keys: list[str] = []
    failed_media: list[dict[str, Any]] = []
    total_attachments = 0

    for msg in messages:
        for att in msg.get("attachments", []):
            total_attachments += 1
            raw_att = att.get("_raw", {})
            att_key = f"{msg['id']}:{att['index']}"
            fname = _build_media_filename(msg, att)
            dest = media_dir / fname
            rel_posix = f"media/{fname}"

            if not include_media:
                continue

            if att.get("blockedByRedaction"):
                missing_keys.append(att_key)
                missing_local.append(
                    {
                        "messageId": msg["id"],
                        "attachmentIndex": att["index"],
                        "timestamp": msg["timestamp"],
                        "sender": msg["sender"],
                        "contentType": att.get("contentType"),
                        "fileName": att.get("fileName"),
                        "caption": att.get("caption"),
                        "status": "blocked_by_redaction_policy",
                    }
                )
                continue

            if not att.get("availableLocally"):
                missing_keys.append(att_key)
                status = (
                    "pending"
                    if att.get("pending")
                    else (f"error:{att.get('error')}" if att.get("error") else "not_downloaded_locally")
                )
                missing_local.append(
                    {
                        "messageId": msg["id"],
                        "attachmentIndex": att["index"],
                        "timestamp": msg["timestamp"],
                        "sender": msg["sender"],
                        "contentType": att.get("contentType"),
                        "fileName": att.get("fileName"),
                        "caption": att.get("caption"),
                        "status": status,
                    }
                )
                continue

            # Verify existing file is present and non-empty (and matches expected size if known)
            expected_size = att.get("size")
            file_intact = dest.exists() and dest.stat().st_size > 0 and (
                not isinstance(expected_size, int) or expected_size <= 0 or dest.stat().st_size == expected_size
            )
            if skip_existing and file_intact:
                att["exportedRelPath"] = rel_posix
                att["exportedPath"] = str(dest)
                exported_map[att_key] = rel_posix
                skipped_existing += 1
                continue

            was_in_prev_manifest = att_key in prev_exported_map
            was_previously_missing = att_key in prev_missing_keys

            try:
                plaintext = db.decrypt_attachment_bytes(raw_att)
                # Atomic write via .part file so interruption never leaves corrupt media
                part_dest = dest.with_name(dest.name + ".part")
                part_dest.write_bytes(plaintext)
                part_dest.replace(dest)
                if msg.get("timestampMs"):
                    ts_sec = msg["timestampMs"] / 1000.0
                    try:
                        os.utime(dest, (ts_sec, ts_sec))
                    except OSError:
                        pass
                att["exportedRelPath"] = rel_posix
                att["exportedPath"] = str(dest)
                exported_map[att_key] = rel_posix
                new_files.append(str(dest))
                if was_previously_missing:
                    backfilled_previously_missing.append(str(dest))
                elif was_in_prev_manifest and not file_intact:
                    repaired_missing_on_disk.append(str(dest))
            except Exception as exc:
                missing_keys.append(att_key)
                failed_media.append(
                    {
                        "messageId": msg["id"],
                        "attachmentIndex": att["index"],
                        "timestamp": msg["timestamp"],
                        "error": str(exc),
                    }
                )

    clean_messages = strip_internal_fields(messages)
    fmt_set = set(fmt_list)
    written_reports: list[str] = []

    if "json" in fmt_set:
        json_path = out_path / "messages.json"
        payload = {
            "conversation": conv,
            "exportedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
            "filter": {"since": since, "until": until, "mediaOnly": media_only},
            "summary": {
                "messageCount": len(clean_messages),
                "totalAttachments": total_attachments,
                "exportedMediaCount": len(new_files) + skipped_existing,
                "missingLocalCount": len(missing_local),
                "failedCount": len(failed_media),
            },
            "privacy": {
                **privacy_stats,
                "note": "Redaction applies to text, quotes, captions, and filenames; binary images/PDFs are not OCR-redacted.",
            },
            "messages": clean_messages,
            "missingAttachments": missing_local,
            "failedAttachments": failed_media,
        }
        tmp_j = json_path.with_suffix(".json.tmp")
        tmp_j.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_j.replace(json_path)
        written_reports.append(str(json_path))

    if "markdown" in fmt_set or "md" in fmt_set:
        md_path = out_path / "chat.md"
        tmp_m = md_path.with_suffix(".md.tmp")
        tmp_m.write_text(_render_markdown(conv, clean_messages, missing_local), encoding="utf-8")
        tmp_m.replace(md_path)
        written_reports.append(str(md_path))

    if "html" in fmt_set:
        html_path = out_path / "index.html"
        tmp_h = html_path.with_suffix(".html.tmp")
        tmp_h.write_text(_render_html(conv, clean_messages, missing_local), encoding="utf-8")
        tmp_h.replace(html_path)
        written_reports.append(str(html_path))

    last_ts = max((m["timestampMs"] for m in clean_messages if m.get("timestampMs")), default=None)
    first_ts = min((m["timestampMs"] for m in clean_messages if m.get("timestampMs")), default=None)
    current_msg_ids = [m["id"] for m in clean_messages]
    new_messages_added = sum(1 for mid in current_msg_ids if mid not in prev_message_ids)

    manifest = {
        "version": 2,
        "inProgress": False,
        "conversation": conv,
        "options": {
            "since": since,
            "until": until,
            "includeMedia": include_media,
            "mediaOnly": media_only,
            "formats": fmt_list,
        },
        "lastExportedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "lastMessageTimestampMs": last_ts,
        "lastMessageTimestamp": format_timestamp(last_ts),
        "exportedFiles": exported_map,
        "exportedMessageIds": current_msg_ids,
        "missingAttachmentKeys": missing_keys,
        "missingLocalCount": len(missing_local),
    }
    _write_manifest(manifest_path, manifest)

    return {
        "conversation": conv,
        "outputDir": str(out_path),
        "mediaDir": str(media_dir) if include_media else None,
        "messageCount": len(clean_messages),
        "newMessagesAdded": new_messages_added,
        "dateRange": {
            "first": format_timestamp(first_ts),
            "last": format_timestamp(last_ts),
        },
        "attachments": {
            "total": total_attachments,
            "newlyExported": len(new_files),
            "skippedExisting": skipped_existing,
            "availableExportedTotal": len(new_files) + skipped_existing,
            "unavailableNotDownloaded": len(missing_local),
            "failed": len(failed_media),
        },
        "resumeInfo": {
            "previousRunWasInterrupted": was_interrupted,
            "backfilledPreviouslyMissingMedia": len(backfilled_previously_missing),
            "repairedMissingOrCorruptFiles": len(repaired_missing_on_disk),
            "backfilledFilesSample": backfilled_previously_missing[:20],
            "repairedFilesSample": repaired_missing_on_disk[:20],
        },
        "reports": written_reports,
        "newFilesSample": new_files[:25],
        "newFilesTotal": len(new_files),
        "failedDetails": failed_media[:10],
        "privacy": {
            **privacy_stats,
            "note": "Redaction applies to text, quotes, captions, and filenames; binary images/PDFs are not OCR-redacted.",
        },
    }


def resume_export(
    db: SignalDesktopDB,
    output_dir: str | Path,
    *,
    since: str | int | None = None,
    until: str | int | None = None,
    expand_until_to_now: bool = False,
) -> dict[str, Any]:
    """Resume an interrupted export, repair missing/corrupt media files, backfill newly downloaded attachments, and pick up new messages."""
    out_path = Path(output_dir)
    manifest_path = out_path / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"No manifest.json found in {out_path}. Run export_conversation first to create an export folder."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    conv = manifest.get("conversation") or {}
    conv_id = conv.get("id") or conv.get("name")
    if not conv_id:
        raise ValueError(f"manifest.json in {out_path} is missing conversation metadata.")

    opts = manifest.get("options") or {}
    eff_since = since if since is not None else opts.get("since")
    eff_until = None if expand_until_to_now else (until if until is not None else opts.get("until"))

    return export_conversation(
        db=db,
        conversation=str(conv_id),
        output_dir=out_path,
        since=eff_since,
        until=eff_until,
        include_media=bool(opts.get("includeMedia", True)),
        media_only=bool(opts.get("mediaOnly", False)),
        formats=opts.get("formats") or ("json", "markdown", "html"),
        skip_existing=True,
    )
