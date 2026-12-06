"""Comprehensive tests for Roshi's Signal MCP Local-Only / Intranet Hosting & Dashboard."""

from __future__ import annotations

import io
import json
import re
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from signal_mcp import cli, hosting, server
from signal_mcp.accounts import SignalAccountStore


def _http_call_bytes(
    port: int,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    url = f"http://127.0.0.1:{port}{path}"
    req_headers = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=3.0) as resp:
            return resp.status, resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers.items())


def _http_call(
    port: int,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, str, dict[str, str]]:
    status, raw, hdrs = _http_call_bytes(port, path, method=method, payload=payload, headers=headers)
    return status, raw.decode("utf-8", errors="replace"), hdrs


def test_rfc1918_and_token_masking() -> None:
    assert hosting.is_rfc1918_ipv4("10.10.0.9") is True
    assert hosting.is_rfc1918_ipv4("172.16.0.1") is True
    assert hosting.is_rfc1918_ipv4("192.168.50.10") is True
    assert hosting.is_rfc1918_ipv4("127.0.0.1") is False
    assert hosting.is_rfc1918_ipv4("169.254.10.1") is False
    assert hosting.is_rfc1918_ipv4("9.9.9.9") is False

    tok = hosting.generate_bearer_token()
    assert tok.startswith("rsh_")
    masked = hosting.mask_token(tok)
    assert masked.startswith("rsh_...")
    assert masked.endswith(tok[-4:])
    assert tok not in masked


def test_config_persistence_and_server_manager_sync(tmp_path: Path) -> None:
    mgr = hosting.HostingManager(
        state_dir=tmp_path,
        status_provider=lambda: {"accounts_count": 2, "desktop_db_present": True, "privacy_locked": True},
    )
    st0 = mgr.status()
    assert st0["mode"] == "local_only"
    assert st0["bind_host"] == "127.0.0.1"
    assert st0["port"] == 8787
    assert st0["canonical_url"] == "https://roshi.signal.local/"
    assert st0["require_auth"] is True
    assert st0["token_configured"] is False
    assert "bearer_token" not in st0

    reg_calls: list[dict[str, Any]] = []
    with mock.patch.object(hosting, "register_async", side_effect=lambda **kw: reg_calls.append(kw)):
        st1 = mgr.enable_intranet(require_auth=True)
        assert st1["mode"] == "intranet"
        assert st1["bind_host"] == "0.0.0.0"
        assert st1["token_configured"] is True
        assert st1["token_preview"].startswith("rsh_...")

        raw_tok = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
        assert raw_tok.startswith("rsh_")
        assert raw_tok not in json.dumps(st1)
        assert reg_calls and reg_calls[-1]["expected_exposure"] == "intranet"
        assert reg_calls[-1]["local_hostname"] == "roshi.signal.local"

        st2 = mgr.rotate_token()
        raw_tok_2 = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
        assert raw_tok_2 != raw_tok
        assert raw_tok_2 not in json.dumps(st2)

        st3 = mgr.disable_intranet()
        assert st3["mode"] == "local_only"
        assert reg_calls[-1]["expected_exposure"] == "local_only"


