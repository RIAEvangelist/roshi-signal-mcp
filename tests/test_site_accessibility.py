"""WAI-ARIA, screen-reader landmarks, mobile layout, and 10-locale auto-init tests."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess

import pytest

from signal_mcp.hosting import _default_service_metadata, render_dashboard_html
from signal_mcp.lan_share import render_lan_signin_gate_html

ROOT = pathlib.Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
HTML_PAGES = sorted(SITE.glob("*.html"))
EXPECTED_LOCALES = ("en", "es", "fr", "de", "pt", "ar", "zh", "ja", "hi", "vi")


def test_all_site_pages_have_landmarks_skip_links_and_10_locale_switcher() -> None:
    assert len(HTML_PAGES) >= 5
    for page in HTML_PAGES:
        raw = page.read_text(encoding="utf-8")
        assert 'class="skip-link"' in raw, f"{page.name} missing skip-link"
        assert 'href="#main-content"' in raw, f"{page.name} missing skip target"
        assert '<main id="main-content" tabindex="-1">' in raw, f"{page.name} missing focusable main landmark"
        assert "<nav" in raw, f"{page.name} missing nav landmark"
        assert 'aria-current="page"' in raw, f"{page.name} missing aria-current"
        assert 'id="site-lang-select"' in raw, f"{page.name} missing language switcher"
        assert 'id="site-i18n-status"' in raw, f"{page.name} missing polite locale live region"
        for code in EXPECTED_LOCALES:
            assert f'value="{code}"' in raw, f"{page.name} missing locale option {code}"


def test_tools_and_privacy_pages_have_accessible_tables_and_live_filter() -> None:
    tools_html = (SITE / "tools.html").read_text(encoding="utf-8")
    privacy_html = (SITE / "privacy.html").read_text(encoding="utf-8")
    for text, label in ((tools_html, "tools.html"), (privacy_html, "privacy.html")):
        assert "table-wrapper" in text and "table-wrap" in text, f"{label} missing table wrapper"
        assert 'role="region"' in text, f"{label} missing scrollable table region role"
    assert 'id="filter-status"' in tools_html and 'aria-live="polite"' in tools_html
    assert 'aria-pressed="true"' in tools_html


def test_site_css_accessibility_and_mobile_guardrails() -> None:
    css = (SITE / "styles.css").read_text(encoding="utf-8")
    for token in (
        ".skip-link",
        ":focus-visible",
        ".visually-hidden",
        ".site-lang-select",
        '[dir="rtl"]',
        ".table-wrap",
        "@media (max-width: 640px)",
    ):
        assert token in css, f"Missing CSS selector {token}"


def test_site_js_syntax_and_auto_locale_resolution() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    app_js = SITE / "app.js"
    subprocess.run([node, "--check", str(app_js)], check=True)
    assert "innerHTML" not in app_js.read_text(encoding="utf-8")

    probe = """
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");
function makeCtx(navLangs, search) {
  const attrs = { lang: "en", dir: "ltr" };
  const statusEl = { textContent: "" };
  const selectEl = { value: "en", addEventListener() {} };
  const store = {};
  const ctx = {
    URLSearchParams,
    Intl,
    Array,
    Set,
    Object,
    RegExp,
    window: {
      location: { search: search || "" },
      localStorage: {
        getItem: (k) => store[k] || null,
        setItem: (k, v) => { store[k] = String(v); },
      },
      addEventListener() {},
    },
    navigator: { languages: navLangs, language: navLangs[0] || "en" },
    document: {
      documentElement: attrs,
      getElementById: (id) => {
        if (id === "site-lang-select") return selectEl;
        if (id === "site-i18n-status") return statusEl;
        return null;
      },
      querySelector: () => null,
      querySelectorAll: () => [],
    },
    requestAnimationFrame: () => {},
  };
  vm.runInNewContext(code, ctx);
  return { api: ctx.window.RoshiSignalSiteI18n, attrs, statusEl, selectEl };
}
const r1 = makeCtx(["es-MX", "en-US"], "");
if (!r1.api || r1.attrs.lang !== "es" || r1.attrs.dir !== "ltr") throw new Error("Expected es/ltr");
const r2 = makeCtx(["en-US"], "?lang=ar");
if (r2.attrs.lang !== "ar" || r2.attrs.dir !== "rtl") throw new Error("Expected ar/rtl from ?lang=ar");
r2.api.setLocale("fr");
if (r2.attrs.lang !== "fr" || r2.attrs.dir !== "ltr" || !r2.statusEl.textContent) throw new Error("Expected fr switch announcement");
console.log("SIGNAL_SITE_I18N_PROBE_OK");
"""
    res = subprocess.run([node, "-e", probe, str(app_js)], capture_output=True, text=True, check=True)
    assert "SIGNAL_SITE_I18N_PROBE_OK" in res.stdout


def test_dashboard_and_pairing_html_accessibility_and_js_syntax(tmp_path: pathlib.Path) -> None:
    st = {
        "mode": "local_only",
        "bind_host": "127.0.0.1",
        "port": 8800,
        "require_auth": True,
        "token_configured": False,
        "token_preview": "",
        "lan_ips": [],
        "lan_urls": [],
        "is_loopback_client": True,
        "service_status": _default_service_metadata(),
    }
    dash = render_dashboard_html(st)
    assert 'class="skip-link"' in dash
    assert '<main id="main-content" tabindex="-1">' in dash
    assert '<label for="lan-token-input" class="sr-only">' in dash
    assert 'id="toast" class="toast" role="status" aria-live="polite"' in dash
    assert "syncDashboardDocumentLocale()" in dash

    gate = render_lan_signin_gate_html("Roshi's Signal MCP", canonical_hostname="https://roshi.signal.local").decode("utf-8")
    assert 'class="skip-link"' in gate
    assert '<main id="main-content" class="card" tabindex="-1">' in gate
    assert '<label for="tok-input" class="sr-only">' in gate
    assert 'id="err-box" role="alert" aria-live="assertive"' in gate
    assert "syncPairingDocumentLocale()" in gate

    node = shutil.which("node")
    if node:
        for name, doc in (("dash", dash), ("gate", gate)):
            scripts = re.findall(r"<script>([\s\S]*?)</script>", doc)
            assert scripts, f"{name} missing script tag"
            for idx, body in enumerate(scripts):
                js_file = tmp_path / f"{name}_{idx}.js"
                js_file.write_text(body, encoding="utf-8")
                subprocess.run([node, "--check", str(js_file)], check=True)
