"""Zero-PII unit tests for Signal delta probe, Emissary cadence, and auto_star hooks."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

from signal_mcp import cli, roshi_ecosystem as eco, watch_delta as wd
from signal_mcp.desktop_db import SignalDesktopDB
from signal_mcp.policy import PrivacyPolicy
from signal_mcp.sender import SignalSender
from signal_mcp.watcher import WatchEngine


def _make_engine(tmp_path: Path):
    state_dir = tmp_path / "state"
    policy = PrivacyPolicy(state_dir / "privacy_policy.json")
    db = SignalDesktopDB(signal_dir=tmp_path / "signal", policy=policy, auto_start_desktop=False)
    sender = SignalSender(desktop_db=db)
    engine = WatchEngine(
        db=db,
        sender=sender,
        policy=policy,
        rules_path=state_dir / "watch_rules.json",
        state_path=state_dir / "watch_state.json",
        attachments_dir=state_dir / "attachments",
    )
    return state_dir, policy, db, sender, engine


def test_delta_hash_and_diff_skip_dormant_conversations() -> None:
    h_same_a = wd.compute_delta_hash({"msg_count": 3, "max_sent_ts": 1000, "active_at": 1000})
    h_same_b = wd.compute_delta_hash({"active_at": 1000, "max_sent_ts": 1000, "msg_count": 3})
    h_diff = wd.compute_delta_hash({"msg_count": 4, "max_sent_ts": 2000, "active_at": 2000})
    assert h_same_a == h_same_b
    assert h_same_a != h_diff

    prev = {
        "conv-a": {"hash": h_same_a},
        "conv-b": {"hash": h_same_a},
    }
    items = [
        {"conversation_id": "conv-a", "name": "Alpha", "msg_count": 3, "max_sent_ts": 1000, "active_at": 1000, "hash": h_same_a},
        {"conversation_id": "conv-b", "name": "Beta", "msg_count": 4, "max_sent_ts": 2000, "active_at": 2000, "hash": h_diff},
        {"conversation_id": "conv-c", "name": "Gamma", "msg_count": 1, "max_sent_ts": 500, "active_at": 500, "hash": "1111222233334444"},
    ]
    plan = wd.diff_delta_snapshots(prev, items, key_field="conversation_id", hash_field="hash")
    assert plan["skipped_ids"] == ["conv-a"]
    assert set(plan["to_fetch_ids"]) == {"conv-b", "conv-c"}
    assert plan["changed_ids"] == ["conv-b"]
    assert plan["cold_ids"] == ["conv-c"]


def test_signal_delta_probe_skips_unchanged_and_respects_cursor(tmp_path: Path) -> None:
    state_dir, policy, db, _sender, engine = _make_engine(tmp_path)
    policy.add_ignore("conversations", "conv-secret")
    engine.reset_cursor(since=1000)
    snap_path = state_dir / "signal_snaps.json"

    wm_state = [
        {"conversation_id": "conv-1", "name": "Alpha", "msg_count": 1, "max_sent_ts": 1500, "active_at": 1500, "unread_count": 0, "hash": wd.compute_delta_hash({"c": 1, "t": 1500})},
        {"conversation_id": "conv-2", "name": "Beta", "msg_count": 2, "max_sent_ts": 1600, "active_at": 1600, "unread_count": 0, "hash": wd.compute_delta_hash({"c": 2, "t": 1600})},
    ]
    queried_convs: list[str] = []

    def _fake_recent(since_ms, conversation=None, limit=100, include_outgoing=False):
        queried_convs.append(str(conversation))
        if conversation == "conv-1":
            return [
                {
                    "id": "msg-101",
                    "conversationId": "conv-1",
                    "conversationName": "Alpha",
                    "sender": "Alice",
                    "body": "Hello Signal",
                    "timestampMs": 2000,
                    "attachments": [],
                }
            ]
        return []

    with (
        mock.patch.object(db, "get_conversation_watermarks", side_effect=lambda limit=200: list(wm_state)),
        mock.patch.object(db, "get_recent_messages_since", side_effect=_fake_recent),
    ):
        # Cold run: queries both conv-1 and conv-2
        r1 = engine.delta_probe(snapshot_path=snap_path)
        assert r1["status"] == "ok"
        assert set(r1["checked_items"]) == {"conv-1", "conv-2"}
        assert r1["unseen_ids"] == ["msg-101"]
        assert r1["new_activity"] is True

        # Quiet second run: skips BOTH conv-1 and conv-2 (never hits get_recent_messages_since!)
        queried_convs.clear()
        r2 = engine.delta_probe(snapshot_path=snap_path)
        assert r2["checked_items"] == []
        assert set(r2["skipped_items"]) == {"conv-1", "conv-2"}
        assert queried_convs == []
        assert r2["any_changed"] is False
        assert r2["new_activity"] is False

        # Third run: conv-1 watermark advances -> queries ONLY conv-1
        wm_state[0] = {**wm_state[0], "msg_count": 2, "max_sent_ts": 2500, "hash": wd.compute_delta_hash({"c": 2, "t": 2500})}
        r3 = engine.delta_probe(snapshot_path=snap_path)
        assert r3["checked_items"] == ["conv-1"]
        assert r3["skipped_items"] == ["conv-2"]
        assert queried_convs == ["conv-1"]
        assert r3["any_changed"] is True


def test_signal_emissary_registration_and_cli_fallback(tmp_path: Path) -> None:
    assert eco.EMISSARY_URL == "https://roshi.emissary.local"
    assert eco._INTERNAL_FALLBACK_PORTS["roshi.emissary.local"] == 8810

    with mock.patch.object(eco, "_http_json", return_value=None):
        off = eco.register_emissary_cadence_channel(channel="signal")
        assert off["registered"] is False
        assert off["opted_out_ok"] is True

    def _fake_http(method, url, payload=None, timeout=0.6):
        if url.endswith("/api/v1/health"):
            return {"status": "ok"}
        if url.endswith("/api/v1/cadence/channel"):
            return {"status": "configured", "channel": "signal", "emancipated_agent": True, "polling_allowed": True}
        return None

    with mock.patch.object(eco, "_http_json", side_effect=_fake_http):
        on = wd.maybe_register_emissary_cadence(True, conversation="conv-1", rule_name="Signal Alert")
        assert on["registered"] is True
        assert on["probe_command"][2] == "signal_mcp.cli"
        assert on["probe_command"][-2:] == ["--hot-conversation", "conv-1"]

    state_dir, _policy, db, sender, engine = _make_engine(tmp_path)
    with (
        mock.patch.object(db, "get_conversation_watermarks", side_effect=FileNotFoundError("no db")),
        mock.patch.object(
            sender,
            "receive_cli_messages",
            return_value={
                "messages": [
                    {
                        "id": "cli-1",
                        "conversationId": "conv-cli",
                        "conversationName": "CLI Chat",
                        "sender": "Bob",
                        "body": "Headless ping",
                        "timestampMs": 3000,
                    }
                ]
            },
        ),
    ):
        res = engine.delta_probe(snapshot_path=state_dir / "cli_snaps.json")
        assert res["status"] == "ok"
        assert res["source"] == "signal_cli_fallback"
        assert res["unseen_ids"] == ["cli-1"]
        assert res["new_activity"] is True


def test_signal_auto_star_refcount_and_toggle_repersist(tmp_path: Path) -> None:
    _state_dir, _policy, _db, _sender, engine = _make_engine(tmp_path)
    star_state = {"agy-1": False, "agy-pre": True}

    def _fake_cs(method, payload, **_kwargs):
        cid = payload["conversationId"]
        if method == "GetConversation":
            return {"annotations": {"starred": star_state[cid]}}
        if method == "UpdateConversation":
            star_state[cid] = bool(payload["annotations"]["starred"])
            return {"ok": True}
        return None

    with mock.patch.object(wd, "_call_conversation_service", side_effect=_fake_cs):
        r1 = engine.add_rule(
            name="Sig 1",
            actions=[{"type": "command", "command": "echo 1"}],
            conversation="conv-1",
            auto_star=True,
            conversation_id="agy-1",
        )
        r2 = engine.add_rule(
            name="Sig 2",
            actions=[{"type": "command", "command": "echo 2"}],
            conversation="conv-2",
            auto_star=True,
            conversation_id="agy-1",
        )
        assert star_state["agy-1"] is True
        engine.set_rule_enabled(r1["id"], False)
        assert star_state["agy-1"] is True  # shared with r2
        engine.set_rule_enabled(r1["id"], True)
        assert next(r for r in engine.list_rules() if r["id"] == r1["id"])["autoStar"]["status"] == "starred"
        engine.delete_rule(r2["id"])
        assert star_state["agy-1"] is True  # r1 still enabled
        engine.set_rule_enabled(r1["id"], False)
        assert star_state["agy-1"] is False
        assert next(r for r in engine.list_rules() if r["id"] == r1["id"])["autoStar"]["status"] == "unstarred"

        r_pre = engine.add_rule(
            name="Pre",
            actions=[{"type": "command", "command": "echo pre"}],
            auto_star=True,
            conversation_id="agy-pre",
        )
        engine.delete_rule(r_pre["id"])
        assert star_state["agy-pre"] is True


def test_signal_cli_watch_probe_parses(capsys, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ROSHI_SIGNAL_STATE_DIR", str(tmp_path / "state"))
    with mock.patch.object(
        WatchEngine,
        "delta_probe",
        return_value={
            "status": "ok",
            "checked_at": "2026-01-01T00:00:00+00:00",
            "elapsed_seconds": 0.01,
            "checked_items": [],
            "skipped_items": ["conv-1"],
            "changed_items": [],
            "unseen_incoming": [],
            "unseen_ids": [],
            "any_changed": False,
            "new_activity": False,
            "errors": [],
        },
    ):
        rc = cli.main(["watch", "probe", "--hot-conversation", "conv-1", "--force-all"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["skipped_items"] == ["conv-1"]
