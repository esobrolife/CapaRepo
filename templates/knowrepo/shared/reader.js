(function () {
  const THEME_KEY = "capa-knowledge-theme";

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    const btn = document.getElementById("themeToggle");
    if (btn) {
      btn.textContent = theme === "dark" ? "☀️ 淺色" : "🌙 深色";
    }
    window.dispatchEvent(new CustomEvent("themechange", { detail: { theme } }));
  }

  function initTheme() {
    let saved;
    try { saved = localStorage.getItem(THEME_KEY); } catch { /* sandboxed preview */ }
    const preferred =
      saved ||
      (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light");
    applyTheme(preferred);

    const btn = document.getElementById("themeToggle");
    if (btn) {
      btn.addEventListener("click", () => {
        const current = document.documentElement.getAttribute("data-theme") || "light";
        const next = current === "dark" ? "light" : "dark";
        try { localStorage.setItem(THEME_KEY, next); } catch { /* sandboxed preview */ }
        applyTheme(next);
      });
    }
  }

  function initTOC() {
    const tocList = document.getElementById("tocList");
    const article = document.querySelector(".article-main");
    if (!tocList || !article) return;

    const headings = article.querySelectorAll("h2, h3");
    if (!headings.length) return;

    headings.forEach((h, idx) => {
      if (!h.id) {
        h.id = "sec-" + (idx + 1);
      }
      const li = document.createElement("li");
      if (h.tagName === "H3") li.className = "toc-h3";
      const a = document.createElement("a");
      a.href = "#" + h.id;
      a.textContent = h.textContent;
      li.appendChild(a);
      tocList.appendChild(li);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initTOC();
  });
})();
