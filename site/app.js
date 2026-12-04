"use strict";

/* ------------------------------------------------------------------
   1. Responsive Navigation (measured inline vs native Popover)
   ------------------------------------------------------------------ */
(() => {
  const header = document.querySelector("[data-site-header]");
  const inner = document.querySelector("[data-header-inner]");
  const menu = document.querySelector("[data-site-menu]");
  if (!header || !inner || !menu) return;

  let lastCollapsedWidth = 0;

  function syncNav() {
    const wasWide = header.classList.contains("is-wide");
    const currentWidth = header.getBoundingClientRect().width;
    if (!wasWide && currentWidth <= lastCollapsedWidth && lastCollapsedWidth > 0) {
      return;
    }

    const wasOpen = !wasWide && menu.matches(":popover-open");
    header.classList.add("is-measuring");
    header.classList.add("is-wide");
    menu.removeAttribute("popover");

    const fits = inner.scrollWidth <= inner.clientWidth + 1;

    if (fits) {
      lastCollapsedWidth = 0;
    } else {
      header.classList.remove("is-wide");
      menu.setAttribute("popover", "auto");
      lastCollapsedWidth = currentWidth;
      if (wasOpen && typeof menu.showPopover === "function") {
        try {
          menu.showPopover();
        } catch (_) {}
      }
    }

    requestAnimationFrame(() => header.classList.remove("is-measuring"));
  }

  // Close mobile popover when an anchor link inside it is clicked
  menu.addEventListener("click", (e) => {
    if (e.target instanceof HTMLAnchorElement && menu.matches(":popover-open")) {
      if (typeof menu.hidePopover === "function") {
        menu.hidePopover();
      }
    }
  });

  if (typeof ResizeObserver === "function") {
    const ro = new ResizeObserver(syncNav);
    ro.observe(header);
    ro.observe(menu);
  }
  window.addEventListener("load", syncNav);
  syncNav();
})();

/* ------------------------------------------------------------------
   2. Accessible AI-Client Tabs (keyboard + hidden="until-found")
   ------------------------------------------------------------------ */
(() => {
  const root = document.querySelector("[data-tabs]");
  if (!root) return;

  const tabs = Array.from(root.querySelectorAll('[role="tab"]'));
  const panels = Array.from(root.querySelectorAll('[role="tabpanel"]'));

  function selectTab(target, focusTab = false) {
    const idx = tabs.indexOf(target);
    if (idx < 0) return;

    tabs.forEach((t, i) => {
      const selected = i === idx;
      t.setAttribute("aria-selected", String(selected));
      t.tabIndex = selected ? 0 : -1;
    });

    panels.forEach((p, i) => {
      const selected = i === idx;
      if (selected) {
        p.removeAttribute("hidden");
        p.tabIndex = 0;
      } else {
        p.setAttribute("hidden", "until-found");
        p.removeAttribute("tabindex");
      }
    });

    if (focusTab) {
      target.focus();
      target.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  tabs.forEach((tab, i) => {
    tab.tabIndex = tab.getAttribute("aria-selected") === "true" ? 0 : -1;
    tab.addEventListener("click", () => selectTab(tab, true));
    tab.addEventListener("keydown", (e) => {
      let next = null;
      if (e.key === "ArrowRight") next = tabs[(i + 1) % tabs.length];
      else if (e.key === "ArrowLeft") next = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (e.key === "Home") next = tabs[0];
      else if (e.key === "End") next = tabs[tabs.length - 1];
      if (next) {
        e.preventDefault();
        selectTab(next, true);
      }
    });
  });

  panels.forEach((panel, i) => {
    panel.addEventListener("beforematch", () => {
      if (tabs[i]) selectTab(tabs[i], false);
    });
  });
})();

/* ------------------------------------------------------------------
   3. Copy-to-clipboard buttons with live region feedback
   ------------------------------------------------------------------ */
(() => {
  document.querySelectorAll("[data-copy-button]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const card = btn.closest(".code-card");
      const code = card && card.querySelector("pre code");
      const status = card && card.querySelector("[data-copy-status]");
      if (!code) return;
      try {
        await navigator.clipboard.writeText(code.textContent.trim());
        if (status) status.textContent = "Copied to clipboard.";
        setTimeout(() => {
          if (status) status.textContent = "";
        }, 2000);
      } catch (_) {
        if (status) status.textContent = "Select and copy the command above.";
      }
    });
  });
})();

/* ------------------------------------------------------------------
   4. Live 21-Tool Catalog Search & Category Filter
   ------------------------------------------------------------------ */
