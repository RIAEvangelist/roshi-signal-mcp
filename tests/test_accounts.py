"""Automated tests for SignalAccountStore, multi-account MCP tools, sender, and CLI parity."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import sqlcipher3

from signal_mcp import cli, server
from signal_mcp.accounts import SignalAccountProfile, SignalAccountStore
from signal_mcp.desktop_db import SignalDesktopDB
from signal_mcp.policy import PrivacyPolicy
from signal_mcp.sender import SignalSender


def _create_profile_db(root: Path, conv_id: str, conv_name: str, msg_id: str, body: str) -> Path:
    """Create an isolated synthetic SQLCipher Signal Desktop profile."""
    sql_dir = root / "sql"
    att_dir = root / "attachments.noindex" / "bb"
    sql_dir.mkdir(parents=True, exist_ok=True)
    att_dir.mkdir(parents=True, exist_ok=True)

    hex_key = "fedcba9876543210" * 4
    (root / "config.json").write_text(json.dumps({"key": hex_key}), encoding="utf-8")
    (att_dir / "note.bin").write_bytes(b"HELLO_ATTACHMENT_CONTENT")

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

    group_id = f"GRP_{conv_id[:10].ljust(39, 'X')}="
    cur.execute(
        "INSERT INTO conversations VALUES (?,?,?,?,?,?,?,?,?,?)",
        (conv_id, "group", conv_name, None, None, None, None, None, group_id, 9000),
    )
    cur.execute(
        "INSERT INTO conversations VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("conv-contact", "private", None, "Sam", "Lee", "Sam Lee", "+15550001234", "aci-sam", None, 8000),
    )
    cur.execute(
        "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (msg_id, conv_id, 1710000001000, 1710000001000, 1710000001000, "incoming", body, "aci-sam", "+15550001234", 0, 0, 1, "{}"),
    )
    cur.execute(
        "INSERT INTO message_attachments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            msg_id, -1, "attachment", 0, conv_id, 1710000001000,
            "text/plain", "note.txt", "Attached note", 24,
            None, None, None, "bb\\note.bin", None, None, None, 0, None, 0, 0,
        ),
    )
    conn.commit()
    conn.close()
    return root


class TestSignalAccountStore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.accounts_path = self.tmp_path / "accounts.json"
        self._env_patch = patch.dict(
            os.environ,
            {
                "ROSHI_SIGNAL_STATE_DIR": str(self.tmp_path),
                "SIGNAL_ACCOUNT": "",
                "ROSHI_ACCOUNT": "",
                "AGY_ACCOUNT": "",
            },
            clear=False,
        )
        self._env_patch.start()
        self.store = SignalAccountStore(self.accounts_path)

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_upsert_labels_defaults_and_case_insensitive_lookup(self) -> None:
        p1 = self.store.upsert_account(
            "personal",
            phone="+1 (555) 111-2222",
            signal_desktop_dir=str(self.tmp_path / "desktop_personal"),
            labels=["home"],
            notes="Primary phone",
        )
        self.assertIsInstance(p1, SignalAccountProfile)
        self.assertEqual(p1.phone, "+15551112222")
        self.assertEqual(self.store.default_account, "personal")

        p2 = self.store.upsert_account(
            "work",
            phone="+15553334444",
            signal_desktop_dir=str(self.tmp_path / "desktop_work"),
            labels=["office", "corp"],
            make_default=True,
        )
        self.assertEqual(self.store.default_account, "work")
        self.assertEqual(p2.labels, ["office", "corp"])

        # Lookup by alias, phone, or label (case-insensitive)
        self.assertEqual(self.store.get_account("PERSONAL").alias, "personal")
        self.assertEqual(self.store.get_account("+1 555-111-2222").alias, "personal")
        self.assertEqual(self.store.get_account("HOME").alias, "personal")
        self.assertEqual(self.store.get_account("OFFICE").alias, "work")
        self.assertEqual(self.store.get_account(None).alias, "work")

        # Add & remove labels, enforce uniqueness across accounts
        self.store.add_label("personal", "family")
        self.assertEqual(self.store.get_account("family").alias, "personal")
        with self.assertRaises(ValueError):
            self.store.add_label("work", "FAMILY")
        self.store.remove_label("HOME", "family")
        self.assertIsNone(self.store.get_account("family"))

        # Switch default via label
        self.store.set_default_account("home")
        self.assertEqual(self.store.default_account, "personal")

        # Reload from a second store instance verifies atomic persistence
        store2 = SignalAccountStore(self.accounts_path)
        self.assertEqual(store2.default_account, "personal")
        self.assertEqual(store2.get_account("corp").phone, "+15553334444")

        # Removing default promotes next remaining account
        rm_res = self.store.remove_account("home")
        self.assertEqual(rm_res["removed"], "personal")
        self.assertEqual(rm_res["default_account"], "work")
        self.assertEqual(rm_res["remaining_count"], 1)

    def test_env_precedence_and_resolution(self) -> None:
        dir_p = self.tmp_path / "p_dir"
        dir_w = self.tmp_path / "w_dir"
        dir_b = self.tmp_path / "b_dir"
        self.store.upsert_account("personal", phone="+15551110001", signal_desktop_dir=str(dir_p), labels=["home"])
        self.store.upsert_account("work", phone="+15552220002", signal_desktop_dir=str(dir_w), labels=["office"])
        self.store.upsert_account("bot", phone="+15553330003", signal_desktop_dir=str(dir_b), labels=["automation"])

        # Default fallback
        self.assertEqual(self.store.resolve_phone(), "+15551110001")
        self.assertEqual(self.store.resolve_desktop_dir(), dir_p)

        # AGY_ACCOUNT
        with patch.dict(os.environ, {"AGY_ACCOUNT": "automation"}):
            self.assertEqual(self.store.resolve_phone(), "+15553330003")
            self.assertEqual(self.store.resolve_desktop_dir(), dir_b)

            # ROSHI_ACCOUNT overrides AGY_ACCOUNT
            with patch.dict(os.environ, {"ROSHI_ACCOUNT": "office"}):
                self.assertEqual(self.store.resolve_phone(), "+15552220002")
                self.assertEqual(self.store.resolve_desktop_dir(), dir_w)

                # SIGNAL_ACCOUNT overrides ROSHI_ACCOUNT and AGY_ACCOUNT
                with patch.dict(os.environ, {"SIGNAL_ACCOUNT": "home"}):
                    self.assertEqual(self.store.resolve_phone(), "+15551110001")
                    self.assertEqual(self.store.resolve_desktop_dir(), dir_p)

                    # Explicit arg overrides all env vars
                    self.assertEqual(self.store.resolve_phone("work"), "+15552220002")
                    self.assertEqual(self.store.resolve_desktop_dir("work"), dir_w)

    def test_backwards_compat_and_error_handling(self) -> None:
        # Empty store: discovered signal-cli accounts fallback
        self.assertEqual(self.store.resolve_phone(None, discovered_cli_accounts=["+15559998888"]), "+15559998888")
        self.assertIsNone(self.store.resolve_desktop_dir(None))

        # Raw E.164 phone works directly even when unregistered
        self.assertEqual(self.store.resolve_phone("+15557776666"), "+15557776666")
        with patch.dict(os.environ, {"SIGNAL_ACCOUNT": "+15557776666"}):
            self.assertEqual(self.store.resolve_phone(), "+15557776666")
            self.assertIsNone(self.store.resolve_desktop_dir())

        # Unknown explicit alias raises LookupError (no silent cross-account read/send)
        with self.assertRaises(LookupError):
            self.store.resolve_phone("nonexistent")
        with self.assertRaises(LookupError):
            self.store.resolve_desktop_dir("nonexistent")

        # Desktop-only profile (no phone) raises clear ValueError on resolve_phone
        self.store.upsert_account("desktop_only", signal_desktop_dir=str(self.tmp_path / "only"))
        with self.assertRaises(ValueError):
            self.store.resolve_phone("desktop_only")

        # Invalid phone rejected
        with self.assertRaises(ValueError):
            self.store.upsert_account("bad", phone="555-1234")

    def test_list_accounts_cross_references_cli_and_never_stores_keys(self) -> None:
        self.store.upsert_account("personal", phone="+15551112222", labels=["home"])

        # Inject forbidden secret keys into accounts.json on disk to ensure reload strips them
        raw = json.loads(self.accounts_path.read_text(encoding="utf-8"))
        raw["accounts"]["personal"]["encryptedKey"] = "deadbeef"
        raw["accounts"]["personal"]["key"] = "0123456789abcdef"
        raw["accounts"]["personal"]["localKey"] = "secretbase64"
        self.accounts_path.write_text(json.dumps(raw), encoding="utf-8")

        self.store.reload(force=True)
        # Re-save via add_label and confirm forbidden key fields are stripped from disk
        self.store.add_label("personal", "main")
        saved_text = self.accounts_path.read_text(encoding="utf-8")
        for forbidden in ("encryptedKey", "localKey", "deadbeef", "0123456789abcdef"):
            self.assertNotIn(forbidden, saved_text)

        summary = self.store.list_accounts(discovered_cli_accounts=["+15551112222", "+15558889999"])
        self.assertEqual(summary["count"], 1)
        self.assertTrue(summary["accounts"][0]["linked_in_signal_cli"])
        self.assertEqual(summary["unregistered_cli_accounts"], ["+15558889999"])

    def test_state_dir_env_default_path(self) -> None:
        default_store = SignalAccountStore()
        self.assertEqual(default_store.accounts_path, self.tmp_path / "accounts.json")


class TestMultiAccountServerSenderAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.personal_dir = _create_profile_db(
            self.tmp_path / "signal_personal",
            "conv-family",
            "Family Chat",
            "msg-fam-0001",
            "Dinner at 7pm tonight",
        )
        self.work_dir = _create_profile_db(
            self.tmp_path / "signal_work",
            "conv-eng",
            "Engineering Standup",
            "msg-eng-0001",
            "Deploy v0.3.0 to staging",
        )
        self._env_patch = patch.dict(
            os.environ,
            {
                "ROSHI_SIGNAL_STATE_DIR": str(self.tmp_path),
                "SIGNAL_DESKTOP_DIR": str(self.personal_dir),
                "SIGNAL_ACCOUNT": "",
                "ROSHI_ACCOUNT": "",
                "AGY_ACCOUNT": "",
            },
            clear=False,
        )
        self._env_patch.start()

        self.policy = PrivacyPolicy(self.tmp_path / "privacy_policy.json")
        self.store = SignalAccountStore(self.tmp_path / "accounts.json")
        self.default_db = SignalDesktopDB(self.personal_dir, policy=self.policy)
        self.sender = SignalSender(desktop_db=self.default_db, account_store=self.store)

        # Save and swap server globals cleanly
        self._orig_server = (
            server.policy,
            server.account_store,
            server.db,
            server.sender,
            dict(server._db_cache),
        )
        server.policy = self.policy
        server.account_store = self.store
        server.db = self.default_db
        server.sender = self.sender
        server._db_cache.clear()

    def tearDown(self) -> None:
        server.policy, server.account_store, server.db, server.sender, orig_cache = self._orig_server
        server._db_cache.clear()
        server._db_cache.update(orig_cache)
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_mcp_tools_manage_and_route_profiles(self) -> None:
        # Backwards-compatible default read before registering any accounts
        convs_default = server.list_conversations()
        self.assertIn("Family Chat", [c["name"] for c in convs_default])

        # Register both accounts via MCP tool
        r1 = server.manage_accounts(
            action="add",
            account="personal",
            phone="+15551110001",
            signal_desktop_dir=str(self.personal_dir),
            label="home",
        )
        self.assertEqual(r1["default_account"], "personal")

        r2 = server.manage_accounts(
            action="add",
            account="work",
            phone="+15552220002",
            signal_desktop_dir=str(self.work_dir),
            label="office",
        )
        self.assertEqual(r2["account"]["alias"], "work")

        # Add & remove label via MCP tool
        server.manage_accounts(action="add_label", account="work", label="eng")
        with patch.object(self.sender, "list_accounts", return_value=["+15551110001", "+15552220002"]):
            listed = server.list_accounts()
        self.assertEqual(listed["count"], 2)
        self.assertEqual(listed["unregistered_cli_accounts"], [])

        # Read/search/export/extract routed to work profile via label 'eng'
        work_convs = server.list_conversations(account="eng")
        self.assertIn("Engineering Standup", [c["name"] for c in work_convs])
        self.assertNotIn("Family Chat", [c["name"] for c in work_convs])

        work_msgs = server.get_messages("Engineering Standup", account="office")
        self.assertEqual(work_msgs["count"], 1)
        self.assertIn("Deploy v0.3.0", work_msgs["messages"][0]["body"])

        work_hits = server.search_messages("staging", account="work")
        self.assertEqual(len(work_hits), 1)
        self.assertEqual(work_hits[0]["id"], "msg-eng-0001")

        exp_dir = self.tmp_path / "work_export"
        exp = server.export_conversation("Engineering Standup", output_dir=str(exp_dir), account="office")
        self.assertEqual(exp["conversation"]["name"], "Engineering Standup")
        self.assertEqual(exp["attachments"]["newlyExported"], 1)

        ext = server.extract_attachment("msg-eng-0001", output_path=str(self.tmp_path / "ext_note.txt"), account="office")
        self.assertEqual(Path(ext["outputPath"]).read_bytes(), b"HELLO_ATTACHMENT_CONTENT")

        # Env selection (AGY_ACCOUNT) routes reads with account=None
        with patch.dict(os.environ, {"AGY_ACCOUNT": "office"}):
            env_convs = server.list_conversations()
            self.assertIn("Engineering Standup", [c["name"] for c in env_convs])

        # Switch default via MCP tool
        server.manage_accounts(action="set_default", account="office")
        self.assertEqual(self.store.default_account, "work")
        self.assertIn("Engineering Standup", [c["name"] for c in server.list_conversations()])

        # Remove label and remove account
        server.manage_accounts(action="remove_label", account="work", label="eng")
        rm = server.manage_accounts(action="remove", account="work")
        self.assertEqual(rm["removed"], "work")
        self.assertEqual(rm["default_account"], "personal")

    def test_sender_resolves_alias_phone_and_profile_db(self) -> None:
        self.store.upsert_account("personal", phone="+15551110001", signal_desktop_dir=str(self.personal_dir), labels=["home"])
        self.store.upsert_account("work", phone="+15552220002", signal_desktop_dir=str(self.work_dir), labels=["office"])

        with patch.object(self.sender, "_detect_backend", return_value=("native", ["signal-cli"])):
            # Dry-run send to work group using label 'office' resolves BOTH work phone & work DB group!
            preview = server.send_signal_message("Engineering Standup", "Ship it!", account="office", dry_run=True)
            self.assertTrue(preview["dryRun"])
            self.assertEqual(preview["account"], "+15552220002")
            self.assertEqual(preview["targetKind"], "group")
            self.assertEqual(preview["targetLabel"], "Engineering Standup")

            # Raw unregistered E.164 phone still works directly
            raw_preview = server.send_signal_message("+15550009999", "Ping", account="+15558887777", dry_run=True)
            self.assertEqual(raw_preview["account"], "+15558887777")

        # sync_signal_account resolves alias/label to E.164 phone
        fake_res = MagicMock(returncode=0, stdout="[]", stderr="")
        with patch.object(self.sender, "_run", return_value=fake_res) as mock_run:
            sync_out = server.sync_signal_account(account="office")
            self.assertEqual(sync_out["account"], "+15552220002")
            called_args = [call.args[0] for call in mock_run.call_args_list]
            self.assertIn(["-a", "+15552220002", "sendSyncRequest"], called_args)

    def test_cli_accounts_subcommands_and_routing(self) -> None:
        def _run_cli(argv: list[str]) -> dict | list:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(argv)
            self.assertEqual(rc, 0)
            return json.loads(buf.getvalue())

        # accounts add / label / default / list
        add_p = _run_cli([
            "accounts", "add", "personal",
            "--phone", "+15551110001",
            "--signal-dir", str(self.personal_dir),
            "--label", "home",
        ])
        self.assertEqual(add_p["account"]["alias"], "personal")

        add_w = _run_cli([
            "accounts", "add", "work",
            "--phone", "+15552220002",
            "--signal-dir", str(self.work_dir),
            "--label", "office",
            "--default",
        ])
        self.assertEqual(add_w["default_account"], "work")

        lbl = _run_cli(["accounts", "label", "work", "oncall"])
        self.assertIn("oncall", lbl["account"]["labels"])

        with patch.object(SignalSender, "list_accounts", return_value=["+15551110001", "+15552220002"]):
            listed = _run_cli(["accounts", "list"])
        self.assertEqual(listed["count"], 2)
        self.assertEqual(listed["default_account"], "work")

        # CLI read routing: subcommand --account and top-level --account
        convs_home = _run_cli(["list", "--account", "home", "--json"])
        self.assertIn("Family Chat", [c["name"] for c in convs_home])

        convs_work = _run_cli(["--account", "oncall", "list", "--json"])
        self.assertIn("Engineering Standup", [c["name"] for c in convs_work])

        # CLI send & sync with --account label
        with patch.object(SignalSender, "_detect_backend", return_value=("native", ["signal-cli"])):
            sent_preview = _run_cli(["send", "Engineering Standup", "Hello team", "--account", "oncall", "--dry-run"])
            self.assertEqual(sent_preview["account"], "+15552220002")
            self.assertEqual(sent_preview["targetLabel"], "Engineering Standup")

        fake_res = MagicMock(returncode=0, stdout="[]", stderr="")
        with patch.object(SignalSender, "_run", return_value=fake_res):
            synced = _run_cli(["sync", "--account", "home"])
            self.assertEqual(synced["account"], "+15551110001")

        # accounts default, unlabel, remove
        dflt = _run_cli(["accounts", "default", "home"])
        self.assertEqual(dflt["default_account"], "personal")

        unlbl = _run_cli(["accounts", "unlabel", "work", "oncall"])
        self.assertNotIn("oncall", unlbl["account"]["labels"])

        rm = _run_cli(["accounts", "remove", "office"])
        self.assertEqual(rm["removed"], "work")
        self.assertEqual(rm["remaining_count"], 1)


if __name__ == "__main__":
    unittest.main()
