"""Tests for Signal Desktop companion auto-start (Rule 17) and signal-cli receive ingestion."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from signal_mcp import cli, companion, server
from signal_mcp.desktop_db import SignalDesktopDB
from signal_mcp.policy import PrivacyPolicy
from signal_mcp.sender import SignalSender
from signal_mcp.watcher import WatchEngine
from tests.test_privacy_and_watch import _create_synthetic_signal_profile


class TestCompanionAndCliReceive(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        companion.reset_launch_cooldown_for_tests()

    def tearDown(self) -> None:
        companion.reset_launch_cooldown_for_tests()
        self._tmp.cleanup()

    def test_ensure_signal_desktop_already_running_skips_spawn(self) -> None:
        with (
            patch.object(companion, "is_signal_desktop_running", return_value=(True, [1234])),
            patch.object(companion, "_launch_detached") as mock_launch,
        ):
            res = companion.ensure_signal_desktop_running(signal_dir=self.tmp_path)
        self.assertEqual(res["status"], "already_running")
        self.assertTrue(res["running"])
        self.assertFalse(res["started"])
        self.assertEqual(res["pids"], [1234])
        mock_launch.assert_not_called()

    def test_ensure_signal_desktop_not_installed(self) -> None:
        with (
            patch.object(companion, "is_signal_desktop_running", return_value=(False, [])),
            patch.object(companion, "find_signal_desktop_binary", return_value=(None, None)),
        ):
            res = companion.ensure_signal_desktop_running(signal_dir=self.tmp_path)
        self.assertEqual(res["status"], "not_installed")
        self.assertFalse(res["running"])
        self.assertFalse(res["started"])
        self.assertIn("signal-cli", res["error"])

    def test_ensure_signal_desktop_launches_detached_waits_wal_and_respects_cooldown(self) -> None:
        sig_dir = self.tmp_path / "SignalProfile"
        (sig_dir / "sql").mkdir(parents=True)
        wal_file = sig_dir / "sql" / "db.sqlite-wal"
        wal_file.write_bytes(b"old")

        spawned_cmds: list[list[str]] = []

        def fake_launch(cmd: list[str]) -> int:
            spawned_cmds.append(cmd)
            wal_file.write_bytes(b"updated-wal-payload")
            return 9876

        running_seq = iter([(False, []), (False, []), (True, [9876]), (True, [9876])])

        with (
            patch.object(companion, "is_signal_desktop_running", side_effect=lambda: next(running_seq, (True, [9876]))),
            patch.object(companion, "find_signal_desktop_binary", return_value=(["C:\\Signal\\Signal.exe", "--start-in-tray"], "C:\\Signal\\Signal.exe")),
            patch.object(companion, "_launch_detached", side_effect=fake_launch),
        ):
            res = companion.ensure_signal_desktop_running(signal_dir=sig_dir, sync_wait_seconds=1.0)

        self.assertEqual(res["status"], "started")
        self.assertTrue(res["running"])
        self.assertTrue(res["started"])
        self.assertTrue(res["walSynced"])
        self.assertEqual(res["pid"], 9876)
        self.assertIn("--start-in-tray", spawned_cmds[0])
        self.assertIn(f"--user-data-dir={sig_dir}", spawned_cmds[0])

        # Immediate second call while still stopped hits cooldown without double-spawning
        with (
            patch.object(companion, "is_signal_desktop_running", return_value=(False, [])),
            patch.object(companion, "_launch_detached") as mock_launch_2,
        ):
            res2 = companion.ensure_signal_desktop_running(signal_dir=sig_dir, sync_wait_seconds=0.1)
        self.assertEqual(res2["status"], "launch_cooldown")
        mock_launch_2.assert_not_called()

    def test_desktop_db_connect_triggers_auto_start_when_enabled(self) -> None:
        sig_dir, _ = _create_synthetic_signal_profile(self.tmp_path / "profile")
        policy = PrivacyPolicy(self.tmp_path / "policy.json")
        db = SignalDesktopDB(sig_dir, policy=policy, auto_start_desktop=True)

        with patch("signal_mcp.desktop_db.ensure_signal_desktop_running", return_value={"status": "already_running", "running": True}) as mock_ensure:
            convs = db.list_conversations()

        mock_ensure.assert_called_once_with(signal_dir=sig_dir)
        self.assertTrue(len(convs) >= 1)
        self.assertEqual(db.last_companion_status["status"], "already_running")

    def test_signal_cli_receive_parsing_policy_and_watcher_fallback(self) -> None:
        policy = PrivacyPolicy(self.tmp_path / "policy.json")
        policy.add_ignore("senders", "Bob Blocked")
        policy.add_ignore("keywords", "TOPSECRET")
        policy.enable_redaction_preset("ssn")

        db = SignalDesktopDB(self.tmp_path / "missing_desktop", policy=policy, auto_start_desktop=False)
        inbox_path = self.tmp_path / "cli_inbox.jsonl"
        sender = SignalSender(desktop_db=db, cli_inbox_path=inbox_path)
        sender._require_account = MagicMock(return_value="+15550000000")
        sender.list_groups = MagicMock(return_value=[])

        ndjson = "\n".join(
            [
                json.dumps(
                    {
                        "envelope": {
                            "source": "+15551112222",
                            "sourceNumber": "+15551112222",
                            "sourceUuid": "aci-alice",
                            "sourceName": "Alice Smith",
                            "timestamp": 1700000010000,
                            "dataMessage": {
                                "timestamp": 1700000010000,
                                "message": "Fresh message SSN 123-45-6789",
                            },
                        }
                    }
                ),
                json.dumps(
                    {
                        "envelope": {
                            "source": "+15559998888",
                            "sourceNumber": "+15559998888",
                            "sourceName": "Bob Blocked",
                            "timestamp": 1700000011000,
                            "dataMessage": {
                                "timestamp": 1700000011000,
                                "message": "Should be ignored by sender policy",
                            },
                        }
                    }
                ),
                json.dumps(
                    {
                        "envelope": {
                            "source": "+15551112222",
                            "sourceNumber": "+15551112222",
                            "sourceName": "Alice Smith",
                            "timestamp": 1700000012000,
                            "dataMessage": {
                                "timestamp": 1700000012000,
                                "message": "Contains TOPSECRET keyword",
                            },
                        }
                    }
                ),
            ]
        )

        sender._run = MagicMock(return_value=subprocess.CompletedProcess(["signal-cli"], 0, stdout=ndjson, stderr=""))
        sync_res = sender.sync_account(receive_timeout=2)
        self.assertTrue(sync_res["receiveOk"])
        self.assertEqual(sync_res["receivedCount"], 1)
        self.assertEqual(sync_res["receivedMessages"][0]["sender"], "Alice Smith")
        self.assertNotIn("123-45-6789", sync_res["receivedMessages"][0]["body"])
        self.assertIn("[REDACTED:SSN]", sync_res["receivedMessages"][0]["body"])
        self.assertTrue(inbox_path.exists())

        # Watcher falls back cleanly to headless signal-cli when Signal Desktop DB is absent
        watcher = WatchEngine(
            db=db,
            sender=sender,
            policy=policy,
            rules_path=self.tmp_path / "rules.json",
            state_path=self.tmp_path / "state.json",
        )
        watcher.reset_cursor(since=1700000000000)
        chk = watcher.check_new_messages()
        self.assertEqual(chk["count"], 1)
        self.assertEqual(chk["messages"][0]["source"], "signal-cli")

    def test_server_and_cli_companion_entrypoints(self) -> None:
        with patch.object(server, "ensure_signal_desktop_running", return_value={"status": "already_running", "running": True}):
            res = server.ensure_signal_desktop()
        self.assertEqual(res["status"], "already_running")

        with patch("signal_mcp.cli.ensure_signal_desktop_running", return_value={"status": "already_running", "running": True}):
            rc = cli.main(["ensure-desktop"])
        self.assertEqual(rc, 0)
