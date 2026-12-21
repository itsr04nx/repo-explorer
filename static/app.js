(function () {
  const THEME_KEY = "rui-theme";
  function readCookie() { const m = document.cookie.match(/(?:^|;\s*)rui_theme=(dark|light)(?:;|$)/); return m ? m[1] : null; }
  function writeCookie(t) { const h = location.hostname || ""; const d = (h.endsWith(".rohan.run.place") || h === "rohan.run.place") ? "; Domain=.rohan.run.place" : ""; const sec = location.protocol === "https:" ? "; Secure" : ""; document.cookie = `rui_theme=${t}; Path=/; Max-Age=31536000; SameSite=Lax${d}${sec}`; }

  function preferredTheme() {
    const saved = readCookie() || localStorage.getItem(THEME_KEY) || localStorage.getItem("homelab_repo_theme");
    if (saved === "light" || saved === "dark") return saved;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem(THEME_KEY, t); writeCookie(t);
    const lbl = document.getElementById("theme-label");
    if (lbl) lbl.textContent = t === "dark" ? "Dark" : "Light";
    const sun = document.getElementById("icon-sun");
    const moon = document.getElementById("icon-moon");
    if (sun && moon) {
      sun.style.display = t === "dark" ? "inline" : "none";
      moon.style.display = t === "dark" ? "none" : "inline";
    }
  }

  applyTheme(preferredTheme());

  window.toggleTheme = function () {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(cur === "dark" ? "light" : "dark");
  };

  document.addEventListener("DOMContentLoaded", function () {
    applyTheme(preferredTheme());

    // / keyboard shortcut for global search
    document.addEventListener("keydown", function (e) {
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes((document.activeElement || {}).tagName)) {
        const s = document.getElementById("global-search");
        if (s) { e.preventDefault(); s.focus(); }
      }
    });

    // Repo card live filtering
    const repoFilter = document.getElementById("repo-filter-input");
    const cards = Array.from(document.querySelectorAll("[data-repo-card]"));
    let activeCat = "all";

    function filterCards() {
      const q = (repoFilter ? repoFilter.value : "").trim().toLowerCase();
      cards.forEach((c) => {
        const hay = (c.dataset.search || "").toLowerCase();
        const cat = c.dataset.category || "";
        const matchQ = !q || hay.includes(q);
        const matchC = activeCat === "all" || cat === activeCat;
        c.style.display = matchQ && matchC ? "" : "none";
      });
    }
    if (repoFilter) repoFilter.addEventListener("input", filterCards);
    document.querySelectorAll("[data-cat-pill]").forEach((btn) => {
      btn.addEventListener("click", function () {
        document.querySelectorAll("[data-cat-pill]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        activeCat = btn.dataset.catPill || "all";
        filterCards();
      });
    });

    // File tree quick filter
    const fileFilter = document.getElementById("file-filter-input");
    if (fileFilter) {
      const rows = Array.from(document.querySelectorAll("[data-file-row]"));
      fileFilter.addEventListener("input", function () {
        const q = fileFilter.value.trim().toLowerCase();
        rows.forEach((r) => {
          r.style.display = !q || (r.dataset.filename || "").toLowerCase().includes(q) ? "" : "none";
        });
      });
    }

    // Line number deep link highlight (#L12 or #L12-L20)
    function highlightHashLines() {
      document.querySelectorAll(".code-line.targeted").forEach((el) => el.classList.remove("targeted"));
      const m = window.location.hash.match(/^#L(\d+)(?:-L(\d+))?$/);
      if (!m) return;
      const start = parseInt(m[1], 10);
      const end = m[2] ? parseInt(m[2], 10) : start;
      let firstEl = null;
      for (let i = Math.min(start, end); i <= Math.max(start, end); i++) {
        const row = document.getElementById("LC" + i);
        if (row) {
          row.classList.add("targeted");
          if (!firstEl) firstEl = row;
        }
      }
      if (firstEl) firstEl.scrollIntoView({ block: "center" });
    }
    highlightHashLines();
    window.addEventListener("hashchange", highlightHashLines);

    let lastLineClick = null;
    document.querySelectorAll(".line-num[data-line]").forEach((cell) => {
      cell.addEventListener("click", function (e) {
        const n = parseInt(cell.dataset.line, 10);
        if (e.shiftKey && lastLineClick !== null && lastLineClick !== n) {
          const lo = Math.min(lastLineClick, n);
          const hi = Math.max(lastLineClick, n);
          history.replaceState(null, "", `#L${lo}-L${hi}`);
        } else {
          lastLineClick = n;
          history.replaceState(null, "", `#L${n}`);
        }
        highlightHashLines();
      });
    });

    // Copy code button
    const copyBtn = document.getElementById("copy-code-btn");
    if (copyBtn) {
      copyBtn.addEventListener("click", async function () {
        const src = document.getElementById("raw-code-source");
        if (!src) return;
        try {
          await navigator.clipboard.writeText(src.value);
          const old = copyBtn.textContent;
          copyBtn.textContent = "Copied!";
          setTimeout(() => { copyBtn.textContent = old; }, 1500);
        } catch (err) {
          copyBtn.textContent = "Failed";
        }
      });
    }
  });
})();