(() => {
  const search = document.getElementById("tool-search");
  const buttons = Array.from(document.querySelectorAll(".filter-btn"));
  const rows = Array.from(document.querySelectorAll("#tools-tbody tr"));
  if (!search || !rows.length) return;

  let activeCat = "all";

  function applyFilter() {
    const q = search.value.trim().toLowerCase();
    for (const row of rows) {
      const cat = row.dataset.cat || "";
      const text = row.textContent.toLowerCase();
      const matchCat = activeCat === "all" || cat === activeCat;
      const matchText = !q || text.includes(q);
      row.classList.toggle("is-hidden", !(matchCat && matchText));
    }
  }

  search.addEventListener("input", applyFilter);
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeCat = btn.dataset.cat || "all";
      buttons.forEach((b) => b.classList.toggle("is-active", b === btn));
      applyFilter();
    });
  });
})();

/* ------------------------------------------------------------------
   5. Client-Side Privacy Redaction Preview Sandbox (zero network)
   ------------------------------------------------------------------ */
(() => {
  const input = document.getElementById("sample-input");
  const customTerm = document.getElementById("custom-term");
  const output = document.getElementById("redacted-output");
  const hitsBadge = document.getElementById("redaction-hits");
  const checkboxes = Array.from(document.querySelectorAll("[data-preset]"));
  if (!input || !output) return;

  function luhnValid(digits) {
    if (digits.length < 13 || digits.length > 19 || !/^\d+$/.test(digits)) return false;
    let sum = 0;
    for (let i = 0; i < digits.length; i++) {
      let n = digits.charCodeAt(digits.length - 1 - i) - 48;
      if (i % 2 === 1) {
        n *= 2;
        if (n > 9) n -= 9;
      }
      sum += n;
    }
    return sum % 10 === 0;
  }

  const PRESETS = {
    ssn: {
      re: /(?<![A-Za-z0-9])(?!000|666)\d{3}[-\s](?!00)\d{2}[-\s](?!0000)\d{4}(?![A-Za-z0-9])/g,
      repl: "[REDACTED:SSN]",
    },
    credit_card: {
      re: /(?<![A-Za-z0-9])(?:\d[ -]*?){13,19}(?![A-Za-z0-9])/g,
      repl: "[REDACTED:CARD]",
      luhn: true,
    },
    email: {
      re: /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g,
      repl: "[REDACTED:EMAIL]",
    },
    phone: {
      re: /(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b/g,
      repl: "[REDACTED:PHONE]",
    },
    secrets: {
      re: /(?:Bearer\s+[A-Za-z0-9\-._~+/]+=*|\bsk-[A-Za-z0-9_-]{16,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z\-_]{35}\b)/g,
      repl: "[REDACTED:SECRET]",
    },
    bank_account: {
      re: /\b(?:routing|acct|account|iban|swift)\s*(?:#|no\.?|number)?\s*[:=-]?\s*[A-Z0-9-]{6,24}\b/gi,
      repl: "[REDACTED:BANK]",
    },
    ipv4: {
      re: /\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b/g,
      repl: "[REDACTED:IP]",
    },
  };

  function escapeRegex(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function runPreview() {
    let text = input.value;
    let totalHits = 0;

    for (const cb of checkboxes) {
      if (!cb.checked) continue;
      const spec = PRESETS[cb.value];
      if (!spec) continue;
      if (spec.luhn) {
        text = text.replace(spec.re, (m) => {
          const digits = m.replace(/\D/g, "");
          if (luhnValid(digits)) {
            totalHits += 1;
            return spec.repl;
          }
          return m;
        });
      } else {
        text = text.replace(spec.re, () => {
          totalHits += 1;
          return spec.repl;
        });
      }
    }

    const term = customTerm ? customTerm.value.trim() : "";
    if (term) {
      const rx = new RegExp(`(?<![A-Za-z0-9])${escapeRegex(term)}(?![A-Za-z0-9])`, "gi");
      text = text.replace(rx, () => {
        totalHits += 1;
        return "[REDACTED:CUSTOM]";
      });
    }

    output.textContent = text;
    if (hitsBadge) {
      hitsBadge.textContent = `${totalHits} redaction${totalHits === 1 ? "" : "s"}`;
    }
  }

  input.addEventListener("input", runPreview);
  if (customTerm) customTerm.addEventListener("input", runPreview);
  checkboxes.forEach((cb) => cb.addEventListener("change", runPreview));
  runPreview();
})();
