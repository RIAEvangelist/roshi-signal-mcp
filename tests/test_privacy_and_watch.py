"""Automated tests for PrivacyPolicy (ignore list, redaction, lock) and WatchEngine."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import sqlcipher3

from signal_mcp.desktop_db import SignalDesktopDB, parse_timestamp_filter
from signal_mcp.exporter import export_conversation, resume_export
from signal_mcp.policy import PolicyLockedError, PrivacyPolicy
from signal_mcp.sender import SignalSender
from signal_mcp.watcher import WatchEngine


def _create_synthetic_signal_profile(root: Path) -> tuple[Path, str]:
    """Create a minimal encrypted Signal Desktop SQLCipher profile with plaintext legacy test attachments."""
    sql_dir = root / "sql"
    att_dir = root / "attachments.noindex" / "aa"
    sql_dir.mkdir(parents=True, exist_ok=True)
    att_dir.mkdir(parents=True, exist_ok=True)

    hex_key = "0123456789abcdef" * 4
    (root / "config.json").write_text(json.dumps({"key": hex_key}), encoding="utf-8")

    # Write a tiny valid JPEG-like blob (version=None plaintext so no localKey needed in unit test)
    (att_dir / "receipt1.bin").write_bytes(b"\xff\xd8\xff\xe0TEST_JPEG_DATA\xff\xd9")
    (att_dir / "secret1.bin").write_bytes(b"%PDF-1.4 SECRET_DOC")

    db_path = sql_dir / "db.sqlite"
    conn = sqlcipher3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute(f"PRAGMA key = \"x'{hex_key}'\"")
    cur.execute("PRAGMA cipher_compatibility = 4")
    cur.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY, type TEXT, name TEXT, profileName TEXT,
            profileFamilyName TEXT, profileFullName TEXT, e164 TEXT,
            serviceId TEXT, groupId TEXT, active_at INTEGER
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY, conversationId TEXT, sent_at INTEGER,
            received_at INTEGER, timestamp INTEGER, type TEXT, body TEXT,
            sourceServiceId TEXT, source TEXT, isErased INTEGER,
            isViewOnce INTEGER, hasAttachments INTEGER, json TEXT
        );
        CREATE TABLE message_attachments (
            messageId TEXT, editHistoryIndex INTEGER, attachmentType TEXT,
            orderInMessage INTEGER, conversationId TEXT, sentAt INTEGER,
            contentType TEXT, fileName TEXT, caption TEXT, size INTEGER,
            width INTEGER, height INTEGER, duration INTEGER, path TEXT,
            localKey TEXT, version INTEGER, plaintextHash TEXT,
            pending INTEGER, error TEXT, isCorrupted INTEGER, wasTooBig INTEGER
        );
        CREATE TABLE reactions (
            conversationId TEXT, emoji TEXT, fromId TEXT, messageReceivedAt INTEGER,
            targetAuthorAci TEXT, targetTimestamp INTEGER, unread INTEGER,
            messageId TEXT, timestamp INTEGER
        );
        """
    )

    # Conversations: allowed group, private DM with blocked person, ignored confidential group
    cur.executemany(
        "INSERT INTO conversations VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            ("conv-group", "group", "Project Receipts", None, None, None, None, None, "GRP_RECEIPTS_123456789012345678901234567890=", 5000),
            ("conv-alice", "private", None, "Alice", "Smith", "Alice Smith", "+15551112222", "aci-alice", None, 4000),
            ("conv-bob", "private", None, "Bob", "Blocked", "Bob Blocked", "+15559998888", "aci-bob", None, 4500),
            ("conv-secret", "group", "Attorney Privileged", None, None, None, None, None, "GRP_SECRET_12345678901234567890123456789012=", 6000),
        ],
    )

    cur.executemany(
        "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            # Normal message with SSN, email, secret key, and receipt attachment
            (
                "msg-00000001",
                "conv-group",
                1700000001000,
                1700000001000,
                1700000001000,
                "incoming",
                "Receipt from Alice! SSN 123-45-6789, email alice@example.com, token sk-abcdef12345678901234, client ProjectX",
                "aci-alice",
                "+15551112222",
                0,
                0,
                1,
                json.dumps({"quote": {"id": 1700000000000, "authorAci": "aci-alice", "text": "Old SSN 987-65-4321"}}),
            ),
            # Message from Bob inside the allowed group (must be omitted when Bob is ignored)
            (
                "msg-00000002",
                "conv-group",
                1700000002000,
                1700000002000,
                1700000002000,
                "incoming",
                "Message from Bob inside shared group",
                "aci-bob",
                "+15559998888",
                0,
                0,
                0,
                "{}",
            ),
            # Message containing an ignored keyword ("TOPSECRET")
            (
                "msg-00000003",
                "conv-group",
                1700000003000,
                1700000003000,
                1700000003000,
                "incoming",
                "Do not touch this TOPSECRET note",
                "aci-alice",
                "+15551112222",
                0,
                0,
                0,
                "{}",
            ),
            # Message in ignored conversation
            (
                "msg-00000004",
                "conv-secret",
                1700000004000,
                1700000004000,
                1700000004000,
                "incoming",
                "Privileged strategy discussion",
                "aci-alice",
                "+15551112222",
                0,
                0,
                1,
                "{}",
            ),
            # Trigger message with keyword "URGENT"
            (
                "msg-00000005",
                "conv-group",
                1700000005000,
                1700000005000,
                1700000005000,
                "incoming",
                "URGENT invoice for ProjectX ready",
                "aci-alice",
                "+15551112222",
                0,
                0,
                0,
                "{}",
            ),
            # Outgoing message saying URGENT (must NOT trigger default includeOutgoing=False rules)
            (
                "msg-00000006",
                "conv-group",
                1700000006000,
                1700000006000,
                1700000006000,
                "outgoing",
                "URGENT ack from me",
                None,
                None,
                0,
                0,
                0,
                "{}",
            ),
        ],
    )

    cur.executemany(
        "INSERT INTO message_attachments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "msg-00000001", -1, "attachment", 0, "conv-group", 1700000001000,
                "image/jpeg", "ProjectX_receipt_123-45-6789.jpg", "Paid via alice@example.com",
                18, 100, 100, None, "aa\\receipt1.bin", None, None, None, 0, None, 0, 0,
            ),
            (
                "msg-00000004", -1, "attachment", 0, "conv-secret", 1700000004000,
                "application/pdf", "privileged.pdf", "Confidential",
                19, None, None, None, "aa\\secret1.bin", None, None, None, 0, None, 0, 0,
            ),
        ],
    )

    conn.commit()
    conn.close()
    return root, hex_key


