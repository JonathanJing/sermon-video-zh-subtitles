// Blocking script: applies the saved palette and picks the language before CSS paints. External on
// purpose, so the page works under script-src 'self' (docs/web-frontend-modernization-policy.zh.md).
// Dark is the default; light is the reviewer's override and does not follow the system.
// Language: a ?lang=zh|en link wins and is remembered, then the reviewer's saved choice, then
// Chinese: the pages are Chinese by default and English is the reviewer's explicit switch
// (2026-11-30). i18n.mjs reads the result.
(() => {
  const key = "sermon-review-theme", langKey = "sermon-review-lang";
  const root = document.documentElement;

  function remember(value) {
    try { localStorage.setItem(langKey, value); return true; } catch { return false; }
  }
  function pickLang() {
    const url = new URL(location.href), asked = url.searchParams.get("lang");
    if (asked === "zh" || asked === "en") {
      // Once remembered, the parameter leaves the address, so going back never undoes a later choice.
      if (remember(asked)) { url.searchParams.delete("lang"); history.replaceState(history.state, "", url); }
      return asked;
    }
    let saved = null;
    try { saved = localStorage.getItem(langKey); } catch { /* fall through to Chinese */ }
    if (saved === "zh" || saved === "en") return saved;
    return "zh";                                   // Chinese unless the reviewer switched
  }
  const lang = pickLang(), en = lang === "en";
  root.dataset.lang = lang;
  root.lang = en ? "en" : "zh-Hans";
  // English text is put in by i18n.mjs; review.css keeps the body hidden until it has run, so the
  // Chinese in the HTML does not flash first. If the module never arrives, show the page anyway.
  if (en) setTimeout(() => { root.dataset.i18n = "ready"; }, 2000);

  function apply(theme) {
    const dark = theme !== "light";
    root.dataset.theme = dark ? "dark" : "light";
    const themeColor = document.querySelector('meta[name="theme-color"]');
    if (themeColor) themeColor.content = dark ? "#141b1a" : "#f5f3eb";
    const colorScheme = document.querySelector('meta[name="color-scheme"]');
    if (colorScheme) colorScheme.content = dark ? "dark" : "light";
    const button = document.getElementById("theme-toggle");
    if (button) {
      button.textContent = en ? (dark ? "Dark" : "Light") : (dark ? "深色" : "浅色");
      button.setAttribute("aria-label", en ? (dark ? "Switch to light mode" : "Switch to dark mode")
        : (dark ? "切换到浅色模式" : "切换到深色模式"));
    }
  }
  let saved = "dark";
  try { saved = localStorage.getItem(key); } catch { /* dark also works without storage */ }
  apply(saved);
  document.addEventListener("DOMContentLoaded", () => {
    apply(root.dataset.theme);
    window.addEventListener("storage", event => {
      if (event.key === key) apply(event.newValue === "light" ? "light" : "dark");
    });
    const button = document.getElementById("theme-toggle");
    if (button) button.addEventListener("click", () => {
      const theme = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem(key, theme); } catch { /* still switches for this page */ }
      apply(theme);
    });
    // The language button names the language it switches to, in that language. Switching reloads the
    // page: every page keeps its draft on this device, so nothing the reviewer marked is lost.
    const other = en ? "zh" : "en";
    const toggle = document.getElementById("lang-toggle");
    if (!toggle) return;
    toggle.textContent = en ? "中文" : "EN";
    toggle.lang = en ? "zh-Hans" : "en";
    toggle.setAttribute("aria-label", en ? "切换到中文" : "Switch to English");
    toggle.addEventListener("click", () => {
      if (remember(other)) return location.reload();
      const url = new URL(location.href);       // no storage: carry the choice in the address instead
      url.searchParams.set("lang", other);
      location.replace(url);
    });
  });
})();