def test_http_dashboard_api_and_bearer_auth_enforcement(tmp_path: Path) -> None:
    mgr = hosting.HostingManager(
        state_dir=tmp_path,
        status_provider=lambda: {
            "accounts_count": 1,
            "default_account": "personal",
            "desktop_db_present": True,
            "privacy_locked": True,
            "redaction_enabled": True,
            "watch_rules_count": 3,
        },
    )
    with mock.patch.object(hosting, "register_async"):
        mgr.start(port=0, bind_host="127.0.0.1")
        try:
            port = mgr.bound_port
            assert port and port > 0

            code, body, _ = _http_call(port, "/api/v1/health")
            assert code == 200
            health = json.loads(body)
            assert health["status"] == "ok"
            assert health["service"] == "roshi-signal-mcp"
            assert health["dashboard_url"] == "https://roshi.signal.local/"

            code, html_body, _ = _http_call(port, "/")
            assert code == 200
            assert "https://roshi.signal.local/" in html_body
            assert "mokugyo.png" in html_body
            assert "Enable Intranet Access" in html_body

            code, _, _ = _http_call(port, "/assets/logo.png")
            assert code == 200

            # Non-loopback blocked in local_only mode
            code, _, _ = _http_call(port, "/api/v1/hosting", headers={"X-Forwarded-For": "192.168.10.22"})
            assert code == 403

            # Enable intranet over loopback
            code, body, _ = _http_call(
                port,
                "/api/v1/hosting",
                method="POST",
                payload={"action": "enable_intranet", "require_auth": True},
            )
            assert code == 200
            assert json.loads(body)["hosting"]["mode"] == "intranet"

            # Loopback reveal works
            code, body, _ = _http_call(port, "/api/v1/hosting", method="POST", payload={"action": "reveal_token"})
            assert code == 200
            raw_token = json.loads(body)["bearer_token"]
            assert raw_token.startswith("rsh_")

            # Non-loopback requires Bearer auth
            code, _, _ = _http_call(port, "/api/v1/hosting", headers={"X-Forwarded-For": "192.168.10.22"})
            assert code == 401
            lan_headers = {"X-Forwarded-For": "192.168.10.22", "Authorization": f"Bearer {raw_token}"}
            code, body, _ = _http_call(port, "/api/v1/hosting", headers=lan_headers)
            assert code == 200
            assert raw_token not in body

            # Reveal token strictly blocked for non-loopback even with valid Bearer token
            code, _, _ = _http_call(
                port,
                "/api/v1/hosting",
                method="POST",
                payload={"action": "reveal_token"},
                headers=lan_headers,
            )
            assert code == 403

            # Disable back to local_only
            code, body, _ = _http_call(port, "/api/v1/hosting", method="POST", payload={"mode": "local_only"})
            assert code == 200
            assert json.loads(body)["hosting"]["mode"] == "local_only"
        finally:
            mgr.stop()


def test_mcp_tool_manage_hosting_and_cli_hosting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROSHI_SIGNAL_STATE_DIR", str(tmp_path))
    mgr = hosting.get_hosting_manager()
    mgr.stop()

    with mock.patch.object(hosting, "register_async"):
        tool_names = {t.name for t in server.mcp._tool_manager.list_tools()}
        assert "manage_hosting" in tool_names

        st = server.manage_hosting(action="status")
        assert st["mode"] == "local_only"
        assert st["canonical_url"] == "https://roshi.signal.local/"

        en = server.manage_hosting(action="enable_intranet", require_auth=True)
        assert en["mode"] == "intranet"
        raw_tok = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
        assert raw_tok not in json.dumps(en)

        rot = server.manage_hosting(action="rotate_token")
        raw_tok2 = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
        assert raw_tok2 != raw_tok
        assert raw_tok2 not in json.dumps(rot)

        started = server.manage_hosting(action="start", port=0)
        assert started["running"] is True
        stopped = server.manage_hosting(action="stop")
        assert stopped["running"] is False

        dis = server.manage_hosting(action="disable_intranet")
        assert dis["mode"] == "local_only"

        with pytest.raises(ValueError):
            server.manage_hosting(action="unknown")

        def _run_cli(args: list[str]) -> dict[str, Any]:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(args)
            assert rc == 0
            return json.loads(buf.getvalue())

        assert _run_cli(["hosting", "status"])["mode"] == "local_only"
        assert _run_cli(["hosting", "enable-intranet"])["mode"] == "intranet"
        assert _run_cli(["hosting", "rotate-token"])["token_preview"].startswith("rsh_...")
        assert _run_cli(["hosting", "disable-intranet"])["mode"] == "local_only"
        assert _run_cli(["hosting", "stop"])["running"] is False

        fake_mcp = mock.MagicMock()
        mgr.serve_mcp_http(fake_mcp, port=8897, start_dashboard=False)
        fake_mcp.run.assert_called_once_with(
            transport="streamable-http",
            host="127.0.0.1",
            port=8897,
            streamable_http_path="/mcp",
        )


