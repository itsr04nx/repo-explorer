"""Portal-wide views: live services matrix, GitHub uplink, activity feed, code search."""
from __future__ import annotations

import base64
import html
import json
import re
import os
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from .config import LANG_COLORS, REPOS_REGISTRY
from .git_ops import format_size, get_repo_summary, git, parse_iso_rel, rel_time
from .render import highlight_lines, icon_dir_svg, icon_file_svg, page_shell, render_commit_link, render_markdown
from .services import gh_api_cached, probe_service_health, render_avatar, resolve_repo_endpoints

def render_services_matrix(user: Dict[str, str]) -> bytes:
    health = probe_service_health(force=True)
    summaries = [get_repo_summary(r) for r in REPOS_REGISTRY]
    rows = []
    for s in summaries:
        h = health.get(s["id"], {})
        is_up = bool(h.get("ok"))
        src = h.get("source", "")
        kid = h.get("kuma_id") or s.get("kuma_monitor_id")
        tip = f"Inherited from Uptime Kuma #{kid} ({h.get('kuma_name', '')}): {h.get('health_url', s.get('health_url', ''))}"
        if h.get("checked_at"):
            tip += f" · checked {h['checked_at']} UTC"
        kuma_tag = f'<div style="font-size:11px;color:var(--gh-fg-muted);margin-top:2px;">Uptime Kuma #{kid}</div>' if (src == "uptime-kuma" and kid) else ""
        rows.append(f"""
        <tr>
          <td><div style="display:flex;align-items:center;gap:10px;"><img src="{html.escape(s['icon'] if str(s['icon']).startswith(('http://', 'https://', '/')) else '/icons/' + str(s['icon']))}" style="width:28px;height:28px;object-fit:contain;border-radius:6px;"><div><a href="/repo/{html.escape(s['id'])}" style="font-weight:600;">{html.escape(s['name'])}</a><div style="font-size:12px;color:var(--gh-fg-muted);">{html.escape(s['category'])}</div></div></div></td>
          <td><span class="gh-badge {'gh-badge-green' if is_up else 'gh-badge-red'}" title="{html.escape(tip)}"><span class="{'live-dot' if is_up else 'live-dot down'}"></span> {h.get('code', 0)} · {h.get('ms', 0)}ms</span>{kuma_tag}</td>
          <td class="mono" style="font-size:12px;">{html.escape(s['version_str'])}</td>
          <td style="font-size:12px;">{html.escape(s['runtime'])}</td>
          <td>{html.escape(s['last_author'])} · {rel_time(s['last_ts'])}</td>
          <td><a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">Open ↗</a></td>
        </tr>""")
    body = f"""
    <main class="gh-container">
      <div class="gh-box">
        <div class="gh-box-header"><strong>Live Production Webapps, Dynamic Pages &amp; Services</strong><span class="gh-badge">{len(summaries)} services · URLs &amp; status inherited from Uptime Kuma</span></div>
        <table class="gh-table">
          <thead><tr><th>Service &amp; Source Repo</th><th>Health</th><th>Version</th><th>Runtime</th><th>Last Modified</th><th>Live App</th></tr></thead>
          <tbody>{''.join(rows)}</tbody>
        </table>
      </div>
    </main>"""
    return page_shell("Live Production Apps", "services", user, body, len(summaries))


def render_uplink_list(user: Dict[str, str]) -> bytes:
    r_its = gh_api_cached("users/itsr04nx/repos?per_page=100&sort=pushed", ttl=300) or []
    r_roh = gh_api_cached("users/r04nx/repos?per_page=100&sort=pushed", ttl=300) or []
    combined: List[Dict[str, Any]] = []
    if isinstance(r_its, list):
        combined.extend(r_its)
    if isinstance(r_roh, list):
        combined.extend(r_roh)
    combined.sort(key=lambda x: x.get("pushed_at") or "", reverse=True)

    linked_map = {r["github_uplink"]: r for r in REPOS_REGISTRY if r.get("github_uplink")}
    cards = []
    for repo in combined:
        full = repo.get("full_name", "")
        local = linked_map.get(full)
        lang = repo.get("language") or "Other"
        color = LANG_COLORS.get(lang, "#8b949e")
        local_ep = resolve_repo_endpoints(local) if local else None
        local_btn = f'<a class="gh-badge gh-badge-green" href="/repo/{html.escape(local["id"])}">Linked Local: {html.escape(local["id"])}</a>' if local else ""
        live_btn = f'<a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(local_ep["live_url"])}" target="_blank" rel="noopener">Live ↗</a>' if (local_ep and local_ep.get("live_url")) else ""
        cards.append(f"""
        <div class="repo-card" data-repo-card data-category="all" data-search="{html.escape(full + ' ' + (repo.get('description') or '') + ' ' + lang)}">
          <div class="repo-card-top">
            <img class="repo-icon-img" src="{html.escape(local['icon']) if (local and str(local['icon']).startswith(('http://','https://','/'))) else ('/icons/' + html.escape(local['icon']) if local else 'https://ui.rohan.run.place/brand/assets/repo/icon-128.png')}" alt="">
            <div style="min-width:0;flex:1;">
              <div class="repo-card-title-row">
                <a class="repo-card-name" href="/uplink/{html.escape(full)}">{html.escape(full)}</a>
                {local_btn}
              </div>
              <div class="repo-card-desc" style="margin-top:4px;">{html.escape(repo.get('description') or 'GitHub repository')}</div>
            </div>
          </div>
          <div class="repo-card-meta">
            <span><span class="lang-dot" style="background:{color}"></span>{html.escape(lang)}</span>
            <span>Pushed {parse_iso_rel(repo.get('pushed_at', ''))}</span>
            <span style="margin-left:auto;display:flex;gap:6px;">
              {live_btn}
              <a class="gh-btn gh-btn-sm" href="{html.escape(repo.get('html_url', '#'))}" target="_blank" rel="noopener">GitHub ↗</a>
            </span>
          </div>
        </div>""")

    body = f"""
    <main class="gh-container">
      <div class="gh-toolbar">
        <div>
          <h2 style="margin:0;font-size:18px;">GitHub Uplink Source of Truth (itsr04nx &amp; r04nx)</h2>
          <div style="font-size:12.5px;color:var(--gh-fg-muted);">Live metadata, READMEs, trees, commits, and syntax-highlighted files synced via GitHub API</div>
        </div>
        <input id="repo-filter-input" class="gh-search-input" style="max-width:300px;padding-left:12px;" type="search" placeholder="Filter GitHub repos...">
      </div>
      <div class="repo-grid">{''.join(cards)}</div>
    </main>"""
    return page_shell("GitHub Uplink", "uplink", user, body, len(REPOS_REGISTRY), len(combined))