class TestPrivacyAndWatch(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.signal_dir, _ = _create_synthetic_signal_profile(self.tmp_path / "signal_profile")
        self.policy = PrivacyPolicy(self.tmp_path / "privacy_policy.json")
        self.db = SignalDesktopDB(self.signal_dir, policy=self.policy)
        self.sender = SignalSender(desktop_db=self.db)
        self.watcher = WatchEngine(
            db=self.db,
            sender=self.sender,
            policy=self.policy,
            rules_path=self.tmp_path / "watch_rules.json",
            state_path=self.tmp_path / "watch_state.json",
            attachments_dir=self.tmp_path / "watch_atts",
        )

    def tearDown(self) -> None:
        self.watcher.stop_background()
        self._tmp.cleanup()

    def test_ignore_list_blocks_all_surfaces(self) -> None:
        self.policy.add_ignore("conversations", "Attorney*")
        self.policy.add_ignore("senders", "Bob Blocked")
        self.policy.add_ignore("keywords", "TOPSECRET")

        # 1. list_conversations hides both ignored group and ignored DM sender
        convs = self.db.list_conversations()
        names = [c["name"] for c in convs]
        self.assertIn("Project Receipts", names)
        self.assertIn("Alice Smith", names)
        self.assertNotIn("Attorney Privileged", names)
        self.assertNotIn("Bob Blocked", names)

        # 2. Direct access to ignored conversation raises PermissionError
        with self.assertRaises(PermissionError):
            self.db.get_messages("Attorney Privileged")
        with self.assertRaises(PermissionError):
            self.db.get_messages("conv-secret")
        with self.assertRaises(PermissionError):
            self.db.get_messages("Bob Blocked")

        # 3. Extracting attachment from ignored conversation fails even by direct message_id
        with self.assertRaises(PermissionError):
            self.db.extract_attachment("msg-00000004")

        # 4. Shared group omits Bob's message AND TOPSECRET message
        res = self.db.get_messages("Project Receipts", ascending=True)
        ids = [m["id"] for m in res["messages"]]
        self.assertIn("msg-00000001", ids)
        self.assertNotIn("msg-00000002", ids)  # ignored sender
        self.assertNotIn("msg-00000003", ids)  # ignored keyword
        self.assertEqual(res["privacy"]["ignoredMessagesOmitted"], 2)

        # 5. Search never returns ignored conversations, senders, or keywords
        self.assertEqual(self.db.search_messages("Privileged"), [])
        self.assertEqual(self.db.search_messages("Message from Bob"), [])
        self.assertEqual(self.db.search_messages("TOPSECRET"), [])

        # 6. Sending to ignored conversation or sender is blocked even on dry_run
        self.sender._require_account = MagicMock(return_value="+15550000000")
        with self.assertRaises(PermissionError):
            self.sender.send_message("Attorney Privileged", "hello", dry_run=True)
        with self.assertRaises(PermissionError):
            self.sender.send_message("Bob Blocked", "hello", dry_run=True)

        # 7. Watch rules cannot target ignored conversations or senders
        with self.assertRaises(PermissionError):
            self.watcher.add_rule(
                name="Bad rule",
                conversation="Attorney Privileged",
                actions=[{"type": "reply", "message": "hi"}],
            )
        with self.assertRaises(PermissionError):
            self.watcher.add_rule(
                name="Bad sender rule",
                sender="Bob Blocked",
                actions=[{"type": "reply", "message": "hi"}],
            )

    def test_redaction_presets_custom_terms_exports_and_anti_oracle(self) -> None:
        self.policy.enable_redaction_preset("ssn")
        self.policy.enable_redaction_preset("email")
        self.policy.enable_redaction_preset("secrets")
        self.policy.enable_redaction_preset("credit_card")
        self.policy.add_redaction_term("ProjectX", replacement="[REDACTED:CLIENT]", whole_word=True)

        # Verify Luhn validation: valid test card redacted, non-Luhn 16-digit ID untouched
        red_card, n1 = self.policy.redact_text("Card 4111-1111-1111-1111 vs ID 1234567890123456")
        self.assertEqual(n1, 1)
        self.assertIn("[REDACTED:CARD]", red_card)
        self.assertIn("1234567890123456", red_card)

        # Read message and check body, quote, caption, and filename are all redacted
        res = self.db.get_messages("Project Receipts", ascending=True)
        m1 = next(m for m in res["messages"] if m["id"] == "msg-00000001")
        self.assertNotIn("123-45-6789", m1["body"])
        self.assertNotIn("alice@example.com", m1["body"])
        self.assertNotIn("sk-abcdef", m1["body"])
        self.assertNotIn("ProjectX", m1["body"])
        self.assertIn("[REDACTED:SSN]", m1["body"])
        self.assertIn("[REDACTED:EMAIL]", m1["body"])
        self.assertIn("[REDACTED:SECRET]", m1["body"])
        self.assertIn("[REDACTED:CLIENT]", m1["body"])
        self.assertNotIn("987-65-4321", m1["quote"]["text"])
        self.assertNotIn("alice@example.com", m1["attachments"][0]["caption"])
        self.assertNotIn("ProjectX", m1["attachments"][0]["fileName"])
        self.assertNotIn("123-45-6789", m1["attachments"][0]["fileName"])

        # Anti-oracle: searching for a redacted secret returns NO matches
        self.assertEqual(self.db.search_messages("123-45-6789"), [])
        self.assertEqual(self.db.search_messages("ProjectX"), [])
        # Searching for non-redacted text still returns the redacted message
        hits = self.db.search_messages("Receipt from Alice")
        self.assertEqual(len(hits), 1)
        self.assertNotIn("123-45-6789", hits[0]["body"])

        # Export must contain ZERO leaked values in JSON, Markdown, HTML, or media filenames
        out_dir = self.tmp_path / "export_out"
        exp = export_conversation(self.db, "Project Receipts", output_dir=out_dir)
        self.assertEqual(exp["attachments"]["newlyExported"], 1)
        for fname in ("messages.json", "chat.md", "index.html"):
            txt = (out_dir / fname).read_text(encoding="utf-8")
            for forbidden in ("123-45-6789", "987-65-4321", "alice@example.com", "sk-abcdef", "ProjectX"):
                self.assertNotIn(forbidden, txt, f"Leaked {forbidden} in {fname}")
        media_files = list((out_dir / "media").iterdir())
        self.assertEqual(len(media_files), 1)
        self.assertNotIn("ProjectX", media_files[0].name)
        self.assertNotIn("123-45-6789", media_files[0].name)

        # Strict optional mode: blockMediaOnRedactedMessage blocks attachment extraction/export
        self.policy.set_block_media_on_redacted(True)
        with self.assertRaises(PermissionError):
            self.db.extract_attachment("msg-00000001")

    def test_policy_lock_prevents_weakening(self) -> None:
        self.policy.add_ignore("conversations", "Attorney*")
        self.policy.enable_redaction_preset("ssn")
        self.policy.set_locked(True)

        # Adding stricter rules is still allowed while locked
        self.policy.add_ignore("keywords", "CONFIDENTIAL")
        self.policy.enable_redaction_preset("email")

        # Weakening/removing via MCP (allow_when_locked=False) is blocked
        with self.assertRaises(PolicyLockedError):
            self.policy.remove_ignore("conversations", "Attorney*", allow_when_locked=False)
        with self.assertRaises(PolicyLockedError):
            self.policy.disable_redaction_preset("ssn", allow_when_locked=False)
        with self.assertRaises(PolicyLockedError):
            self.policy.set_redaction_enabled(False, allow_when_locked=False)

        # CLI override (allow_when_locked=True) works
        self.policy.remove_ignore("conversations", "Attorney*", allow_when_locked=True)

    def test_watch_rules_match_dedup_redact_and_execute(self) -> None:
        self.policy.add_ignore("senders", "Bob Blocked")
        self.policy.add_redaction_term("ProjectX", replacement="[REDACTED:CLIENT]")

        marker_file = self.tmp_path / "cmd_triggered.json"
        helper_script = self.tmp_path / "capture_env.py"
        helper_script.write_text(
            "import json, os, pathlib, sys\n"
            "pathlib.Path(sys.argv[1]).write_text(json.dumps({"
            "'sender': os.environ['SIGNAL_SENDER'], "
            "'body': os.environ['SIGNAL_BODY']"
            "}))\n",
            encoding="utf-8",
        )
        cmd = f'"{sys.executable}" "{helper_script}" "{marker_file}"'

        # Set cursor right before msg-00000005
        self.watcher.reset_cursor(since=1700000004500)
        rule = self.watcher.add_rule(
            name="Urgent Command Trigger",
            conversation="Project Receipts",
            contains="urgent",
            actions=[{"type": "command", "command": cmd}],
        )
        self.assertTrue(rule["enabled"])

        # First run_once triggers ONLY on incoming msg-00000005 (NOT outgoing msg-00000006!)
        res1 = self.watcher.run_once(dry_run=False)
        self.assertEqual(len(res1["triggeredEvents"]), 1)
        self.assertEqual(res1["triggeredEvents"][0]["messageId"], "msg-00000005")
        self.assertTrue(res1["triggeredEvents"][0]["actions"][0]["ok"])

        # Command received REDACTED body (ProjectX scrubbed!)
        captured = json.loads(marker_file.read_text(encoding="utf-8"))
        self.assertEqual(captured["sender"], "Alice Smith")
        self.assertIn("[REDACTED:CLIENT]", captured["body"])
        self.assertNotIn("ProjectX", captured["body"])

        # Second run_once does NOT re-trigger (dedup + cursor advanced)
        res2 = self.watcher.run_once(dry_run=False)
        self.assertEqual(len(res2["triggeredEvents"]), 0)

    def test_search_filters_date_range_and_context(self) -> None:
        # Inclusive date-only end_of_day check
        start_ms = parse_timestamp_filter("2026-06-15", end_of_day=False)
        end_ms = parse_timestamp_filter("2026-06-15", end_of_day=True)
        self.assertIsNotNone(start_ms)
        self.assertIsNotNone(end_ms)
        assert start_ms is not None and end_ms is not None
        self.assertGreater(end_ms - start_ms, 86_000_000)  # spans ~24 hours

        # Search with regex, sender, date range, and surrounding context
        hits = self.db.search_messages(
            r"URGENT\s+invoice",
            conversation="Project Receipts",
            sender="Alice",
            since=1700000004000,
            until=1700000006000,
            regex=True,
            context_messages=2,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "msg-00000005")
        self.assertTrue(len(hits[0]["contextBefore"]) >= 1)
        self.assertEqual(hits[0]["contextAfter"][0]["id"], "msg-00000006")

        # Search by has_media with empty query
        media_hits = self.db.search_messages("", conversation="Project Receipts", has_media=True)
        self.assertEqual(len(media_hits), 1)
        self.assertEqual(media_hits[0]["id"], "msg-00000001")

    def test_resume_and_repair_export_backfills_missing_and_corrupt_media(self) -> None:
        out_dir = self.tmp_path / "resumable_export"
        # Initial export
        r1 = export_conversation(self.db, "Project Receipts", output_dir=out_dir)
        self.assertEqual(r1["attachments"]["newlyExported"], 1)

        # Simulate interruption + corrupt/deleted file + newly downloaded attachment arriving in DB
        media_dir = out_dir / "media"
        existing = list(media_dir.iterdir())[0]
        existing.unlink()  # deleted on disk
        (media_dir / "leftover.jpg.part").write_bytes(b"half-written")

        # Mark manifest as interrupted AND add a second attachment that was previously missing
        manifest_path = out_dir / "manifest.json"
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        m["inProgress"] = True
        m["missingAttachmentKeys"] = ["msg-00000005:0"]
        manifest_path.write_text(json.dumps(m), encoding="utf-8")

        # Insert newly-downloaded attachment for msg-00000005 into the synthetic DB
        (self.signal_dir / "attachments.noindex" / "aa" / "receipt2.bin").write_bytes(b"\xff\xd8\xff\xe0RECEIPT2\xff\xd9")
        conn = sqlcipher3.connect(str(self.signal_dir / "sql" / "db.sqlite"))
        cur = conn.cursor()
        hex_key = "0123456789abcdef" * 4
        cur.execute(f"PRAGMA key = \"x'{hex_key}'\"")
        cur.execute("PRAGMA cipher_compatibility = 4")
        cur.execute(
            "INSERT INTO message_attachments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "msg-00000005", -1, "attachment", 0, "conv-group", 1700000005000,
                "image/jpeg", "receipt2.jpg", "Backfilled receipt",
                14, 100, 100, None, "aa\\receipt2.bin", None, None, None, 0, None, 0, 0,
            ),
        )
        conn.commit()
        conn.close()

        # Run resume_export!
        r2 = resume_export(self.db, out_dir)
        self.assertTrue(r2["resumeInfo"]["previousRunWasInterrupted"])
        self.assertEqual(r2["resumeInfo"]["repairedMissingOrCorruptFiles"], 1)
        self.assertEqual(r2["resumeInfo"]["backfilledPreviouslyMissingMedia"], 1)
        self.assertEqual(r2["attachments"]["availableExportedTotal"], 2)
        self.assertFalse((media_dir / "leftover.jpg.part").exists())
        m_after = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertFalse(m_after["inProgress"])


if __name__ == "__main__":
    unittest.main()
