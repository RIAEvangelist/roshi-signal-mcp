"use strict";

/* ------------------------------------------------------------------
   0. Standards-Compliant Auto-Language Init & 10-Locale Switcher
   ------------------------------------------------------------------ */
(() => {
  const SUPPORTED_LOCALES = ["en", "es", "fr", "de", "pt", "ar", "zh", "ja", "hi", "vi"];
  const RTL_LOCALES = new Set(["ar"]);
  const STORAGE_KEYS = ["roshi_signal_site_lang", "tw_locale"];

  const LOCALE_NAMES = {
    en: "English",
    es: "Español",
    fr: "Français",
    de: "Deutsch",
    pt: "Português",
    ar: "العربية",
    zh: "中文",
    ja: "日本語",
    hi: "हिन्दी",
    vi: "Tiếng Việt",
  };

  const DICT = {
    en: {
      "skip.content": "Skip to content",
      "lang.label": "Language",
      "nav.menu": "Menu",
      "nav.overview": "Overview",
      "nav.clients": "All AIs & Install",
      "nav.capabilities": "Capabilities & Watch",
      "nav.privacy": "Privacy & Security",
      "nav.tools": "27 MCP Tools",
      "nav.github": "GitHub",
      "hero.title_lead": "One local Signal MCP.",
      "hero.title_span": "Every major AI, zero cloud relay.",
      "hero.cta_kicker": "Install in seconds",
      "hero.cta_heading": "Start with one command in Antigravity",
      "copy.button": "Copy",
      "copy.ok": "Copied to clipboard.",
      "copy.fail": "Select and copy the command above.",
      "cards.kicker": "Explore the Sanctuary",
      "cards.heading": "Concise Topic Guides",
      "clients.heading": "Works with every major AI client",
      "capabilities.heading": "Core capabilities",
      "watch.heading": "Watch & trigger automation",
      "privacy.heading": "Ignore lists, text redaction & live preview",
      "privacy.preview_title": "Interactive redaction preview",
      "tools.heading": "All 27 MCP tools",
      "tools.lead": "Filter the live MCP tool catalog by category or keyword.",
      "tools.search_placeholder": "Filter tools (e.g. account, redact, resume, watch, desktop, hosting)...",
      "tools.filter_all": "All (27)",
      "tools.status": "{n} matching tools",
      "footer.back_top": "Back to top ↑",
      "i18n.switched": "Language set to {name}.",
    },
    es: {
      "skip.content": "Saltar al contenido",
      "lang.label": "Idioma",
      "nav.menu": "Menú",
      "nav.overview": "Resumen",
      "nav.clients": "IAs e Instalación",
      "nav.capabilities": "Capacidades y Vigilancia",
      "nav.privacy": "Privacidad y Seguridad",
      "nav.tools": "27 Herramientas MCP",
      "nav.github": "GitHub",
      "hero.title_lead": "Un MCP local de Signal.",
      "hero.title_span": "Toda IA principal, sin retransmisión en la nube.",
      "hero.cta_kicker": "Instala en segundos",
      "hero.cta_heading": "Empieza con un comando en Antigravity",
      "copy.button": "Copiar",
      "copy.ok": "Copiado al portapapeles.",
      "copy.fail": "Selecciona y copia el comando.",
      "cards.kicker": "Explora el Santuario",
      "cards.heading": "Guías por tema",
      "clients.heading": "Funciona con cada cliente de IA",
      "capabilities.heading": "Capacidades principales",
      "watch.heading": "Automatización y disparadores",
      "privacy.heading": "Listas de exclusión, censura y vista previa",
      "privacy.preview_title": "Vista previa interactiva de censura",
      "tools.heading": "Las 27 herramientas MCP",
      "tools.lead": "Filtra el catálogo MCP por categoría o palabra clave.",
      "tools.search_placeholder": "Filtrar herramientas (ej. account, redact, resume, watch)...",
      "tools.filter_all": "Todas (27)",
      "tools.status": "{n} herramientas coinciden",
      "footer.back_top": "Volver arriba ↑",
      "i18n.switched": "Idioma cambiado a {name}.",
    },
    fr: {
      "skip.content": "Aller au contenu",
      "lang.label": "Langue",
      "nav.menu": "Menu",
      "nav.overview": "Aperçu",
      "nav.clients": "IAs et Installation",
      "nav.capabilities": "Capacités et Veille",
      "nav.privacy": "Confidentialité et Sécurité",
      "nav.tools": "27 Outils MCP",
      "nav.github": "GitHub",
      "hero.title_lead": "Un MCP Signal local.",
      "hero.title_span": "Chaque grande IA, zéro relais cloud.",
      "hero.cta_kicker": "Installation rapide",
      "hero.cta_heading": "Démarrez avec une commande Antigravity",
      "copy.button": "Copier",
      "copy.ok": "Copié dans le presse-papiers.",
      "copy.fail": "Sélectionnez et copiez la commande.",
      "cards.kicker": "Explorer le Sanctuaire",
      "cards.heading": "Guides thématiques concis",
      "clients.heading": "Compatible avec tous les clients IA",
      "capabilities.heading": "Capacités principales",
      "watch.heading": "Veille et déclencheurs",
      "privacy.heading": "Listes d'exclusion, caviardage et aperçu",
      "privacy.preview_title": "Aperçu interactif du caviardage",
      "tools.heading": "Les 27 outils MCP",
      "tools.lead": "Filtrez le catalogue MCP par catégorie ou mot-clé.",
      "tools.search_placeholder": "Filtrer les outils (ex. account, redact, watch)...",
      "tools.filter_all": "Tous (27)",
      "tools.status": "{n} outils correspondants",
      "footer.back_top": "Haut de page ↑",
      "i18n.switched": "Langue définie sur {name}.",
    },
    de: {
      "skip.content": "Zum Inhalt springen",
      "lang.label": "Sprache",
      "nav.menu": "Menü",
      "nav.overview": "Übersicht",
      "nav.clients": "KIs & Installation",
      "nav.capabilities": "Funktionen & Watch",
      "nav.privacy": "Datenschutz & Sicherheit",
      "nav.tools": "27 MCP-Tools",
      "nav.github": "GitHub",
      "hero.title_lead": "Ein lokaler Signal-MCP.",
      "hero.title_span": "Jede große KI, ohne Cloud-Relay.",
      "hero.cta_kicker": "In Sekunden installiert",
      "hero.cta_heading": "Starte mit einem Befehl in Antigravity",
      "copy.button": "Kopieren",
      "copy.ok": "In die Zwischenablage kopiert.",
      "copy.fail": "Befehl markieren und kopieren.",
      "cards.kicker": "Sanctuary entdecken",
      "cards.heading": "Kompakte Themen-Leitfäden",
      "clients.heading": "Funktioniert mit jedem KI-Client",
      "capabilities.heading": "Kernfunktionen",
      "watch.heading": "Watch-Regeln & Automation",
      "privacy.heading": "Sperrlisten, Schwärzung & Live-Vorschau",
      "privacy.preview_title": "Interaktive Schwärzungsvorschau",
      "tools.heading": "Alle 27 MCP-Tools",
      "tools.lead": "Live-Katalog nach Kategorie oder Stichwort filtern.",
      "tools.search_placeholder": "Tools filtern (z. B. account, redact, watch)...",
      "tools.filter_all": "Alle (27)",
      "tools.status": "{n} passende Tools",
      "footer.back_top": "Nach oben ↑",
      "i18n.switched": "Sprache auf {name} gesetzt.",
    },
    pt: {
      "skip.content": "Ir para o conteúdo",
      "lang.label": "Idioma",
      "nav.menu": "Menu",
      "nav.overview": "Visão geral",
      "nav.clients": "IAs e Instalação",
      "nav.capabilities": "Recursos e Monitoramento",
      "nav.privacy": "Privacidade e Segurança",
      "nav.tools": "27 Ferramentas MCP",
      "nav.github": "GitHub",
      "hero.title_lead": "Um MCP local do Signal.",
      "hero.title_span": "Todas as principais IAs, sem nuvem.",
      "hero.cta_kicker": "Instale em segundos",
      "hero.cta_heading": "Comece com um comando no Antigravity",
      "copy.button": "Copiar",
      "copy.ok": "Copiado para a área de transferência.",
      "copy.fail": "Selecione e copie o comando acima.",
      "cards.kicker": "Explore o Santuário",
      "cards.heading": "Guias diretos por tópico",
      "clients.heading": "Funciona com todos os clientes de IA",
      "capabilities.heading": "Recursos principais",
      "watch.heading": "Automação e gatilhos",
      "privacy.heading": "Listas de bloqueio, tarjamento e prévia",
      "privacy.preview_title": "Prévia interativa de tarjamento",
      "tools.heading": "Todas as 27 ferramentas MCP",
      "tools.lead": "Filtre o catálogo MCP por categoria ou palavra-chave.",
      "tools.search_placeholder": "Filtrar ferramentas (ex. account, redact, watch)...",
      "tools.filter_all": "Todas (27)",
      "tools.status": "{n} ferramentas encontradas",
      "footer.back_top": "Voltar ao topo ↑",
      "i18n.switched": "Idioma definido para {name}.",
    },
    ar: {
      "skip.content": "تخطي إلى المحتوى",
      "lang.label": "اللغة",
      "nav.menu": "القائمة",
      "nav.overview": "نظرة عامة",
      "nav.clients": "نماذج الذكاء والتثبيت",
      "nav.capabilities": "القدرات والمراقبة",
      "nav.privacy": "الخصوصية والأمان",
      "nav.tools": "٢٧ أداة MCP",
      "nav.github": "GitHub",
      "hero.title_lead": "خادم Signal MCP محلي واحد.",
      "hero.title_span": "لكل منصات الذكاء الاصطناعي دون وسيط سحابي.",
      "hero.cta_kicker": "تثبيت في ثوانٍ",
      "hero.cta_heading": "ابدأ بأمر واحد في Antigravity",
      "copy.button": "نسخ",
      "copy.ok": "تم النسخ إلى الحافظة.",
      "copy.fail": "حدد الأمر أعلاه وانسخه.",
      "cards.kicker": "استكشف الملاذ",
      "cards.heading": "أدلة موضوعية موجزة",
      "clients.heading": "يعمل مع كل عملاء الذكاء الاصطناعي",
      "capabilities.heading": "القدرات الأساسية",
      "watch.heading": "أتمتة المراقبة والمشغلات",
      "privacy.heading": "قوائم التجاهل، التنقيح والمعاينة",
      "privacy.preview_title": "معاينة التنقيح التفاعلية",
      "tools.heading": "جميع أدوات MCP الـ ٢٧",
      "tools.lead": "تصفية أدوات MCP حسب الفئة أو الكلمة المفتاحية.",
      "tools.search_placeholder": "تصفية الأدوات (مثل account, redact, watch)...",
      "tools.filter_all": "الكل (27)",
      "tools.status": "{n} أداة مطابقة",
      "footer.back_top": "العودة للأعلى ↑",
      "i18n.switched": "تم ضبط اللغة إلى {name}.",
    },
    zh: {
      "skip.content": "跳至正文",
      "lang.label": "语言",
      "nav.menu": "菜单",
      "nav.overview": "概览",
      "nav.clients": "AI 客户端与安装",
      "nav.capabilities": "核心功能与监听",
      "nav.privacy": "隐私与安全",
      "nav.tools": "27 个 MCP 工具",
      "nav.github": "GitHub",
      "hero.title_lead": "一个本地 Signal MCP。",
      "hero.title_span": "适配所有主流 AI，零云端中继。",
      "hero.cta_kicker": "秒级安装",
      "hero.cta_heading": "在 Antigravity 中一条命令即可启动",
      "copy.button": "复制",
      "copy.ok": "已复制到剪贴板。",
      "copy.fail": "请选中并复制上方命令。",
      "cards.kicker": "探索文档",
      "cards.heading": "主题指南",
      "clients.heading": "支持所有主流 AI 客户端",
      "capabilities.heading": "核心能力",
      "watch.heading": "监听与自动触发",
      "privacy.heading": "忽略列表、文本脱敏与实时预览",
      "privacy.preview_title": "交互式脱敏预览",
      "tools.heading": "全部 27 个 MCP 工具",
      "tools.lead": "按类别或关键词筛选实时 MCP 工具目录。",
      "tools.search_placeholder": "筛选工具（如 account, redact, watch）...",
      "tools.filter_all": "全部 (27)",
      "tools.status": "共匹配 {n} 个工具",
      "footer.back_top": "返回顶部 ↑",
      "i18n.switched": "语言已切换为 {name}。",
    },
    ja: {
      "skip.content": "本文へスキップ",
      "lang.label": "言語",
      "nav.menu": "メニュー",
      "nav.overview": "概要",
      "nav.clients": "AIとインストール",
      "nav.capabilities": "機能と監視",
      "nav.privacy": "プライバシーとセキュリティ",
      "nav.tools": "27 MCP ツール",
      "nav.github": "GitHub",
      "hero.title_lead": "ローカル専用 Signal MCP。",
      "hero.title_span": "主要 AI すべてに対応、クラウド中継ゼロ。",
      "hero.cta_kicker": "数秒で導入",
      "hero.cta_heading": "Antigravity で1コマンド起動",
      "copy.button": "コピー",
      "copy.ok": "クリップボードにコピーしました。",
      "copy.fail": "上のコマンドを選択してコピーしてください。",
      "cards.kicker": "ガイドを探す",
      "cards.heading": "トピック別ガイド",
      "clients.heading": "主要な AI クライアントに対応",
      "capabilities.heading": "主な機能",
      "watch.heading": "監視とトリガー自動化",
      "privacy.heading": "除外リスト・マスキング・プレビュー",
      "privacy.preview_title": "インタラクティブ・マスキング",
      "tools.heading": "全 27 MCP ツール",
      "tools.lead": "カテゴリまたはキーワードで絞り込みます。",
      "tools.search_placeholder": "ツールを検索 (例: account, redact, watch)...",
      "tools.filter_all": "すべて (27)",
      "tools.status": "{n} 件のツールが一致",
      "footer.back_top": "先頭へ戻る ↑",
      "i18n.switched": "言語を {name} に変更しました。",
    },
    hi: {
      "skip.content": "सामग्री पर जाएं",
      "lang.label": "भाषा",
      "nav.menu": "मेनू",
      "nav.overview": "सारांश",
      "nav.clients": "सभी AI और इंस्टॉल",
      "nav.capabilities": "क्षमताएं और वॉच",
      "nav.privacy": "गोपनीयता और सुरक्षा",
      "nav.tools": "27 MCP टूल्स",
      "nav.github": "GitHub",
      "hero.title_lead": "एक स्थानीय Signal MCP.",
      "hero.title_span": "हर प्रमुख AI, शून्य क्लाउड रिले।",
      "hero.cta_kicker": "सेकंड में इंस्टॉल",
      "hero.cta_heading": "Antigravity में एक कमांड से शुरू करें",
      "copy.button": "कॉपी",
      "copy.ok": "क्लिपबोर्ड पर कॉपी हो गया।",
      "copy.fail": "ऊपर दिया कमांड चुनें और कॉपी करें।",
      "cards.kicker": "सैंक्चुअरी देखें",
      "cards.heading": "संक्षिप्त विषय मार्गदर्शिका",
      "clients.heading": "हर प्रमुख AI क्लाइंट के साथ काम करता है",
      "capabilities.heading": "मुख्य क्षमताएं",
      "watch.heading": "वॉच और ट्रिगर ऑटोमेशन",
      "privacy.heading": "इग्नोर लिस्ट, रिडैक्शन और प्रीव्यू",
      "privacy.preview_title": "इंटरैक्टिव रिडैक्शन प्रीव्यू",
      "tools.heading": "सभी 27 MCP टूल्स",
      "tools.lead": "श्रेणी या कीवर्ड से MCP टूल सूची फ़िल्टर करें।",
      "tools.search_placeholder": "टूल्स फ़िल्टर करें (जैसे account, redact, watch)...",
      "tools.filter_all": "सभी (27)",
      "tools.status": "{n} मिलते हुए टूल्स",
      "footer.back_top": "ऊपर जाएं ↑",
      "i18n.switched": "भाषा {name} पर सेट की गई।",
    },
    vi: {
      "skip.content": "Chuyển tới nội dung",
      "lang.label": "Ngôn ngữ",
      "nav.menu": "Menu",
      "nav.overview": "Tổng quan",
      "nav.clients": "AI & Cài đặt",
      "nav.capabilities": "Tính năng & Theo dõi",
      "nav.privacy": "Quyền riêng tư & Bảo mật",
      "nav.tools": "27 Công cụ MCP",
      "nav.github": "GitHub",
      "hero.title_lead": "Một Signal MCP cục bộ.",
      "hero.title_span": "Mọi AI lớn, không chuyển tiếp đám mây.",
      "hero.cta_kicker": "Cài đặt trong vài giây",
      "hero.cta_heading": "Bắt đầu với một lệnh trên Antigravity",
      "copy.button": "Sao chép",
      "copy.ok": "Đã sao chép vào khay nhớ tạm.",
      "copy.fail": "Hãy chọn và sao chép lệnh ở trên.",
      "cards.kicker": "Khám phá Sanctuary",
      "cards.heading": "Hướng dẫn theo chủ đề",
      "clients.heading": "Hoạt động với mọi ứng dụng AI",
      "capabilities.heading": "Tính năng cốt lõi",
      "watch.heading": "Tự động hóa & cảnh báo",
      "privacy.heading": "Danh sách bỏ qua, che dữ liệu & xem trước",
      "privacy.preview_title": "Xem trước che dữ liệu trực tiếp",
      "tools.heading": "Tất cả 27 công cụ MCP",
      "tools.lead": "Lọc danh mục công cụ MCP theo nhóm hoặc từ khóa.",
      "tools.search_placeholder": "Lọc công cụ (vd: account, redact, watch)...",
      "tools.filter_all": "Tất cả (27)",
      "tools.status": "{n} công cụ phù hợp",
      "footer.back_top": "Lên đầu trang ↑",
      "i18n.switched": "Đã đặt ngôn ngữ sang {name}.",
    },
  };

  function normalizeLocale(tag) {
    if (!tag || typeof tag !== "string") return "";
    const cleaned = tag.trim().replace(/_/g, "-");
    if (!cleaned) return "";
    try {
      if (typeof Intl !== "undefined" && typeof Intl.Locale === "function") {
        const loc = new Intl.Locale(cleaned);
        const base = (loc.language || "").toLowerCase();
        if (SUPPORTED_LOCALES.includes(base)) return base;
      }
    } catch (_) {}
    const head = cleaned.toLowerCase().split("-")[0];
    return SUPPORTED_LOCALES.includes(head) ? head : "";
  }

  function readQueryLang() {
    try {
      const p = new URLSearchParams(window.location.search || "");
      return normalizeLocale(p.get("lang") || "");
    } catch (_) {
      return "";
    }
  }

  function readStoredLang() {
    try {
      for (const key of STORAGE_KEYS) {
        const val = window.localStorage && window.localStorage.getItem(key);
        const norm = normalizeLocale(val || "");
        if (norm) return norm;
      }
    } catch (_) {}
    return "";
  }

  function persistLang(code) {
    try {
      for (const key of STORAGE_KEYS) {
        if (window.localStorage) window.localStorage.setItem(key, code);
      }
    } catch (_) {}
  }

  function detectLocale() {
    const q = readQueryLang();
    if (q) return q;
    const saved = readStoredLang();
    if (saved) return saved;
    const candidates = Array.isArray(navigator.languages) && navigator.languages.length
      ? navigator.languages
      : [navigator.language || "en"];
    for (const cand of candidates) {
      const norm = normalizeLocale(cand);
      if (norm) return norm;
    }
    return "en";
  }

  let currentLocale = detectLocale();

  function t(key, vars) {
    const pack = DICT[currentLocale] || DICT.en;
    let msg = (pack && pack[key]) || DICT.en[key] || "";
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        msg = msg.replace(new RegExp("\\{" + k + "\\}", "g"), String(v));
      }
    }
    return msg;
  }

  function applyTranslations(announce = false) {
    const dir = RTL_LOCALES.has(currentLocale) ? "rtl" : "ltr";
    document.documentElement.lang = currentLocale;
    document.documentElement.dir = dir;

    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      const val = t(key);
      if (val) el.textContent = val;
    });

    document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      const val = t(key);
      if (val) el.setAttribute("placeholder", val);
    });

    document.querySelectorAll("[data-i18n-aria-label]").forEach((el) => {
      const key = el.getAttribute("data-i18n-aria-label");
      const val = t(key);
      if (val) el.setAttribute("aria-label", val);
    });

    const select = document.getElementById("site-lang-select");
    if (select && select.value !== currentLocale) {
      select.value = currentLocale;
    }

    const filterStatus = document.getElementById("filter-status");
    if (filterStatus && typeof window.__signalSyncFilterCount === "function") {
      window.__signalSyncFilterCount();
    }

    if (announce) {
      const status = document.getElementById("site-i18n-status");
      if (status) {
        status.textContent = t("i18n.switched", { name: LOCALE_NAMES[currentLocale] || currentLocale });
      }
    }
  }

  function setLocale(next, opts = {}) {
    const norm = normalizeLocale(next) || "en";
    currentLocale = norm;
    if (opts.persist !== false) persistLang(norm);
    applyTranslations(opts.announce !== false);
    return currentLocale;
  }

  const select = document.getElementById("site-lang-select");
  if (select) {
    select.addEventListener("change", () => setLocale(select.value, { persist: true, announce: true }));
  }

  applyTranslations(false);

  window.RoshiSignalSiteI18n = Object.freeze({
    SUPPORTED_LOCALES,
    RTL_LOCALES,
    normalizeLocale,
    detectLocale,
    setLocale,
    t,
    getLocale: () => currentLocale,
  });
})();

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
        const i18n = window.RoshiSignalSiteI18n;
        if (status) status.textContent = (i18n && i18n.t("copy.ok")) || "Copied to clipboard.";
        setTimeout(() => {
          if (status) status.textContent = "";
        }, 2000);
      } catch (_) {
        const i18n = window.RoshiSignalSiteI18n;
        if (status) status.textContent = (i18n && i18n.t("copy.fail")) || "Select and copy the command above.";
      }
    });
  });
})();