_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _FakeSender:
    def __init__(self, tmp_path: Path, *, installed: bool = True, linked: list[str] | None = None) -> None:
        self.tmp_path = tmp_path
        self.installed = installed
        self.linked = list(linked or [])
        self.active_link: dict[str, Any] | None = None
        self.start_calls: list[dict[str, Any]] = []
        self._active_link = None

    def get_status(self) -> dict[str, Any]:
        if not self.installed:
            return {
                "installed": False,
                "readyToSend": False,
                "error": "signal-cli not found on PATH.",
            }
        return {
            "installed": True,
            "backend": "native",
            "version": "signal-cli 0.13.9",
            "linkedAccounts": list(self.linked),
            "defaultAccount": self.linked[0] if self.linked else None,
            "readyToSend": bool(self.linked),
            "activeLinkSession": self.active_link,
        }

    def start_link_device(self, device_name: str = "Roshi-Signal-MCP", open_browser: bool = False) -> dict[str, Any]:
        self.start_calls.append({"device_name": device_name, "open_browser": open_browser})
        if not self.installed:
            raise FileNotFoundError("signal-cli not found. Install signal-cli first.")
        qr_path = self.tmp_path / "signal_link_qr.png"
        qr_path.write_bytes(_MINIMAL_PNG)
        self.active_link = {
            "deviceName": device_name,
            "qrPath": str(qr_path),
            "finished": False,
            "returnCode": None,
            "elapsedSec": 0.4,
            "stderrTail": [],
        }
        return {
            "status": "awaiting_scan",
            "deviceName": device_name,
            "linkUri": "sgnl://linkdevice?uuid=secret-link-uri-should-not-leak",
            "qrImagePath": str(qr_path),
            "instructions": "Scan QR in Signal app.",
        }