def render_uplink_repo(owner: str, name: str, rel_path: str, blob_mode: bool, user: Dict[str, str]) -> bytes:
    slug = f"{owner}/{name}"
    meta = gh_api_cached(f"repos/{slug}", ttl=300)
    if not isinstance(meta, dict):
        return page_shell(slug, "uplink", user, f"<div class='gh-container'><div class='gh-box' style='padding:20px;'>Could not load {html.escape(slug)} from GitHub API.</div></div>")

    branch = meta.get("default_branch", "main")
    commits = gh_api_cached(f"repos/{slug}/commits?per_page=12", ttl=180) or []
    linked = next((r for r in REPOS_REGISTRY if r.get("github_uplink") == slug), None)
    linked_ep = resolve_repo_endpoints(linked) if linked else None

    header = f"""
    <div class="repo-hero">
      <div class="repo-hero-inner">
        <div class="repo-hero-row">
          <div class="repo-hero-title">
            <img src="{html.escape(linked['icon']) if (linked and str(linked['icon']).startswith(('http://','https://','/'))) else ('/icons/' + html.escape(linked['icon']) if linked else 'https://ui.rohan.run.place/brand/assets/repo/icon-128.png')}" style="width:30px;height:30px;object-fit:contain;border-radius:6px;">
            <h1><a href="/uplink">GitHub Uplink</a> / <a href="/uplink/{html.escape(slug)}">{html.escape(slug)}</a></h1>
            <span class="gh-badge gh-badge-blue">GitHub Source of Truth · {html.escape(branch)}</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            {f'<a class="gh-btn gh-btn-sm" href="/repo/{html.escape(linked["id"])}">Local Clone ({html.escape(linked["id"])})</a>' if linked else ''}
            {f'<a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(linked_ep["live_url"])}" target="_blank" rel="noopener">Open Live ↗</a>' if (linked_ep and linked_ep.get("live_url")) else ''}
            <a class="gh-btn gh-btn-sm" href="{html.escape(meta.get('html_url', '#'))}" target="_blank" rel="noopener">Open on GitHub ↗</a>
          </div>
        </div>
      </div>
    </div>"""

    if blob_mode and rel_path:
        item = gh_api_cached(f"repos/{slug}/contents/{urllib.parse.quote(rel_path)}?ref={urllib.parse.quote(branch)}", ttl=180)
        if isinstance(item, dict) and item.get("content"):
            raw_txt = base64.b64decode(item["content"]).decode("utf-8", errors="replace")
            if rel_path.lower().endswith(".md"):
                content_box = f'<div class="markdown-body">{render_markdown(raw_txt)}</div>'
            else:
                hi = highlight_lines(raw_txt, os.path.basename(rel_path))
                trs = "".join(f'<tr id="LC{idx}" class="code-line"><td class="line-num" data-line="{idx}">{idx}</td><td class="line-code"><div class="highlight">{h_ln}</div></td></tr>' for idx, h_ln in enumerate(hi, 1))
                content_box = f'<div class="code-table-wrap"><table class="code-table">{trs}</table></div>'
            body = f"""{header}<main class="gh-container"><div class="gh-box"><div class="gh-box-header"><strong class="mono">{html.escape(rel_path)}</strong><a class="gh-btn gh-btn-sm" href="/uplink/{html.escape(slug)}">Back to repo</a></div>{content_box}</div></main>"""
            return page_shell(f"{rel_path} · {slug}", "uplink", user, body, len(REPOS_REGISTRY))

    api_path = f"repos/{slug}/contents/{urllib.parse.quote(rel_path)}" if rel_path else f"repos/{slug}/contents"
    contents = gh_api_cached(api_path, ttl=180) or []
    rows = []
    if isinstance(contents, list):
        contents_sorted = sorted(contents, key=lambda x: (x.get("type") != "dir", (x.get("name") or "").lower()))
        for item in contents_sorted:
            is_d = item.get("type") == "dir"
            ip = item.get("path", "")
            href = f"/uplink/{html.escape(slug)}/{'tree' if is_d else 'blob'}/{urllib.parse.quote(ip)}"
            rows.append(f'<div class="file-row"><div class="file-name">{icon_dir_svg() if is_d else icon_file_svg()}<a href="{href}">{html.escape(item.get("name", ""))}</a></div><div></div><div class="file-author">{"" if is_d else format_size(int(item.get("size") or 0))}</div><div></div></div>')

    readme_html = ""
    if not rel_path:
        rm = gh_api_cached(f"repos/{slug}/readme", ttl=300)
        if isinstance(rm, dict) and rm.get("content"):
            rm_txt = base64.b64decode(rm["content"]).decode("utf-8", errors="replace")
            readme_html = f'<div class="gh-box"><div class="gh-box-header"><strong>README.md (GitHub Uplink)</strong></div><div class="markdown-body">{render_markdown(rm_txt)}</div></div>'

    cmt_list = ""
    if isinstance(commits, list):
        for c in commits[:10]:
            cm = c.get("commit") or {}
            msg = (cm.get("message") or "").splitlines()[0]
            auth = (cm.get("author") or {}).get("name", "")
            dt = parse_iso_rel((cm.get("author") or {}).get("date", ""))
            cmt_list += f'<div class="commit-row"><div>{render_commit_link(msg, c.get("html_url", "#"), ext=True)}<div style="font-size:12px;color:var(--gh-fg-muted);">{html.escape(auth)} · {dt}</div></div><span class="mono gh-badge">{c.get("sha", "")[:7]}</span></div>'

    body = f"""{header}
    <main class="gh-container">
      <div class="repo-layout">
        <div>
          <div class="gh-box"><div class="gh-box-header"><strong>Files at {html.escape(branch)}</strong><span class="gh-badge">{html.escape(rel_path or '/')}</span></div>{''.join(rows)}</div>
          {readme_html}
        </div>
        <aside>
          <div class="gh-box"><div class="gh-box-header"><strong>Recent GitHub Uplink Commits</strong></div>{cmt_list}</div>
        </aside>
      </div>
    </main>"""
    return page_shell(slug, "uplink", user, body, len(REPOS_REGISTRY))


