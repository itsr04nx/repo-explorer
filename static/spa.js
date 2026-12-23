/* Lightweight Zero-Reload SPA Engine for repo.rohan.run.place (GitHub Turbo-style transitions & progress bar) */
(function () {
  "use strict";

  const CACHE_TTL_MS = 25000;
  const CACHE_MAX = 32;
  const cache = new Map(); // url -> { html, ts }
  let navSeq = 0;
  let barTimer = null;
  let barTrickle = null;
  let curWidth = 0;

  function ensureBar() {
    let bar = document.getElementById("spa-progress");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "spa-progress";
      bar.className = "gh-turbo-bar";
      document.body.appendChild(bar);
    }
    return bar;
  }

  function setBar(pct) {
    curWidth = pct;
    const bar = ensureBar();
    bar.style.width = pct + "%";
  }

  function barStart() {
    const bar = ensureBar();
    clearTimeout(barTimer);
    clearInterval(barTrickle);
    bar.classList.remove("done");
    bar.style.transition = "none";
    setBar(0);
    // Delay slightly so instant cached hits don't flicker at all (exact GitHub Turbo feel)
    barTimer = setTimeout(() => {
      bar.classList.add("active");
      bar.style.transition = "width 220ms cubic-bezier(0.2, 0.8, 0.2, 1), opacity 180ms ease";
      setBar(18);
      barTrickle = setInterval(() => {
        if (curWidth < 86) {
          setBar(curWidth + Math.max(1.2, (88 - curWidth) * 0.14));
        }
      }, 240);
    }, 90);
  }

  function barDone() {
    const bar = ensureBar();
    clearTimeout(barTimer);
    clearInterval(barTrickle);
    if (!bar.classList.contains("active")) return;
    bar.style.transition = "width 140ms ease-out, opacity 220ms ease 100ms";
    setBar(100);
    bar.classList.add("done");
    barTimer = setTimeout(() => {
      bar.classList.remove("active", "done");
      bar.style.transition = "none";
      setBar(0);
    }, 340);
  }

  function cacheSet(url, html) {
    if (cache.size >= CACHE_MAX) {
      const oldest = cache.keys().next().value;
      if (oldest) cache.delete(oldest);
    }
    cache.set(url, { html, ts: Date.now() });
  }

  function cacheGet(url) {
    const hit = cache.get(url);
    if (!hit) return null;
    if (Date.now() - hit.ts > CACHE_TTL_MS) {
      cache.delete(url);
      return null;
    }
    return hit.html;
  }

  function isNavigableLink(a) {
    if (!a || !a.href) return false;
    if (a.target && a.target !== "_self") return false;
    if (a.hasAttribute("download") || a.hasAttribute("data-no-spa")) return false;
    let u;
    try { u = new URL(a.href, location.href); } catch { return false; }
    if (u.origin !== location.origin) return false;
    if (u.pathname === location.pathname && u.search === location.search && u.hash) return false;
    if (/^\/(static|icons|avatars|sync|api)\//.test(u.pathname)) return false;
    if (/^\/repo\/[^/]+\/raw\//.test(u.pathname)) return false;
    return true;
  }

  async function fetchHtml(url) {
    const cached = cacheGet(url);
    if (cached) return cached;
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "X-SPA-Nav": "1" },
    });
    const ct = res.headers.get("content-type") || "";
    if (!res.ok || !ct.includes("text/html")) {
      throw new Error("non-html:" + res.status);
    }
    const html = await res.text();
    cacheSet(url, html);
    return html;
  }

  function syncHeadLinks(doc) {
    const existing = new Set(
      Array.from(document.head.querySelectorAll('link[rel="stylesheet"]')).map((l) => l.getAttribute("href"))
    );
    doc.head.querySelectorAll('link[rel="stylesheet"]').forEach((l) => {
      const href = l.getAttribute("href");
      if (href && !existing.has(href)) {
        const clone = document.createElement("link");
        clone.rel = "stylesheet";
        clone.href = href;
        document.head.appendChild(clone);
      }
    });
  }

  function runScripts(container) {
    const scripts = Array.from(container.querySelectorAll("script"));
    for (const old of scripts) {
      if ((old.type || "").toLowerCase() === "application/json") continue;
      const s = document.createElement("script");
      for (const attr of old.attributes) s.setAttribute(attr.name, attr.value);
      if (!old.src) s.textContent = old.textContent;
      old.parentNode.replaceChild(s, old);
    }
  }

  function applyHtml(url, html, push, hash) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const newRoot = doc.getElementById("spa-root");
    const curRoot = document.getElementById("spa-root");
    if (!newRoot || !curRoot) {
      location.href = url;
      return;
    }

    const newTabs = doc.querySelector(".gh-nav-tabs");
    const curTabs = document.querySelector(".gh-nav-tabs");
    if (newTabs && curTabs) curTabs.innerHTML = newTabs.innerHTML;

    syncHeadLinks(doc);
    newRoot.querySelectorAll('link[rel="stylesheet"]').forEach((l) => {
      const href = l.getAttribute("href");
      if (href && !document.head.querySelector(`link[rel="stylesheet"][href="${href}"]`)) {
        const c = document.createElement("link");
        c.rel = "stylesheet";
        c.href = href;
        document.head.appendChild(c);
      }
    });

    // Smooth GitHub-style fade-in swap (no bright spinner, no white flash)
    curRoot.classList.remove("spa-enter");
    curRoot.innerHTML = newRoot.innerHTML;
    document.title = doc.title || document.title;
    void curRoot.offsetWidth;
    curRoot.classList.add("spa-enter");

    runScripts(curRoot);

    if (push) {
      history.pushState({ spa: true, url }, "", url + (hash || ""));
    }
    if (hash) {
      const target = document.getElementById(hash.slice(1));
      if (target) { target.scrollIntoView(); return; }
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  async function navigate(rawUrl, push = true) {
    const u = new URL(rawUrl, location.href);
    const full = u.pathname + u.search;
    const hash = u.hash || "";
    const mySeq = ++navSeq;
    const curRoot = document.getElementById("spa-root");
    const isHit = Boolean(cacheGet(full));
    if (!isHit) {
      barStart();
      if (curRoot) curRoot.classList.add("spa-loading");
    }
    try {
      const html = await fetchHtml(full);
      if (mySeq !== navSeq) return;
      if (curRoot) curRoot.classList.remove("spa-loading");
      applyHtml(full, html, push, hash);
    } catch {
      location.href = rawUrl;
    } finally {
      if (mySeq === navSeq) {
        if (curRoot) curRoot.classList.remove("spa-loading");
        barDone();
      }
    }
  }

  // Hover/focus prefetch so clicks feel instant
  let hoverTimer = null;
  document.addEventListener("pointerenter", (e) => {
    const a = e.target && e.target.closest && e.target.closest("a");
    if (!isNavigableLink(a)) return;
    const u = new URL(a.href, location.href);
    const full = u.pathname + u.search;
    if (cacheGet(full)) return;
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(() => { fetchHtml(full).catch(() => {}); }, 65);
  }, true);

  // Intercept same-origin clicks
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target && e.target.closest && e.target.closest("a");
    if (!isNavigableLink(a)) return;
    e.preventDefault();
    navigate(a.href, true);
  });

  // Intercept GET/POST forms softly
  document.addEventListener("submit", async (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || form.hasAttribute("data-no-spa")) return;
    const method = (form.method || "GET").toUpperCase();
    const action = form.getAttribute("action") || location.pathname;
    let u;
    try { u = new URL(action, location.href); } catch { return; }
    if (u.origin !== location.origin) return;

    if (method === "GET") {
      e.preventDefault();
      const params = new URLSearchParams(new FormData(form));
      const qs = params.toString();
      navigate(u.pathname + (qs ? "?" + qs : ""), true);
      return;
    }
    if (method === "POST" && u.pathname.startsWith("/actions")) {
      e.preventDefault();
      barStart();
      try {
        const res = await fetch(u.pathname + u.search, {
          method: "POST",
          credentials: "same-origin",
          body: new FormData(form),
        });
        cache.clear();
        const dest = new URL(res.url || location.href, location.href);
        const html = await res.text();
        if (res.ok && (res.headers.get("content-type") || "").includes("text/html")) {
          applyHtml(dest.pathname + dest.search, html, true, "");
        } else {
          location.href = dest.href;
        }
      } catch {
        form.submit();
      } finally {
        barDone();
      }
    }
  });

  window.addEventListener("popstate", () => {
    navigate(location.pathname + location.search + location.hash, false);
  });

  window.RepoSPA = { navigate, clearCache: () => cache.clear() };
})();
