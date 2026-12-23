/* GitHub-style searchable Quick Repo Switcher (SPA-ready, Ctrl/Cmd+K) */
(function () {
  "use strict";

  const RECENT_KEY = "homelab_recent_repos";
  const MAX_RECENT = 5;

  let repos = [];
  let filtered = [];
  let activeIdx = 0;
  let isOpen = false;
  let activeTrigger = null;
  let backdrop = null;
  let panel = null;
  let inputEl = null;
  let clearEl = null;
  let listEl = null;
  let countEl = null;

  function loadRepos() {
    const tag = document.getElementById("repo-switcher-data");
    if (!tag) return repos;
    try {
      const parsed = JSON.parse(tag.textContent || "[]");
      if (Array.isArray(parsed)) repos = parsed;
    } catch (_) {}
    return repos;
  }

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function getRecent() {
    try {
      const arr = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
      return Array.isArray(arr) ? arr : [];
    } catch (_) {
      return [];
    }
  }

  function recordRecent(id) {
    if (!id) return;
    try {
      const next = [id].concat(getRecent().filter((x) => x !== id)).slice(0, MAX_RECENT);
      localStorage.setItem(RECENT_KEY, JSON.stringify(next));
    } catch (_) {}
  }

  function currentRepoInfo() {
    const m = location.pathname.match(/^\/repo\/([^/]+)(?:\/(commits|actions|contributors|live))?(?:\/|$)/);
    if (!m) return { id: "", subtab: "" };
    return { id: decodeURIComponent(m[1]), subtab: m[2] || "" };
  }

  function targetUrl(repoId) {
    const cur = currentRepoInfo();
    if (cur.subtab && ["commits", "actions", "contributors", "live"].includes(cur.subtab)) {
      return `/repo/${encodeURIComponent(repoId)}/${cur.subtab}`;
    }
    return `/repo/${encodeURIComponent(repoId)}`;
  }

  function highlight(text, tokens) {
    const raw = String(text || "");
    if (!tokens.length) return esc(raw);
    const low = raw.toLowerCase();
    const hits = new Array(raw.length).fill(false);
    for (const tok of tokens) {
      if (!tok) continue;
      let start = 0;
      while (true) {
        const idx = low.indexOf(tok, start);
        if (idx === -1) break;
        for (let i = idx; i < idx + tok.length; i++) hits[i] = true;
        start = idx + 1;
      }
    }
    let out = "";
    let inMark = false;
    for (let i = 0; i < raw.length; i++) {
      if (hits[i] && !inMark) { out += "<mark>"; inMark = true; }
      if (!hits[i] && inMark) { out += "</mark>"; inMark = false; }
      out += esc(raw[i]);
    }
    if (inMark) out += "</mark>";
    return out;
  }

  function scoreRepo(r, q, tokens) {
    if (!q) return 1;
    const id = (r.id || "").toLowerCase();
    const name = (r.name || "").toLowerCase();
    const cat = (r.category || "").toLowerCase();
    const node = (r.node || "").toLowerCase();
    const desc = (r.desc || "").toLowerCase();
    const hay = `${id} ${name} ${cat} ${node} ${desc}`;
    for (const t of tokens) {
      if (!hay.includes(t)) return 0;
    }
    let sc = 10;
    if (id === q) sc += 1000;
    else if (id.startsWith(q)) sc += 300;
    else if (id.includes(q)) sc += 140;
    if (name.includes(q)) sc += 60;
    if (cat.includes(q)) sc += 30;
    if (node.includes(q)) sc += 15;
    // Slight preference for shorter id on tie
    sc += Math.max(0, 30 - id.length);
    return sc;
  }

  function ensureDom() {
    if (panel) return;
    backdrop = document.createElement("div");
    backdrop.className = "gh-rs-backdrop";
    backdrop.setAttribute("data-rs-backdrop", "1");

    panel = document.createElement("div");
    panel.className = "gh-rs-panel";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Switch repository");
    panel.innerHTML = [
      '<div class="gh-rs-head">',
      '  <span>Switch repository</span>',
      '  <button type="button" class="gh-rs-close" data-rs-close aria-label="Close">',
      '    <svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor"><path d="M3.72 3.72a.75.75 0 0 1 1.06 0L8 6.94l3.22-3.22a.749.749 0 0 1 1.275.326.749.749 0 0 1-.215.734L9.06 8l3.22 3.22a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215L8 9.06l-3.22 3.22a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042L6.94 8 3.72 4.78a.75.75 0 0 1 0-1.06Z"/></svg>',
      '  </button>',
      '</div>',
      '<div class="gh-rs-search-wrap">',
      '  <svg class="gh-rs-search-ico" width="14" height="14" viewBox="0 0 16 16" fill="currentColor"><path d="M10.68 11.74a6 6 0 0 1-7.922-8.982 6 6 0 0 1 8.982 7.922l3.04 3.04a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215ZM11.5 7a4.499 4.499 0 1 0-8.997 0A4.499 4.499 0 0 0 11.5 7Z"/></svg>',
      '  <input type="text" class="gh-rs-input" placeholder="Filter repositories..." autocomplete="off" spellcheck="false" aria-label="Filter repositories">',
      '  <button type="button" class="gh-rs-clear" data-rs-clear aria-label="Clear filter">&times;</button>',
      '</div>',
      '<div class="gh-rs-list" role="listbox"></div>',
      '<div class="gh-rs-foot">',
      '  <span class="gh-rs-hints"><span><kbd>&uarr;</kbd><kbd>&darr;</kbd> navigate</span><span><kbd>&crarr;</kbd> open</span><span><kbd>esc</kbd> close</span></span>',
      '  <span class="mono" data-rs-count></span>',
      '</div>',
    ].join("");

    document.body.appendChild(backdrop);
    document.body.appendChild(panel);

    inputEl = panel.querySelector(".gh-rs-input");
    clearEl = panel.querySelector("[data-rs-clear]");
    listEl = panel.querySelector(".gh-rs-list");
    countEl = panel.querySelector("[data-rs-count]");

    backdrop.addEventListener("click", close);
    panel.querySelector("[data-rs-close]").addEventListener("click", close);
    clearEl.addEventListener("click", () => {
      inputEl.value = "";
      renderList();
      inputEl.focus();
    });

    inputEl.addEventListener("input", () => {
      activeIdx = 0;
      renderList();
    });

    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (filtered.length) {
          activeIdx = (activeIdx + 1) % filtered.length;
          syncActiveRow();
        }
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (filtered.length) {
          activeIdx = (activeIdx - 1 + filtered.length) % filtered.length;
          syncActiveRow();
        }
      } else if (e.key === "Enter") {
        e.preventDefault();
        const pick = filtered[activeIdx];
        if (pick) selectRepo(pick.id);
      } else if (e.key === "Escape") {
        e.preventDefault();
        close();
      }
    });

    listEl.addEventListener("mousemove", (e) => {
      const btn = e.target.closest("[data-rs-idx]");
      if (!btn) return;
      const i = parseInt(btn.getAttribute("data-rs-idx"), 10);
      if (!Number.isNaN(i) && i !== activeIdx) {
        activeIdx = i;
        syncActiveRow(false);
      }
    });

    listEl.addEventListener("click", (e) => {
      const a = e.target.closest("[data-rs-repo]");
      if (!a) return;
      e.preventDefault();
      selectRepo(a.getAttribute("data-rs-repo"));
    });
  }

  function renderItemHtml(r, idx, tokens, curId) {
    const isCur = r.id === curId;
    const isAct = idx === activeIdx;
    const href = targetUrl(r.id);
    const sub = r.desc || r.name || "";
    const check = isCur
      ? '<svg class="gh-rs-check" width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-label="Current"><path d="M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z"/></svg>'
      : '<svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor" opacity="0.5"><path d="M8.22 2.97a.75.75 0 0 1 1.06 0l4.25 4.25a.75.75 0 0 1 0 1.06l-4.25 4.25a.751.751 0 0 1-1.042-.018.751.751 0 0 1-.018-1.042l2.97-2.97H3.75a.75.75 0 0 1 0-1.5h7.44L8.22 4.03a.75.75 0 0 1 0-1.06Z"/></svg>';
    return (
      `<a class="gh-rs-item${isAct ? " active" : ""}" href="${esc(href)}" role="option" aria-selected="${isAct}" data-rs-idx="${idx}" data-rs-repo="${esc(r.id)}">` +
      `<img class="gh-rs-item-ico" src="${esc((r.icon && /^https?:\/\//.test(r.icon)) ? r.icon : "https://ui.rohan.run.place/brand/assets/repo/icon-128.png")}" alt="">` +
      `<div class="gh-rs-item-body">` +
      `<div class="gh-rs-item-top">` +
      `<span class="gh-rs-item-id"><span class="gh-rs-item-org">rohan-homelab/</span>${highlight(r.id, tokens)}</span>` +
      `<span class="gh-rs-item-cat">${highlight(r.category || "", tokens)}</span>` +
      `</div>` +
      `<div class="gh-rs-item-sub">${highlight(sub, tokens)}</div>` +
      `</div>` +
      `<div class="gh-rs-item-right">${isCur ? '<span>current</span>' : ''}${check}</div>` +
      `</a>`
    );
  }

  function renderList() {
    loadRepos();
    const rawQ = (inputEl.value || "").trim();
    const q = rawQ.toLowerCase();
    const tokens = q ? q.split(/\s+/).filter(Boolean) : [];
    clearEl.classList.toggle("visible", rawQ.length > 0);

    const cur = currentRepoInfo();
    const recents = getRecent();

    let rows = [];
    if (!q) {
      const byId = new Map(repos.map((r) => [r.id, r]));
      const recentRows = [];
      const seen = new Set();
      if (cur.id && byId.has(cur.id)) {
        recentRows.push(byId.get(cur.id));
        seen.add(cur.id);
      }
      for (const rid of recents) {
        if (byId.has(rid) && !seen.has(rid)) {
          recentRows.push(byId.get(rid));
          seen.add(rid);
        }
      }
      const rest = repos.filter((r) => !seen.has(r.id));
      filtered = recentRows.concat(rest);
      if (activeIdx >= filtered.length) activeIdx = 0;

      if (!filtered.length) {
        listEl.innerHTML = '<div class="gh-rs-empty">No repositories found.</div>';
      } else {
        let html = "";
        if (recentRows.length) {
          html += '<div class="gh-rs-group">Current &amp; recent</div>';
          recentRows.forEach((r, i) => { html += renderItemHtml(r, i, [], cur.id); });
        }
        if (rest.length) {
          html += '<div class="gh-rs-group">All repositories</div>';
          rest.forEach((r, j) => { html += renderItemHtml(r, recentRows.length + j, [], cur.id); });
        }
        listEl.innerHTML = html;
      }
    } else {
      rows = repos
        .map((r) => ({ r, sc: scoreRepo(r, q, tokens) }))
        .filter((x) => x.sc > 0)
        .sort((a, b) => b.sc - a.sc)
        .map((x) => x.r);
      filtered = rows;
      if (activeIdx >= filtered.length) activeIdx = 0;
      if (!filtered.length) {
        listEl.innerHTML = `<div class="gh-rs-empty">No repositories match <strong>${esc(rawQ)}</strong>.</div>`;
      } else {
        listEl.innerHTML = filtered.map((r, i) => renderItemHtml(r, i, tokens, cur.id)).join("");
      }
    }

    countEl.textContent = `${filtered.length} / ${repos.length} repos`;
  }

  function syncActiveRow(scroll = true) {
    const els = listEl.querySelectorAll("[data-rs-idx]");
    els.forEach((el) => {
      const i = parseInt(el.getAttribute("data-rs-idx"), 10);
      const on = i === activeIdx;
      el.classList.toggle("active", on);
      el.setAttribute("aria-selected", on ? "true" : "false");
      if (on && scroll) el.scrollIntoView({ block: "nearest" });
    });
  }

  function positionAnchored(trigger) {
    const rect = trigger.getBoundingClientRect();
    const panelW = Math.min(400, window.innerWidth - 24);
    let left = rect.left;
    if (left + panelW > window.innerWidth - 12) {
      left = Math.max(12, window.innerWidth - panelW - 12);
    }
    const top = Math.min(window.innerHeight - 160, rect.bottom + 6);
    panel.style.left = `${left}px`;
    panel.style.top = `${top}px`;
  }

  function open(trigger, asModal) {
    ensureDom();
    loadRepos();
    const modalMode = Boolean(asModal) || !trigger;
    isOpen = true;
    activeTrigger = trigger || null;
    if (activeTrigger) activeTrigger.setAttribute("aria-expanded", "true");

    backdrop.classList.toggle("modal", modalMode);
    panel.classList.toggle("modal", modalMode);
    if (!modalMode && trigger) {
      positionAnchored(trigger);
    } else {
      panel.style.left = "";
      panel.style.top = "";
    }

    backdrop.classList.add("open");
    panel.classList.add("open");
    inputEl.value = "";
    activeIdx = 0;
    renderList();
    setTimeout(() => { inputEl.focus(); inputEl.select(); }, 0);
  }

  function close() {
    if (!isOpen) return;
    isOpen = false;
    if (backdrop) backdrop.classList.remove("open", "modal");
    if (panel) panel.classList.remove("open", "modal");
    if (activeTrigger) {
      activeTrigger.setAttribute("aria-expanded", "false");
      activeTrigger = null;
    }
  }

  function selectRepo(repoId) {
    recordRecent(repoId);
    const dest = targetUrl(repoId);
    close();
    if (window.RepoSPA && typeof window.RepoSPA.navigate === "function") {
      window.RepoSPA.navigate(dest, true);
    } else {
      location.href = dest;
    }
  }

  // Record current repo on load & SPA nav
  function trackCurrent() {
    const cur = currentRepoInfo();
    if (cur.id) recordRecent(cur.id);
  }
  trackCurrent();

  // Delegated click handler so SPA swaps keep triggers working automatically
  document.addEventListener("click", (e) => {
    const btn = e.target && e.target.closest && e.target.closest("[data-repo-switcher-open]");
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    if (isOpen && activeTrigger === btn) {
      close();
    } else {
      if (isOpen) close();
      open(btn, false);
    }
  });

  // Global keyboard shortcut: Ctrl+K / Cmd+K
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (isOpen) {
        close();
      } else {
        open(null, true);
      }
      return;
    }
    if (e.key === "Escape" && isOpen) {
      e.preventDefault();
      close();
    }
  });

  window.addEventListener("resize", () => {
    if (isOpen && activeTrigger && !panel.classList.contains("modal")) {
      positionAnchored(activeTrigger);
    }
  });

  window.RepoSwitcher = { open, close, selectRepo };
})();
