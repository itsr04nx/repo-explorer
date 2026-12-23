"""Portal-wide views: live services matrix, GitHub uplink, activity feed, code search."""
from __future__ import annotations

import base64
import html
import os
import urllib.parse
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


def render_search(q: str, user: Dict[str, str]) -> bytes:
    q_clean = q.strip()
    matches: List[Dict[str, str]] = []
    if len(q_clean) >= 2:
        for r in REPOS_REGISTRY:
            if not os.path.isdir(os.path.join(r["path"], ".git")):
                continue
            res = git(r["path"], "grep", "-n", "-I", "-F", "--max-count=8", q_clean)
            if res.returncode == 0:
                for ln in res.stdout.splitlines()[:20]:
                    parts = ln.split(":", 2)
                    if len(parts) == 3:
                        matches.append({"repo_id": r["id"], "icon": r["icon"], "file": parts[0], "line": parts[1], "text": parts[2][:220]})
    rows = "".join(
        f'<div class="commit-row"><div style="min-width:0;flex:1;"><div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;"><img src="{html.escape(m["icon"] if str(m["icon"]).startswith(("http://", "https://", "/")) else "/icons/" + str(m["icon"]))}" style="width:18px;height:18px;"><a class="gh-badge gh-badge-blue" href="/repo/{html.escape(m["repo_id"])}">{html.escape(m["repo_id"])}</a><a class="mono" href="/repo/{html.escape(m["repo_id"])}/blob/HEAD/{urllib.parse.quote(m["file"])}#L{m["line"]}">{html.escape(m["file"])}:{m["line"]}</a></div><pre class="mono" style="margin:0;font-size:12px;color:var(--gh-fg-muted);overflow-x:auto;">{html.escape(m["text"])}</pre></div></div>'
        for m in matches[:100]
    )
    body = f"""
    <main class="gh-container">
      <form action="/search" method="get" style="display:flex;gap:8px;margin-bottom:16px;">
        <input class="gh-search-input" style="padding-left:12px;max-width:520px;" type="search" name="q" value="{html.escape(q_clean)}" placeholder="Search exact string across all core repositories...">
        <button class="gh-btn gh-btn-primary" type="submit">Search Code</button>
      </form>
      <div class="gh-box">
        <div class="gh-box-header"><strong>Search Results {f'for &ldquo;{html.escape(q_clean)}&rdquo;' if q_clean else ''}</strong><span class="gh-badge">{len(matches)} matches</span></div>
        {rows if rows else '<div style="padding:20px;color:var(--gh-fg-muted);">Enter at least 2 characters to search code across all core homelab repositories.</div>'}
      </div>
    </main>"""
    return page_shell("Code Search", "search", user, body, len(REPOS_REGISTRY))


