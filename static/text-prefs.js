// The visitor's font style (Stella) and page size (Max and Mini), chosen on the
// home page, applied on the site's other pages too. Loaded in <head>, before the
// page draws, so nothing flickers.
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