def render_global_activity(user: Dict[str, str]) -> bytes:
    events: List[Dict[str, Any]] = []
    for r in REPOS_REGISTRY:
        if not os.path.isdir(os.path.join(r["path"], ".git")):
            continue
        lg = git(r["path"], "log", "-n", "12", "--format=%H%x1f%h%x1f%an%x1f%ae%x1f%at%x1f%s")
        if lg.returncode == 0:
            for ln in lg.stdout.splitlines():
                p = ln.split("\x1f")
                if len(p) >= 6:
                    events.append({
                        "repo_id": r["id"], "icon": r["icon"], "sha": p[0], "short": p[1],
                        "author": p[2], "email": p[3], "ts": int(p[4] or 0), "msg": p[5]
                    })
    events.sort(key=lambda x: -x["ts"])
    rows = []
    for e in events[:80]:
        rows.append(f"""
        <div class="commit-row">
          <div style="display:flex;align-items:center;gap:10px;min-width:0;flex:1;">
            <img src="{html.escape(e['icon'] if str(e['icon']).startswith(('http://', 'https://', '/')) else '/icons/' + str(e['icon']))}" style="width:24px;height:24px;object-fit:contain;border-radius:4px;">
            <div style="min-width:0;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <a class="gh-badge gh-badge-blue" href="/repo/{html.escape(e['repo_id'])}">{html.escape(e['repo_id'])}</a>
                {render_commit_link(e['msg'], f"/repo/{html.escape(e['repo_id'])}/commit/{e['sha']}", style="font-weight:600;color:var(--gh-fg);")}
              </div>
              <div style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--gh-fg-muted);margin-top:3px;">
                {render_avatar(e['author'], e['email'], 18)} <strong>{html.escape(e['author'])}</strong> modified {rel_time(e['ts'])}
              </div>
            </div>
          </div>
          <a class="gh-btn gh-btn-sm mono" href="/repo/{html.escape(e['repo_id'])}/commit/{e['sha']}">{e['short']}</a>
        </div>""")
    body = f"""
    <main class="gh-container">
      <div class="gh-box">
        <div class="gh-box-header"><strong>Audit &amp; Modification History Across All Core Repositories</strong><span class="gh-badge">Showing latest {min(len(events), 80)} commits</span></div>
        {''.join(rows)}
      </div>
    </main>"""
    return page_shell("Audit & History", "activity", user, body, len(REPOS_REGISTRY))


def _sg_highlight(text: str, terms: list) -> str:
    esc = html.escape(text)
    if not terms:
        return esc
    for t in sorted({x for x in terms if len(x) >= 2}, key=len, reverse=True)[:4]:
        try:
            rx = re.compile(re.escape(html.escape(t)), re.I)
            esc = rx.sub(lambda m: f'<mark class="sg-hl">{m.group(0)}</mark>', esc)
        except re.error:
            pass
    return esc