def test_accounts_api_profile_crud_qr_linking_and_zero_key_leakage(tmp_path: Path) -> None:
    store = SignalAccountStore(accounts_path=tmp_path / "accounts.json")
    fake_sender = _FakeSender(tmp_path, installed=True, linked=["+15551112222", "+15559990000"])
    custom_dir = tmp_path / "signal-work-profile"
    custom_dir.mkdir()

    # Ensure even if a rogue secret key existed in raw dict, sanitizer strips it
    sanitized = hosting._sanitize_account_entry(
        {
            "alias": "probe",
            "phone": "+15550001111",
            "signal_desktop_dir": str(custom_dir),
            "labels": ["personal"],
            "notes": "safe",
            "is_default": True,
            "encryptedKey": "TOP_SECRET_DPAPI_KEY",
            "key": "DEADBEEF_SQLCIPHER_HEX",
            "localKey": "SECRET_ATTACHMENT_LOCAL_KEY",
        }
    )
    assert "encryptedKey" not in sanitized
    assert "key" not in sanitized
    assert "localKey" not in sanitized
    assert "TOP_SECRET_DPAPI_KEY" not in json.dumps(sanitized)

    mgr = hosting.HostingManager(
        state_dir=tmp_path,
        status_provider=lambda: {"accounts_count": 0, "desktop_db_present": True, "privacy_locked": False},
        account_store=store,
        sender=fake_sender,  # type: ignore[arg-type]
    )

    with mock.patch.object(hosting, "register_async"):
        mgr.start(port=0, bind_host="127.0.0.1")
        try:
            port = mgr.bound_port
            assert port and port > 0

            # Dashboard HTML assertions: multi-account card, modal tabs, Mokugyo loader, zero raw loopback URLs/keys
            code, html_body, _ = _http_call(port, "/")
            assert code == 200
            assert "Connected Signal Accounts" in html_body
            assert "+ Add Account / Link QR" in html_body
            assert "Link Phone via QR Code" in html_body
            assert "Add Signal Profile / Phone" in html_body
            assert "Generate Link QR" in html_body
            assert "/api/v1/accounts/qr" in html_body
            assert "/api/v1/accounts/connect" in html_body
            assert "/api/v1/accounts/action" in html_body
            assert "mokugyo.png" in html_body
            assert "mokugyo-mallet.png" in html_body
            assert "Make Default" in html_body
            assert "+ Label" in html_body
            assert "Remove" in html_body
            assert not re.search(r"http://127\.0\.0\.1:\d+", html_body)
            assert "encryptedKey" not in html_body
            assert "localKey" not in html_body

            # Initial GET /api/v1/accounts (empty registered profiles, 2 discovered CLI numbers, no QR yet)
            code, body, _ = _http_call(port, "/api/v1/accounts")
            assert code == 200
            acct_data = json.loads(body)
            assert acct_data["accounts"] == []
            assert acct_data["default_account"] is None
            assert acct_data["unregistered_cli_accounts"] == ["+15551112222", "+15559990000"]
            assert acct_data["link_status"]["installed"] is True
            assert acct_data["link_status"]["qr_ready"] is False
            assert acct_data["link_status"]["activeLink"] is None
            assert "encryptedKey" not in body
            assert "localKey" not in body

            # GET /api/v1/accounts/qr before starting link session -> 404
            code, _, _ = _http_call(port, "/api/v1/accounts/qr")
            assert code == 404

            # Add first named profile via POST /api/v1/accounts/connect (mode='profile')
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={
                    "mode": "profile",
                    "alias": "personal",
                    "phone": "+15551112222",
                    "label": "home",
                    "notes": "Primary phone",
                    "make_default": True,
                },
            )
            assert code == 200
            res_p1 = json.loads(body)
            assert res_p1["status"] == "ok"
            assert res_p1["account"]["alias"] == "personal"
            assert res_p1["account"]["phone"] == "+15551112222"
            assert res_p1["account"]["labels"] == ["home"]
            assert res_p1["account"]["is_default"] is True
            assert res_p1["accounts"]["default_account"] == "personal"

            # Add second named profile with custom Signal Desktop dir
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={
                    "mode": "profile",
                    "alias": "work",
                    "phone": "+15553334444",
                    "signal_desktop_dir": str(custom_dir),
                    "label": "office",
                    "make_default": False,
                },
            )
            assert code == 200
            res_p2 = json.loads(body)
            assert res_p2["account"]["alias"] == "work"
            assert res_p2["account"]["signal_desktop_dir"] == str(custom_dir)
            assert res_p2["account"]["has_custom_desktop_dir"] is True
            assert res_p2["account"]["is_default"] is False

            # Invalid phone rejected cleanly
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={"mode": "profile", "alias": "bad", "phone": "not-a-phone"},
            )
            assert code == 400
            assert "error" in json.loads(body)

            # Action: set_default -> work
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "set_default", "account": "work"},
            )
            assert code == 200
            assert json.loads(body)["accounts"]["default_account"] == "work"

            # Action: add_label -> add 'legal' to work
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "add_label", "account": "work", "label": "legal"},
            )
            assert code == 200
            work_entry = next(a for a in json.loads(body)["accounts"]["accounts"] if a["alias"] == "work")
            assert "legal" in work_entry["labels"]

            # Action: remove_label -> remove 'legal' from work
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "remove_label", "account": "work", "label": "legal"},
            )
            assert code == 200
            work_entry = next(a for a in json.loads(body)["accounts"]["accounts"] if a["alias"] == "work")
            assert "legal" not in work_entry["labels"]

            # Action: remove -> remove 'personal'
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "remove", "account": "personal"},
            )
            assert code == 200
            remaining = json.loads(body)["accounts"]["accounts"]
            assert [a["alias"] for a in remaining] == ["work"]

            # Action on missing account -> 404; unsupported action -> 400
            code, _, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "set_default", "account": "nonexistent"},
            )
            assert code == 404
            code, _, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "bogus", "account": "work"},
            )
            assert code == 400

            # Start QR link flow (mode='qr_link') -> never opens browser, exposes /api/v1/accounts/qr
            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={"mode": "qr_link", "device_name": "Roshi-Desktop-Test"},
            )
            assert code == 200
            qr_res = json.loads(body)
            assert qr_res["status"] == "started"
            assert qr_res["qr_url"] == "/api/v1/accounts/qr"
            assert qr_res["qr_ready"] is True
            assert "secret-link-uri-should-not-leak" not in body
            assert fake_sender.start_calls == [{"device_name": "Roshi-Desktop-Test", "open_browser": False}]

            # GET /api/v1/accounts now reflects activeLink and qr_ready=True
            code, body, _ = _http_call(port, "/api/v1/accounts")
            assert code == 200
            st_after = json.loads(body)
            assert st_after["link_status"]["qr_ready"] is True
            assert st_after["link_status"]["activeLink"]["deviceName"] == "Roshi-Desktop-Test"
            assert st_after["link_status"]["activeLink"]["finished"] is False
            assert "secret-link-uri-should-not-leak" not in body

            # GET /api/v1/accounts/qr serves the raw PNG bytes with image/png
            code, png_bytes, hdrs = _http_call_bytes(port, "/api/v1/accounts/qr")
            assert code == 200
            assert "image/png" in hdrs.get("Content-Type", "")
            assert png_bytes == _MINIMAL_PNG

            # Enable intranet (even with require_auth=False) and verify strict loopback-only 403 guard
            mgr.enable_intranet(require_auth=False, rebind=False, sync_server_manager=False)
            lan_hdrs = {"X-Forwarded-For": "192.168.10.55"}

            code, _, _ = _http_call(port, "/api/v1/accounts/qr", headers=lan_hdrs)
            assert code == 403

            code, _, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={"mode": "qr_link"},
                headers=lan_hdrs,
            )
            assert code == 403

            code, _, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={"mode": "profile", "alias": "lan-attempt"},
                headers=lan_hdrs,
            )
            assert code == 403

            code, _, _ = _http_call(
                port,
                "/api/v1/accounts/action",
                method="POST",
                payload={"action": "set_default", "account": "work"},
                headers=lan_hdrs,
            )
            assert code == 403

            # Non-loopback GET /api/v1/accounts with Bearer auth enabled enforces 401 -> 200 and masks local paths
            mgr.enable_intranet(require_auth=True, rebind=False, sync_server_manager=False)
            code, _, _ = _http_call(port, "/api/v1/accounts", headers=lan_hdrs)
            assert code == 401

            raw_tok = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
            lan_auth = {**lan_hdrs, "Authorization": f"Bearer {raw_tok}"}
            code, body, _ = _http_call(port, "/api/v1/accounts", headers=lan_auth)
            assert code == 200
            lan_accounts = json.loads(body)["accounts"]
            assert lan_accounts[0]["signal_desktop_dir"] == "(custom profile configured)"
            assert str(custom_dir) not in body
        finally:
            mgr.stop()


def test_accounts_qr_link_graceful_error_when_signal_cli_missing(tmp_path: Path) -> None:
    store = SignalAccountStore(accounts_path=tmp_path / "accounts.json")
    missing_sender = _FakeSender(tmp_path, installed=False)
    mgr = hosting.HostingManager(
        state_dir=tmp_path,
        status_provider=lambda: {"accounts_count": 0},
        account_store=store,
        sender=missing_sender,  # type: ignore[arg-type]
    )

    with mock.patch.object(hosting, "register_async"):
        mgr.start(port=0, bind_host="127.0.0.1")
        try:
            port = mgr.bound_port
            assert port and port > 0

            code, body, _ = _http_call(port, "/api/v1/accounts")
            assert code == 200
            data = json.loads(body)
            assert data["link_status"]["installed"] is False
            assert data["link_status"]["qr_ready"] is False

            code, body, _ = _http_call(
                port,
                "/api/v1/accounts/connect",
                method="POST",
                payload={"mode": "qr_link", "device_name": "Roshi-Signal-MCP"},
            )
            assert code == 503
            err = json.loads(body)
            assert err["status"] == "error"
            assert err["installed"] is False
            assert "signal-cli" in err["error"].lower()
            assert "hint" in err
        finally:
            mgr.stop()