/* ------------------------------------------------------------------
   4. Live 27-Tool Catalog Search & Category Filter
   ------------------------------------------------------------------ */
(() => {
  const search = document.getElementById("tool-search");
  const buttons = Array.from(document.querySelectorAll(".filter-btn"));
  const rows = Array.from(document.querySelectorAll("#tools-tbody tr"));
  const filterStatus = document.getElementById("filter-status");
  if (!search || !rows.length) return;

  let activeCat = "all";

  function syncCount(visible) {
    if (!filterStatus) return;
    const count = typeof visible === "number"
      ? visible
      : rows.filter((r) => !r.classList.contains("is-hidden")).length;
    const i18n = window.RoshiSignalSiteI18n;
    filterStatus.textContent = (i18n && i18n.t("tools.status", { n: count })) || `${count} matching tools`;
  }

  function applyFilter() {
    const q = search.value.trim().toLowerCase();
    let visible = 0;
    for (const row of rows) {
      const cat = row.dataset.cat || "";
      const text = row.textContent.toLowerCase();
      const matchCat = activeCat === "all" || cat === activeCat;
      const matchText = !q || text.includes(q);
      const show = matchCat && matchText;
      row.classList.toggle("is-hidden", !show);
      if (show) visible += 1;
    }
    syncCount(visible);
  }

  window.__signalSyncFilterCount = () => syncCount();

  search.addEventListener("input", applyFilter);
  buttons.forEach((btn) => {
    btn.setAttribute("aria-pressed", btn.classList.contains("is-active") ? "true" : "false");
    btn.addEventListener("click", () => {
      activeCat = btn.dataset.cat || "all";
      buttons.forEach((b) => {
        const isOn = b === btn;
        b.classList.toggle("is-active", isOn);
        b.setAttribute("aria-pressed", String(isOn));
      });
      applyFilter();
    });
  });

  applyFilter();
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