def render_search(q: str, user: Dict[str, str], mode: str = "search") -> bytes:
    from .code_intel import ENGINE
    q_clean = (q or "").strip()
    mode = (mode or "search").strip().lower()
    if mode not in ("search", "symbols", "refs", "correlate", "graph", "graphify", "chat"):
        mode = "search"
    st = ENGINE.status()

    def _mode_link(m_key: str, label: str) -> str:
        act = "active" if mode == m_key else ""
        href = f"/search?mode={m_key}" + (f"&q={urllib.parse.quote(q_clean)}" if q_clean and m_key != "graph" else "")
        return f'<a class="sg-mode {act}" href="{href}">{label}</a>'

    chips_html = "".join(
        f'<a class="sg-chip" href="/search?mode=search&q={urllib.parse.quote(cq)}">{html.escape(label)}</a>'
        for label, cq in [
            ("lang:python", "lang:python def "),
            ("type:symbol", "type:symbol avatar"),
            ("type:file", "type:file config"),
            ("type:diff", "type:diff avatar"),
            ("repo:myai", "repo:myai browser_batch"),
            ("Cross-repo /api/avatar", "/api/avatar"),
        ]
    )
    stat_html = (
        f'<span class="sg-stats">'
        f'<span>{st.get("repos", 0)} repos</span>&middot;'
        f'<span>{st.get("files", 0)} files</span>&middot;'
        f'<span>{st.get("symbols", 0)} symbols</span>&middot;'
        f'<span>{st.get("entities", 0)} links</span>'
        f'</span>'
    )

    placeholders = {
        "search": "repo:ai-gateway lang:python /regex/ type:symbol|file|diff query…",
        "symbols": "Symbol name or signature (e.g. callerAvatarImg, CodeIntel, browser_batch)…",
        "refs": "Identifier, route, or env var to find across ALL repos (e.g. FIRM_AI_KEY)…",
        "correlate": "Repo ID, endpoint, port, service, or symbol (e.g. ai-gateway, :4000, /api/avatar)…",
        "graph": "Filter or leave blank to view firm-wide repo coupling matrix…",
        "graphify": "Query Graphify AST graph (e.g. callerAvatarImg, browser_rpc, or 'repoA -> repoB')…",
        "chat": "Ask anything about all 15 firm codebases in natural language…",
    }

    if mode == "chat":
        repos_json = html.escape(json.dumps([r["id"] for r in REPOS_REGISTRY]))
        uname_disp = html.escape((user.get("name") or user.get("user") or "Rohan").strip())
        u_id = html.escape((user.get("user") or "rohan").strip())
        u_init = html.escape((uname_disp[:1] or "R").upper())
        try:
            from .code_intel import ENGINE as _ENG
            _ist = _ENG.status()
            st_repos = int(_ist.get("repos") or len(REPOS_REGISTRY))
            st_files = int(_ist.get("files") or 0)
            st_syms = int(_ist.get("symbols") or 0)
        except Exception:
            st_repos, st_files, st_syms = len(REPOS_REGISTRY), 0, 0
        body = f"""
        <div id="ds-app" class="ds-app" data-repos="{repos_json}" data-initial-q="{html.escape(q_clean)}" data-user-name="{uname_disp}">
          <div id="ds-sb-backdrop" class="ds-sb-backdrop"></div>
          <aside class="ds-sidebar" aria-label="Chat history">
            <div class="ds-sb-brand">
              <div class="ds-sb-brand-l">
                <span class="ds-brand-mark" aria-hidden="true">
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round">
                    <circle cx="12" cy="12" r="9"/>
                    <circle cx="12" cy="12" r="5" opacity="0.7"/>
                    <circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none"/>
                  </svg>
                </span>
                <span>Deep Search</span>
              </div>
              <button id="ds-sb-toggle" type="button" class="ds-sb-toggle" title="Collapse sidebar">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M9 3v18"/></svg>
              </button>
            </div>

            <div class="ds-sb-actions">
              <button id="ds-sb-new" type="button" class="ds-sb-new">
                <span class="ds-sb-new-l">
                  <span class="ds-sb-new-ico">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8"><path d="M12 5v14M5 12h14"/></svg>
                  </span>
                  <span>New chat</span>
                </span>
                <span class="ds-kbd">Ctrl+.</span>
              </button>
              <input id="ds-sb-filter" type="search" class="ds-sb-filter" placeholder="Search chats…" autocomplete="off" />
            </div>

            <div id="ds-sb-list" class="ds-sb-list">
              <div class="ds-sb-empty">Loading chats…</div>
            </div>

            <div class="ds-sb-foot">
              <div class="ds-sb-stats">{st_repos} repos · {st_files} files · {st_syms} symbols</div>
              <div class="ds-sb-foot-row">
                <a href="/" class="ds-sb-back">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M15 18l-6-6 6-6"/></svg>
                  <span>Repo Explorer</span>
                </a>
                <button id="ds-theme-btn" type="button" class="ds-theme-btn" title="Toggle light/dark theme">☀ Light</button>
              </div>
            </div>
          </aside>

          <section class="ds-main">
            <header class="ds-topbar">
              <div class="ds-tb-left">
                <button id="ds-sb-open-btn" type="button" class="ds-sb-open-btn" title="Show sidebar">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M9 3v18"/></svg>
                </button>
                <nav class="ds-tb-modes" aria-label="Search modes">
                  <a class="ds-tb-mode" href="/search?mode=search">Search</a>
                  <a class="ds-tb-mode" href="/search?mode=symbols">Symbols</a>
                  <a class="ds-tb-mode" href="/search?mode=refs">Refs</a>
                  <a class="ds-tb-mode" href="/search?mode=correlate">Correlate</a>
                  <a class="ds-tb-mode" href="/search?mode=graph">Matrix</a>
                  <a class="ds-tb-mode" href="/search?mode=graphify">Graphify</a>
                  <a class="ds-tb-mode active" href="/search?mode=chat">&#10024; Deep Search</a>
                </nav>
                <span id="ds-tb-title" class="ds-tb-title"></span>
              </div>
              <div class="ds-tb-right">
                <span class="ds-user-pill">
                  <img class="ds-user-av" src="/avatars/{u_id}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='inline-flex';"/>
                  <span class="ds-user-av" style="display:none;">{u_init}</span>
                  <span>{uname_disp}</span>
                </span>
              </div>
            </header>

            <div id="ds-scroll" class="ds-scroll">
              <div class="ds-scroll-inner">
                <div class="ds-hero">
                  <div class="ds-greeting">
                    <span class="ds-brand-mark" aria-hidden="true">
                      <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round">
                        <circle cx="12" cy="12" r="9"/>
                        <circle cx="12" cy="12" r="5" opacity="0.72"/>
                        <circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none"/>
                      </svg>
                    </span>
                    <span id="ds-greeting-txt">Good evening, {uname_disp}</span>
                  </div>
                  <div class="ds-greeting-sub">Ask, trace, and reason across all {st_repos} firm repositories with live Sourcegraph + Graphify tools</div>
                </div>

                <div id="ds-hero-composer-slot">
                  <div id="ds-composer" class="ds-composer">
                    <div id="sgc-ctx-row" class="ds-ctx-row"></div>
                    <textarea id="sgc-input" class="ds-textarea" placeholder="Ask, plan or search your codebases. Use @ to mention repositories…"></textarea>
                    <div class="ds-toolbar">
                      <div class="ds-tool-left">
                        <button id="sgc-at-btn" type="button" class="ds-tool-btn" title="Pin repository context">@</button>
                        <button id="sgc-prompt-btn" type="button" class="ds-tool-btn" title="Prompt templates">Prompts</button>
                        <span style="color:var(--gh-border);margin:0 2px;">|</span>
                        <div class="ds-model-wrap">
                          <button id="sgc-model-btn" type="button" class="ds-model-btn" title="Choose AI model tier">
                            <span class="ds-model-spark">&#10035;</span>
                            <span id="sgc-model-lbl">Firm Auto</span>
                            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M6 9l6 6 6-6"/></svg>
                          </button>
                          <div id="sgc-model-pop" class="ds-popover ds-popover-model"></div>
                        </div>
                      </div>
                      <div class="ds-split-wrap">
                        <button id="sgc-send" type="button" class="ds-send-main" title="Run as chat (Enter)">
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2z"/></svg>
                          <span>Ask</span>
                        </button>
                        <button id="sgc-send-chev" type="button" class="ds-send-chev" title="More run options">
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M6 9l6 6 6-6"/></svg>
                        </button>
                        <div id="sgc-run-menu" class="ds-popover ds-popover-menu">
                          <button id="sgc-opt-chat" type="button" class="ds-pop-item">
                            <span class="ds-pop-l">
                              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
                              <span>Run as chat</span>
                            </span>
                            <span class="ds-kbd">&#8629;</span>
                          </button>
                          <button id="sgc-opt-search" type="button" class="ds-pop-item">
                            <span class="ds-pop-l">
                              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="M21 21l-4.35-4.35"/></svg>
                              <span>Run as search</span>
                              <span class="ds-pop-beta">Beta</span>
                            </span>
                            <span class="ds-kbd">Alt+&#8629;</span>
                          </button>
                        </div>
                      </div>
                    </div>
                    <div id="sgc-at-pop" class="ds-popover ds-popover-left"></div>
                    <div id="sgc-prompt-pop" class="ds-popover ds-popover-left">
                      <button type="button" class="ds-pop-item" data-q="Trace where AI Gateway gets caller avatar URLs and every repo using /api/avatar">Trace /api/avatar cross-repo</button>
                      <button type="button" class="ds-pop-item" data-q="What is the shortest path from ai-gateway to myai and what is the blast radius if ai-gateway changes?">Blast radius for ai-gateway</button>
                      <button type="button" class="ds-pop-item" data-q="How does SSO auth work end to end between authelia-sso-portal and browser-gateway?">Explain SSO auth flow</button>
                      <button type="button" class="ds-pop-item" data-q="What are the top architectural hub functions (god nodes) across all firm repos?">Top god nodes &amp; hubs</button>
                    </div>
                  </div>
                </div>

                <div class="ds-cards">
                  <button type="button" class="ds-card" data-q="Document the architecture and main modules of @repo-explorer">
                    <span class="ds-card-ico"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/></svg></span>
                    <div><div class="ds-card-title">Document Code</div><div class="ds-card-sub">Map architecture &amp; entrypoints in a repo</div></div>
                  </button>
                  <button type="button" class="ds-card" data-q="Where does @ai-gateway get caller avatar URLs and which other repos reference /api/avatar?">
                    <span class="ds-card-ico"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.59 13.51l6.83 3.98M15.41 6.51l-6.82 3.98"/></svg></span>
                    <div><div class="ds-card-title">Trace Cross-Repo Flow</div><div class="ds-card-sub">Follow endpoints, callers &amp; dependencies</div></div>
                  </button>
                  <button type="button" class="ds-card" data-q="What is the shortest path from ai-gateway to myai, and which god nodes connect the firm codebase?">
                    <span class="ds-card-ico"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 8v4l3 3"/></svg></span>
                    <div><div class="ds-card-title">Blast Radius &amp; Hubs</div><div class="ds-card-sub">Shortest paths &amp; Graphify god nodes</div></div>
                  </button>
                  <button type="button" class="ds-card" data-q="Find any repeated helper patterns or potential code smells across @myai and @repo-explorer">
                    <span class="ds-card-ico"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="M21 21l-4.35-4.35"/></svg></span>
                    <div><div class="ds-card-title">Find Code Smells</div><div class="ds-card-sub">Review &amp; analyze cross-repo patterns</div></div>
                  </button>
                </div>

                <div class="ds-quick-row">
                  <button type="button" class="ds-quick-pill" data-q="How does SSO auth validate requests across authelia-sso-portal and browser-gateway?">Explore SSO validation</button>
                  <button type="button" class="ds-quick-pill" data-q="Where are /api/intel endpoints defined and called?">Discover code intel routes</button>
                  <button type="button" class="ds-quick-pill" data-q="How does AI Gateway failover across free providers in @ai-gateway?">Analyze AI failover</button>
                </div>

                <div class="ds-hints">
                  <span class="ds-hint-row"><span class="ds-kbd">@</span> <span>mention repos</span></span>
                  <span class="ds-hint-row"><span class="ds-kbd">Alt+&#8629;</span> <span>run as search</span></span>
                  <span class="ds-hint-row"><span class="ds-kbd">Ctrl+.</span> <span>new chat</span></span>
                </div>

                <div id="sgc-messages" class="ds-messages"></div>
              </div>
            </div>

            <div class="ds-dock">
              <div id="ds-dock-composer-slot" class="ds-dock-inner"></div>
              <div class="ds-dock-note">Deep Search cites live code from your {st_repos} firm repos &amp; Graphify AST graph · Always verify referenced lines.</div>
            </div>
          </section>
        </div>"""
        return page_shell("Deep Search · Code Search & Intel", "search", user, body, len(REPOS_REGISTRY))

    content_html = ""
    if mode == "graphify":
        def _gf(p: str) -> dict:
            try:
                with urllib.request.urlopen("http://127.0.0.1:17179" + p, timeout=8) as r:
                    return json.loads(r.read().decode("utf-8"))
            except Exception as exc:
                return {"error": str(exc)}
        gstat = _gf("/status")
        god = _gf("/god_nodes?limit=12")
        comms = _gf("/communities?limit=14")
        q_res = _gf("/query?q=" + urllib.parse.quote(q_clean) + "&mode=bfs&depth=2&limit=25") if q_clean and "->" not in q_clean else None
        p_res = None
        if "->" in q_clean:
            parts = [x.strip() for x in q_clean.split("->", 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                p_res = _gf(f"/path?a={urllib.parse.quote(parts[0])}&b={urllib.parse.quote(parts[1])}")
        aff_res = _gf("/affected?target=" + urllib.parse.quote(q_clean) + "&depth=2") if q_clean and "->" not in q_clean else None

        god_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<span class="sg-sym-badge">{n.get("degree",0)} deg</span>'
            f'<a class="gh-badge gh-badge-blue" href="/search?mode=graphify&q={urllib.parse.quote(str(n.get("label","")))}">{html.escape(str(n.get("label","")))}</a>'
            f'<span style="color:var(--gh-fg-muted);font-size:11.5px;">{html.escape(str(n.get("source_repo","")))} &middot; {html.escape(str(n.get("community_label","")))}</span>'
            f'</div></div>'
            for n in (god.get("god_nodes") or [])[:12]
        )
        comm_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<span class="sg-sym-badge class">C{html.escape(str(c.get("id","")))}</span>'
            f'<strong>{html.escape(str(c.get("label","")))}</strong>'
            f'<span class="gh-badge">{c.get("size",0)} nodes</span>'
            f'<span style="color:var(--gh-fg-muted);font-size:11.5px;">{html.escape(", ".join(c.get("repos") or []))}</span>'
            f'</div></div>'
            for c in (comms.get("communities") or [])[:14]
        )
        extra_html = ""
        if p_res:
            if p_res.get("found"):
                chain = " &rarr; ".join(f'<a class="sg-chip" href="/search?mode=graphify&q={urllib.parse.quote(str(n.get("label","")))}">{html.escape(str(n.get("label","")))}</a>' for n in p_res.get("nodes", []))
                extra_html += f'<div class="gh-box" style="margin-bottom:14px;"><div class="gh-box-header"><strong>Shortest Path ({p_res.get("length",0)} hops)</strong><span class="gh-badge">{p_res.get("took_ms",0)} ms</span></div><div class="sg-hit"><div class="sg-entity-pills">{chain}</div></div></div>'
            else:
                extra_html += f'<div class="gh-box" style="margin-bottom:14px;"><div class="gh-box-header"><strong>Shortest Path</strong></div><div class="sg-empty">{html.escape(str(p_res.get("error","No path found")))}</div></div>'
        if q_res:
            qn_rows = "".join(
                f'<div class="sg-hit"><div class="sg-hit-meta">'
                f'<span class="sg-sym-badge">{n.get("degree",0)} deg</span>'
                f'<a class="gh-badge gh-badge-blue" href="/search?mode=graphify&q={urllib.parse.quote(str(n.get("label","")))}">{html.escape(str(n.get("label","")))}</a>'
                f'<span class="mono" style="font-size:11.5px;color:var(--gh-fg-muted);">{html.escape(str(n.get("source_repo","")))} &middot; {html.escape(str(n.get("source_file","")))}</span>'
                f'</div></div>'
                for n in (q_res.get("nodes") or [])[:20]
            )
            br = " ".join(f'<span class="gh-badge">{html.escape(k)}: {v}</span>' for k, v in ((aff_res or {}).get("blast_radius_by_repo") or {}).items())
            extra_html += (
                f'<div class="gh-box" style="margin-bottom:14px;">'
                f'<div class="gh-box-header"><strong>Graphify BFS Subgraph for &ldquo;{html.escape(q_clean)}&rdquo;</strong>'
                f'<span>{br} <span class="gh-badge">{q_res.get("total_visited",0)} visited &middot; {q_res.get("took_ms",0)} ms</span></span></div>'
                f'{qn_rows or '<div class="sg-empty">No matching Graphify nodes found.</div>'}</div>'
            )
        meta_line = f'graphifyy v{html.escape(str(gstat.get("version","")))} &middot; {gstat.get("repos",0)} repos &middot; {gstat.get("nodes",0)} nodes &middot; {gstat.get("edges",0)} edges ({gstat.get("cross_repo_edges",0)} cross-repo) &middot; {gstat.get("communities",0)} communities'
        iframe_block = (
            '<div class="gh-box" style="margin-top:14px;"><div class="gh-box-header"><strong>Interactive Graphify Knowledge Graph</strong><a class="gh-btn gh-btn-sm" href="/search/graphify-html" target="_blank" rel="noopener">Open Fullscreen ↗</a></div>'
            '<div class="sg-iframe-wrap" style="border:0;border-radius:0;"><iframe src="/search/graphify-html" loading="lazy"></iframe></div></div>'
            if gstat.get("html_ready") else ""
        )
        content_html = f"""
        <div class="gh-box" style="margin-bottom:14px;">
          <div class="gh-box-header"><strong>Graphify Open-Source Core</strong><span class="gh-badge">{meta_line}</span></div>
          <div class="sg-empty" style="padding:12px 14px;">Powered by <code>graphifyy</code> (Tree-sitter AST + community clustering + BFS/DFS + shortest path + blast radius). Try <code>ai-gateway -> myai</code> for cross-repo shortest path, or click any god node below.</div>
        </div>
        {extra_html}
        <div class="sg-grid">
          <div class="gh-box"><div class="gh-box-header"><strong>God Nodes (Architectural Hubs)</strong><span class="gh-badge">{god.get("count",0)}</span></div>{god_rows or '<div class="sg-empty">Building graph…</div>'}</div>
          <div class="gh-box"><div class="gh-box-header"><strong>Subsystem Communities</strong><span class="gh-badge">{comms.get("total",0)}</span></div>{comm_rows or '<div class="sg-empty">Building graph…</div>'}</div>
        </div>
        {iframe_block}"""

    elif mode == "graph":
        g = ENGINE.dependency_graph()
        erows = ""
        for e in g["edges"][:50]:
            pills = "".join(
                f'<a class="sg-chip" href="/search?mode=correlate&q={urllib.parse.quote(s.split(":",1)[1])}">{html.escape(s)}</a>'
                for s in e["shared"][:6]
            )
            erows += (
                f'<div class="sg-edge-row">'
                f'<a class="gh-badge gh-badge-blue" href="/search?mode=correlate&q={urllib.parse.quote(e["source"])}">{html.escape(e["source"])}</a>'
                f'<span style="color:var(--gh-fg-muted);">&harr;</span>'
                f'<a class="gh-badge gh-badge-blue" href="/search?mode=correlate&q={urllib.parse.quote(e["target"])}">{html.escape(e["target"])}</a>'
                f'<span class="sg-weight">{e["weight"]}</span>'
                f'<div class="sg-entity-pills">{pills}</div>'
                f'</div>'
            )
        content_html = f"""
        <div class="gh-box">
          <div class="gh-box-header">
            <strong>Cross-Repo Dependency &amp; Coupling Graph</strong>
            <span class="gh-badge">{g["total_nodes"]} repos &middot; {g["total_edges"]} edges &middot; {g["took_ms"]} ms</span>
          </div>
          {erows or '<div class="sg-empty">Index building… refresh in a few seconds.</div>'}
        </div>"""

    elif mode == "correlate" and q_clean:
        c = ENGINE.correlate(q_clean)
        def_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<span class="sg-sym-badge {html.escape(s["kind"])}">{html.escape(s["kind"])}</span>'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(s["repo_id"])}">{html.escape(s["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(s["repo_id"])}/blob/HEAD/{urllib.parse.quote(s["path"])}#L{s["line"]}">{html.escape(s["path"])}:{s["line"]}</a>'
            f'</div><pre class="sg-hit-code">{html.escape(s["signature"] or s["name"])}</pre></div>'
            for s in c.get("definitions", [])[:15]
        )
        ref_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(r["repo_id"])}">{html.escape(r["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(r["repo_id"])}/blob/HEAD/{urllib.parse.quote(r["path"])}#L{r["line"]}">{html.escape(r["path"])}:{r["line"]}</a>'
            + ('<span class="sg-sym-badge">DEF</span>' if r.get("is_def") else '')
            + f'</div><pre class="sg-hit-code">{_sg_highlight(r["text"], [q_clean])}</pre></div>'
            for r in c.get("references", [])[:25]
        )
        coupled_html = "".join(
            f'<div class="sg-edge-row">'
            f'<a class="gh-badge gh-badge-blue" href="/search?mode=correlate&q={urllib.parse.quote(rid)}">{html.escape(rid)}</a>'
            f'<div class="sg-entity-pills">' + "".join(f'<a class="sg-chip" href="/search?mode=correlate&q={urllib.parse.quote(v.split(":",1)[1])}">{html.escape(v)}</a>' for v in vals[:5]) + '</div></div>'
            for rid, vals in list(c.get("coupled_repos", {}).items())[:16]
        )
        ent_groups = ""
        for ek, items in c.get("linked_entities", {}).items():
            pills = "".join(
                f'<a class="sg-chip" href="/search?mode=correlate&q={urllib.parse.quote(it["value"])}">{html.escape(it["value"])}'
                + (f' ({len(it.get("also_in", []))})' if it.get("also_in") else '')
                + '</a>'
                for it in items[:14]
            )
            ent_groups += f'<div class="sg-entity-group"><div class="sg-entity-title">{html.escape(ek)}</div><div class="sg-entity-pills">{pills}</div></div>'
        doc_rows = "".join(
            f'<div class="sg-hit"><a class="mono" href="/repo/a1-brain/blob/HEAD/{urllib.parse.quote(d["path"])}">a1-brain/{html.escape(d["path"])}</a> <span style="color:var(--gh-fg-muted);font-size:11.5px;">{d["lines"]} lines</span></div>'
            for d in c.get("related_docs", [])
        )
        commit_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(cm["repo_id"])}">{html.escape(cm["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(cm["repo_id"])}/commit/{html.escape(cm["sha"])}">{html.escape(cm["short"])}</a>'
            f'<span style="color:var(--gh-fg-muted);">{html.escape(cm["date"])}</span>'
            f'<span>{html.escape(cm["subject"])}</span></div></div>'
            for cm in c.get("recent_commits", [])[:12]
        )
        by_repo_pills = " ".join(
            f'<span class="gh-badge">{html.escape(k)}: {v}</span>'
            for k, v in c.get("references_by_repo", {}).items()
        )
        content_html = f"""
        <div class="sg-grid">
          <div class="gh-box">
            <div class="gh-box-header"><strong>Coupled Repositories</strong><span class="gh-badge">{len(c.get("coupled_repos", {}))} repos &middot; {c.get("took_ms", 0)} ms</span></div>
            {coupled_html or '<div class="sg-empty">No cross-repo coupling edges found.</div>'}
          </div>
          <div class="gh-box">
            <div class="gh-box-header"><strong>Linked Endpoints, Ports, Services &amp; Env</strong></div>
            {ent_groups or '<div class="sg-empty">No linked entities extracted.</div>'}
          </div>
        </div>
        {f'<div class="gh-box" style="margin-bottom:14px;"><div class="gh-box-header"><strong>Definitions</strong><span class="gh-badge">{len(c.get("definitions", []))}</span></div>{def_rows}</div>' if def_rows else ''}
        <div class="gh-box" style="margin-bottom:14px;">
          <div class="gh-box-header"><strong>Cross-Repo References</strong><span>{by_repo_pills or '<span class="gh-badge">0</span>'}</span></div>
          {ref_rows or '<div class="sg-empty">No references found across indexed repositories.</div>'}
        </div>
        <div class="sg-grid">
          <div class="gh-box">
            <div class="gh-box-header"><strong>Related Docs (a1-brain)</strong><span class="gh-badge">{len(c.get("related_docs", []))}</span></div>
            {doc_rows or '<div class="sg-empty">No matching docs in a1-brain.</div>'}
          </div>
          <div class="gh-box">
            <div class="gh-box-header"><strong>Recent Commits</strong><span class="gh-badge">{len(c.get("recent_commits", []))}</span></div>
            {commit_rows or '<div class="sg-empty">No matching recent commits.</div>'}
          </div>
        </div>"""

    elif mode == "refs" and q_clean:
        rr = ENGINE.find_references(q_clean, limit=100)
        by_repo_pills = " ".join(f'<span class="gh-badge">{html.escape(k)}: {v}</span>' for k, v in rr["by_repo"].items())
        rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(r["repo_id"])}">{html.escape(r["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(r["repo_id"])}/blob/HEAD/{urllib.parse.quote(r["path"])}#L{r["line"]}">{html.escape(r["path"])}:{r["line"]}</a>'
            + ('<span class="sg-sym-badge">DEF</span>' if r.get("is_def") else '')
            + f'<a class="sg-pivot-link" href="/search?mode=correlate&q={urllib.parse.quote(q_clean)}">Correlate &rarr;</a>'
            f'</div><pre class="sg-hit-code">{_sg_highlight(r["text"], [q_clean])}</pre></div>'
            for r in rr["references"]
        )
        content_html = f"""
        <div class="gh-box">
          <div class="gh-box-header"><strong>References for &ldquo;{html.escape(q_clean)}&rdquo;</strong><span>{by_repo_pills} <span class="gh-badge">{rr["total_refs"]} hits &middot; {rr["took_ms"]} ms</span></span></div>
          {rows or '<div class="sg-empty">No references found.</div>'}
        </div>"""

    elif mode == "symbols":
        sr = ENGINE.find_symbols(q=q_clean, limit=80)
        rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<span class="sg-sym-badge {html.escape(s["kind"])}">{html.escape(s["kind"])}</span>'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(s["repo_id"])}">{html.escape(s["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(s["repo_id"])}/blob/HEAD/{urllib.parse.quote(s["path"])}#L{s["line"]}">{html.escape(s["path"])}:{s["line"]}</a>'
            f'<a class="sg-pivot-link" href="/search?mode=refs&q={urllib.parse.quote(s["name"])}">Find refs &rarr;</a>'
            f'</div><pre class="sg-hit-code">{_sg_highlight(s["signature"] or s["name"], [q_clean])}</pre>'
            + (f'<div style="font-size:11.5px;color:var(--gh-fg-muted);">{html.escape(s["doc"])}</div>' if s.get("doc") else '')
            + '</div>'
            for s in sr["symbols"]
        )
        content_html = f"""
        <div class="gh-box">
          <div class="gh-box-header"><strong>Symbols {f"matching &ldquo;{html.escape(q_clean)}&rdquo;" if q_clean else "(Sample)"}</strong><span class="gh-badge">{sr["count"]} symbols &middot; {sr["took_ms"]} ms</span></div>
          {rows or '<div class="sg-empty">No matching symbols found.</div>'}
        </div>"""

    else:
        res = ENGINE.search(q_clean, limit=80) if q_clean else {"matches": [], "symbols": [], "files": [], "commits": [], "total": 0, "took_ms": 0.0, "parsed": {"terms": []}}
        terms = (res.get("parsed") or {}).get("terms") or []
        sym_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<span class="sg-sym-badge {html.escape(s["kind"])}">{html.escape(s["kind"])}</span>'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(s["repo_id"])}">{html.escape(s["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(s["repo_id"])}/blob/HEAD/{urllib.parse.quote(s["path"])}#L{s["line"]}">{html.escape(s["path"])}:{s["line"]}</a>'
            f'<a class="sg-pivot-link" href="/search?mode=correlate&q={urllib.parse.quote(s["name"])}">Correlate &rarr;</a>'
            f'</div><pre class="sg-hit-code">{_sg_highlight(s["signature"] or s["name"], terms)}</pre></div>'
            for s in res["symbols"][:15]
        )
        file_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(f["repo_id"])}">{html.escape(f["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(f["repo_id"])}/blob/HEAD/{urllib.parse.quote(f["path"])}">{html.escape(f["path"])}</a>'
            f'<span class="gh-badge">{html.escape(f["lang"])}</span>'
            f'<span style="color:var(--gh-fg-muted);">{f["lines"]} lines</span></div></div>'
            for f in res["files"][:40]
        )
        commit_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(cm["repo_id"])}">{html.escape(cm["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(cm["repo_id"])}/commit/{html.escape(cm["sha"])}">{html.escape(cm["short"])}</a>'
            f'<span style="color:var(--gh-fg-muted);">{html.escape(cm["date"])}</span>'
            f'<span>{html.escape(cm["subject"])}</span></div></div>'
            for cm in res["commits"][:25]
        )
        code_rows = "".join(
            f'<div class="sg-hit"><div class="sg-hit-meta">'
            f'<a class="gh-badge gh-badge-blue" href="/repo/{html.escape(m["repo_id"])}">{html.escape(m["repo_id"])}</a>'
            f'<a class="mono" href="/repo/{html.escape(m["repo_id"])}/blob/HEAD/{urllib.parse.quote(m["path"])}#L{m["line"]}">{html.escape(m["path"])}:{m["line"]}</a>'
            f'<span class="gh-badge">{html.escape(m["lang"])}</span>'
            f'<a class="sg-pivot-link" href="/search?mode=correlate&q={urllib.parse.quote(m["repo_id"])}">Correlate repo &rarr;</a>'
            f'</div><pre class="sg-hit-code">{_sg_highlight(m["text"], terms)}</pre></div>'
            for m in res["matches"][:80]
        )
        sections = []
        if sym_rows:
            sections.append(f'<div class="gh-box" style="margin-bottom:14px;"><div class="gh-box-header"><strong>Symbol Definitions</strong><span class="gh-badge">{len(res["symbols"])}</span></div>{sym_rows}</div>')
        if file_rows:
            sections.append(f'<div class="gh-box" style="margin-bottom:14px;"><div class="gh-box-header"><strong>Matching Files</strong><span class="gh-badge">{len(res["files"])}</span></div>{file_rows}</div>')
        if commit_rows:
            sections.append(f'<div class="gh-box" style="margin-bottom:14px;"><div class="gh-box-header"><strong>Matching Commits</strong><span class="gh-badge">{len(res["commits"])}</span></div>{commit_rows}</div>')
        empty_code = (
            '<div class="sg-empty">No code matches found. Try fewer filters or switch to Correlate mode.</div>'
            if q_clean
            else '<div class="sg-empty">Enter a query above — try <code>repo:ai-gateway /api/avatar</code>, <code>lang:python def </code>, or switch to <strong>Correlate</strong> / <strong>Dependency Graph</strong> to trace how all 15 firm codebases connect.</div>'
        )
        sections.append(
            f'<div class="gh-box">'
            f'<div class="gh-box-header"><strong>Code Results {f"for &ldquo;{html.escape(q_clean)}&rdquo;" if q_clean else ""}</strong><span class="gh-badge">{res["total"]} total &middot; {res["took_ms"]} ms</span></div>'
            f'{code_rows or empty_code}'
            f'</div>'
        )
        content_html = "".join(sections)

    body = f"""
    <main class="gh-container">
      <section class="sg-hero">
        <div class="sg-modes">
          {_mode_link("search", "Search")}
          {_mode_link("symbols", "Symbols")}
          {_mode_link("refs", "References")}
          {_mode_link("correlate", "Correlate")}
          {_mode_link("graph", "Coupling Matrix")}
          {_mode_link("graphify", "Graphify Core")}
          {_mode_link("chat", "&#10024; Deep Search")}
          {stat_html}
        </div>
        <form action="/search" method="get" class="sg-search-row">
          <input type="hidden" name="mode" value="{html.escape(mode)}">
          <input class="sg-search-input" type="search" name="q" value="{html.escape(q_clean)}" placeholder="{html.escape(placeholders.get(mode, ''))}">
          <button class="gh-btn gh-btn-primary" type="submit">Run</button>
        </form>
        <div class="sg-chips">
          <span style="color:var(--gh-fg-muted);">Try:</span>
          {chips_html}
        </div>
        <div class="sg-api-note">
          Agent API &amp; MCP: <code>/api/intel/search</code> <code>/api/intel/symbols</code> <code>/api/intel/refs</code> <code>/api/intel/correlate</code> <code>/api/intel/graph</code> &middot; MCP: <code>firm-code-intel-mcp</code>
        </div>
      </section>
      {content_html}
    </main>"""
    return page_shell("Code Search & Intel", "search", user, body, len(REPOS_REGISTRY))
