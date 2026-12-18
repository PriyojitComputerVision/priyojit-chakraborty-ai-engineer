// The visitor's font style (Stella), page size (Max and Mini) and light or dark
// view, chosen on the home page, applied on every page of the site. Loaded in
// <head>, before the page draws, so nothing flickers.
(function applyTextPrefs() {
  try {
    const font = localStorage.getItem("font.style");
    if (["classic", "readable", "friendly", "typewriter"].includes(font)) {
      document.documentElement.dataset.font = font;
    }
    const zoom = Number(localStorage.getItem("zoom.page"));
    if ([0.8, 0.9, 1.1, 1.25, 1.4, 1.6].includes(zoom)) {
      document.documentElement.style.setProperty("--page-zoom", String(zoom));
    }
  } catch { /* storage blocked: the defaults stay */ }
})();

// Light or dark view: the visitor's choice (the sun/moon button in the header),
// otherwise the device's setting. The colours come from scripts/theme_tokens.py.
(function applyTheme() {
  let theme = null;
  try {
    const saved = localStorage.getItem("view.theme");
    if (saved === "light" || saved === "dark") theme = saved;
  } catch { /* storage blocked: follow the device */ }
  if (!theme) {
    const prefersLight = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
    theme = prefersLight ? "light" : "dark";
  }
  document.documentElement.dataset.theme = theme;
})();
