"""Repository view renderers: home, tree, blob, commits, commit diff, contributors, live."""
from __future__ import annotations

import base64
import datetime
import html
import mimetypes
import os
import re
import urllib.parse
from typing import Any, Dict, List, Tuple

from .views_editor import is_editable_repo
from .config import REPOS_REGISTRY, REPO_MAP
from .git_ops import (
    format_size,
    get_refs,
    get_repo_summary,
    get_tree_entries,
    git,
    parse_iso_rel,
    read_blob,
    rel_time,
)
from .render import (
    highlight_lines,
    icon_dir_svg,
    icon_file_svg,
    linkify_paperclip_ids,
    page_shell,
    render_commit_link,
    render_markdown,
    render_repo_hero,
)
from .services import gh_api_cached, probe_service_health, render_avatar

def render_home(user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    summaries = [get_repo_summary(r) for r in REPOS_REGISTRY]
    total_commits = sum(s["commit_count"] for s in summaries)
    total_files = sum(s["file_count"] for s in summaries)
    online_urls = {s["live_url"] for s in summaries if s.get("live_url") and health.get(s["id"], {}).get("ok")}
    all_urls = {s["live_url"] for s in summaries if s.get("live_url")}
    gh_its = gh_api_cached("users/itsr04nx/repos?per_page=100", ttl=600) or []
    gh_rohan = gh_api_cached("users/r04nx/repos?per_page=100", ttl=600) or []
    gh_total = (len(gh_its) if isinstance(gh_its, list) else 0) + (len(gh_rohan) if isinstance(gh_rohan, list) else 0)

    categories = ["Core Webapps", "Dynamic Pages & UI", "AI & Agents", "Infra & Automation", "Docs & Memory"]
    kind_by_category = {
        "Core Webapps": "Custom web app",
        "Dynamic Pages & UI": "Custom UI",
        "AI & Agents": "AI agent tool",
        "Infra & Automation": "Internal automation",
        "Docs & Memory": "Docs repo",
    }

    cards_html = []
    for s in summaries:
        h = health.get(s["id"], {})
        is_up = bool(h.get("ok"))
        dot_cls = "live-dot" if is_up else "live-dot down"
        status_txt = f"{h.get('code', 0)} · {h.get('ms', 0)}ms" if is_up else "Check"
        top_lang = s["languages"][0] if s["languages"] else {"name": "Other", "color": "#8b949e"}

        lang_bar_segs = "".join(
            f'<span title="{html.escape(l["name"])} {l["pct"]}%" style="width:{l["pct"]}%;background:{l["color"]}"></span>'
            for l in s["languages"][:5]
        )
        uplink_badge = ""
        if s.get("github_uplink"):
            ab = s.get("ahead_behind")
            ab_txt = f" ({ab[0]}↑ {ab[1]}↓)" if ab else ""
            uplink_badge = f'<a class="gh-badge gh-badge-blue" href="/uplink/{html.escape(s["github_uplink"])}" title="Browse GitHub uplink source of truth">GitHub: {html.escape(s["github_uplink"])}{ab_txt}</a>'

        kind = s.get("kind") or kind_by_category.get(s["category"], "Private repo")
        kind_badge = f'<span class="gh-badge gh-badge-blue" title="App class and code source">{html.escape(kind)} · private repo</span>'
        dirty_badge = f'<span class="gh-badge gh-badge-warn">{s["dirty_count"]} uncommitted</span>' if s["dirty_count"] else ""
        extra_links = "".join(
            f'<a class="gh-badge" href="{html.escape(u)}" target="_blank" rel="noopener">{html.escape(lbl)} ↗</a> '
            for lbl, u in s.get("extra_urls", [])
        )

        cards_html.append(f"""
        <div class="repo-card" data-repo-card data-category="{html.escape(s['category'])}" data-search="{html.escape(s['id'] + ' ' + s['name'] + ' ' + s['description'] + ' ' + s['category'] + ' ' + s['live_url'])}">
          <div class="repo-card-top">
            <a href="{html.escape(s['live_url'])}" target="_blank" rel="noopener" title="Open {html.escape(s['live_label'])}">
              <img class="repo-icon-img" src="{html.escape(s['icon'] if str(s['icon']).startswith(('http://', 'https://', '/')) else '/icons/' + str(s['icon']))}" alt="">
            </a>
            <div style="min-width:0;flex:1;">
              <div class="repo-card-title-row">
                <a class="repo-card-name" href="/repo/{html.escape(s['id'])}">{html.escape(s['name'])}</a>
                <span class="gh-badge">{html.escape(s['node'])}</span>
                {kind_badge}
                {dirty_badge}
              </div>
              <div class="repo-card-desc" style="margin-top:4px;">{html.escape(s['description'])}</div>
            </div>
          </div>

          <div class="repo-live-bar">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="gh-badge {'gh-badge-green' if is_up else 'gh-badge-red'}"><span class="{dot_cls}"></span> {html.escape(s['version_str'])} ({status_txt})</span>
              {uplink_badge}
            </div>
            <a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">Open Live ↗</a>
          </div>

          {f'<div style="display:flex;gap:6px;flex-wrap:wrap;">{extra_links}</div>' if extra_links else ''}

          <div class="lang-bar">{lang_bar_segs}</div>
          <div class="repo-card-meta">
            <span><span class="lang-dot" style="background:{top_lang['color']}"></span>{html.escape(top_lang['name'])}</span>
            <span>{s['file_count']} files</span>
            <a href="/repo/{html.escape(s['id'])}/commits">{s['commit_count']} commits</a>
            <span style="margin-left:auto;" title="{html.escape(s['last_msg'])}">Updated {rel_time(s['last_ts'])} by <strong>{html.escape(s['last_author'])}</strong></span>
          </div>
        </div>""")

    pills = f'<button class="gh-pill active" data-cat-pill="all">All ({len(summaries)})</button>'
    for c in categories:
        cnt = sum(1 for s in summaries if s["category"] == c)
        pills += f'<button class="gh-pill" data-cat-pill="{html.escape(c)}">{html.escape(c)} ({cnt})</button>'

    body = f"""
    <main class="gh-container">
      <div class="gh-kpi-grid">
        <div class="gh-kpi">
          <div class="gh-kpi-label">Core Homelab Repos</div>
          <div class="gh-kpi-value">{len(summaries)}</div>
          <div class="gh-kpi-sub">{total_files:,} tracked code &amp; doc files</div>
        </div>
        <div class="gh-kpi">
          <div class="gh-kpi-label">Live Production Endpoints</div>
          <div class="gh-kpi-value" style="color:var(--gh-success);">{len(online_urls)} / {len(all_urls)}</div>
          <div class="gh-kpi-sub">Active across a1 &amp; micro-1</div>
        </div>
        <div class="gh-kpi">
          <div class="gh-kpi-label">Tracked Git Commits</div>
          <div class="gh-kpi-value">{total_commits:,}</div>
          <div class="gh-kpi-sub">Full history, blame &amp; diff audit</div>
        </div>
        <div class="gh-kpi">
          <div class="gh-kpi-label">GitHub Uplink Repositories</div>
          <div class="gh-kpi-value">{gh_total}</div>
          <div class="gh-kpi-sub">itsr04nx/a1-brain &amp; r04nx portfolio</div>
        </div>
      </div>

      <div class="gh-toolbar">
        <div class="gh-filter-pills">{pills}</div>
        <input id="repo-filter-input" class="gh-search-input" style="max-width:300px;padding-left:12px;" type="search" placeholder="Find a repository...">
      </div>

      <div class="repo-grid">{''.join(cards_html)}</div>
    </main>"""
    return page_shell("Repositories", "repos", user, body, len(summaries), gh_total)



def render_repo_tree(repo_cfg: Dict[str, Any], ref: str, rel_path: str, user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    s = get_repo_summary(repo_cfg)
    if not s["exists"]:
        return page_shell(s["id"], "repos", user, f"{render_repo_hero(s, 'code', health)}<div class='gh-container'><div class='gh-box' style='padding:20px;'>Git repository not initialized at {html.escape(s['path'])}</div></div>")

    refs = get_refs(s["path"])
    if not ref:
        ref = s["branch"]
    entries = get_tree_entries(s["path"], ref, rel_path)
    rid = html.escape(s["id"])
    ref_q = urllib.parse.quote(ref, safe="")

    crumbs = [f'<a href="/repo/{rid}/tree/{ref_q}">{rid}</a>']
    if rel_path.strip("/"):
        acc = []
        parts = rel_path.strip("/").split("/")
        for idx, part in enumerate(parts):
            acc.append(part)
            joined = "/".join(acc)
            if idx == len(parts) - 1:
                crumbs.append(f"<strong>{html.escape(part)}</strong>")
            else:
                crumbs.append(f'<a href="/repo/{rid}/tree/{ref_q}/{urllib.parse.quote(joined)}">{html.escape(part)}</a>')

    ref_options = "".join(
        f'<option value="{html.escape(r)}" {"selected" if r==ref else ""}>{html.escape(r + (" (Live Uncommitted)" if r=="WORKING" else ""))}</option>'
        for r in refs
    )

    rows = []
    if rel_path.strip("/"):
        parent = "/".join(rel_path.strip("/").split("/")[:-1])
        parent_href = f"/repo/{rid}/tree/{ref_q}/{urllib.parse.quote(parent)}" if parent else f"/repo/{rid}/tree/{ref_q}"
        rows.append(f'<div class="file-row"><div class="file-name">{icon_dir_svg()} <a href="{parent_href}">..</a></div><div></div><div></div><div></div></div>')

    readme_candidate = None
    for e in entries:
        is_dir = e["type"] == "tree"
        if not is_dir and e["name"].lower() == "readme.md":
            readme_candidate = e["path"]
        href = f"/repo/{rid}/{'tree' if is_dir else 'blob'}/{ref_q}/{urllib.parse.quote(e['path'])}"
        cmt = e.get("commit")
        cmt_cell = render_commit_link(cmt["msg"], f"/repo/{rid}/commit/{cmt['sha']}", cls="file-msg", style="color:var(--gh-fg-muted);") if cmt else '<span class="file-msg">—</span>'
        auth_cell = f'<span class="file-author">{html.escape(cmt["author"])}</span>' if cmt else '<span class="file-author">—</span>'
        time_cell = f'<span class="file-time">{rel_time(cmt["ts"])}</span>' if cmt else '<span class="file-time">—</span>'
        rows.append(
            f'<div class="file-row" data-file-row data-filename="{html.escape(e["name"])}">'
            f'<div class="file-name">{icon_dir_svg() if is_dir else icon_file_svg()}<a href="{href}">{html.escape(e["name"])}</a></div>'
            f'{cmt_cell}{auth_cell}{time_cell}</div>'
        )

    readme_html = ""
    if readme_candidate:
        raw_b = read_blob(s["path"], ref, readme_candidate)
        if raw_b is not None:
            rendered = render_markdown(raw_b.decode("utf-8", errors="replace"), repo_id=s["id"], ref=ref, base_dir=rel_path.strip("/"))
            readme_html = f'<div class="gh-box"><div class="gh-box-header"><strong>README.md</strong><span class="gh-badge">Rendered Markdown</span></div><div class="markdown-body">{rendered}</div></div>'

    lang_list = "".join(
        f'<div class="sidebar-kv"><span><span class="lang-dot" style="background:{l["color"]}"></span>{html.escape(l["name"])}</span><span class="mono">{l["pct"]}%</span></div>'
        for l in s["languages"][:8]
    )
    lang_bar = "".join(f'<span style="width:{l["pct"]}%;background:{l["color"]}"></span>' for l in s["languages"][:6])
    extra_live = "".join(
        f'<div class="sidebar-kv"><span>{html.escape(lbl)}</span><a href="{html.escape(u)}" target="_blank" rel="noopener">{html.escape(u.replace("https://", ""))} ↗</a></div>'
        for lbl, u in s.get("extra_urls", [])
    )

    uplink_side = ""
    if s.get("uplink_meta"):
        um = s["uplink_meta"]
        ab = s.get("ahead_behind")
        sync_txt = f"{ab[0]} ahead, {ab[1]} behind" if ab else "Linked"
        uplink_side = f"""
        <div class="sidebar-section">
          <div class="sidebar-title">GitHub Uplink (Source of Truth)</div>
          <div class="sidebar-kv"><span>Repository</span><a href="{html.escape(um.get('html_url', ''))}" target="_blank" rel="noopener">{html.escape(s['github_uplink'])} ↗</a></div>
          <div class="sidebar-kv"><span>Sync State</span><span class="gh-badge gh-badge-blue">{sync_txt}</span></div>
          <div class="sidebar-kv"><span>Last Pushed</span><span>{parse_iso_rel(um.get('pushed_at', ''))}</span></div>
        </div>"""

    head_avatar = render_avatar(s["last_author"], s["last_email"], size=20)
    working_banner = ""
    if ref != "WORKING" and s["dirty_count"]:
        working_banner = f'<a class="gh-badge gh-badge-warn" href="/repo/{rid}/tree/WORKING">{s["dirty_count"]} live uncommitted changes (view WORKING)</a>'

    body = f"""
    {render_repo_hero(s, 'code', health)}
    <main class="gh-container">
      <div class="repo-layout">
        <div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <select class="gh-btn gh-btn-sm" onchange="location.href='/repo/{rid}/tree/' + encodeURIComponent(this.value) + '/{urllib.parse.quote(rel_path.strip('/'))}'">{ref_options}</select>
              <div style="font-size:13px;font-family:var(--gh-mono);">{' / '.join(crumbs)}</div>
              {working_banner}
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:nowrap;flex-shrink:0;">
              <input id="file-filter-input" class="gh-search-input" style="width:200px;min-width:130px;padding:5px 10px;flex:0 1 200px;" type="search" placeholder="Go to file...">
              {f'<a class="gh-btn gh-btn-sm" style="white-space:nowrap;flex-shrink:0;" href="/repo/{rid}/new/{urllib.parse.quote(s["branch"] or "main", safe="")}/{urllib.parse.quote(rel_path.strip("/"))}" title="Create a new file">+ New file</a>' if is_editable_repo(repo_cfg) else ''}
            </div>
          </div>

          <div class="gh-box">
            <div class="gh-box-header">
              <div style="display:flex;align-items:center;gap:8px;min-width:0;flex:1;">
                {head_avatar}
                <strong>{html.escape(s['last_author'])}</strong>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;">{render_commit_link(s['last_msg'], f"/repo/{rid}/commit/{s['head_sha']}", style="color:var(--gh-fg-muted);")}</span>
              </div>
              <div style="display:flex;align-items:center;gap:10px;font-size:12px;color:var(--gh-fg-muted);">
                <a class="mono" href="/repo/{rid}/commit/{s['head_sha']}">{html.escape(s['short_sha'])}</a>
                <span>{rel_time(s['last_ts'])}</span>
                <a href="/repo/{rid}/commits"><strong>{s['commit_count']}</strong> commits</a>
              </div>
            </div>
            <div>{''.join(rows) if rows else '<div style="padding:18px;color:var(--gh-fg-muted);">Empty directory</div>'}</div>
          </div>
          {readme_html}
        </div>

        <aside class="gh-box" style="padding:16px;">
          <div class="sidebar-section">
            <div class="sidebar-title">About</div>
            <p style="margin:0 0 10px;font-size:13px;color:var(--gh-fg-muted);">{html.escape(s['description'])}</p>
            <div class="sidebar-kv"><span>Live URL</span><a href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">{html.escape(s['live_url'].replace('https://', ''))} ↗</a></div>
            {extra_live}
            <div class="sidebar-kv"><span>Runtime</span><span>{html.escape(s['runtime'])}</span></div>
            <div class="sidebar-kv"><span>Path</span><span class="mono" style="font-size:11.5px;">{html.escape(s['path'])}</span></div>
          </div>
          {uplink_side}
          <div class="sidebar-section">
            <div class="sidebar-title">Languages</div>
            <div class="lang-bar" style="margin-bottom:10px;">{lang_bar}</div>
            {lang_list}
          </div>
        </aside>
      </div>
    </main>"""
    return page_shell(s["id"], "repos", user, body, len(REPOS_REGISTRY))


def render_repo_blob(repo_cfg: Dict[str, Any], ref: str, rel_path: str, mode: str, user: Dict[str, str], query_params: Dict[str, List[str]]) -> bytes:
    health = probe_service_health()
    s = get_repo_summary(repo_cfg)
    raw_b = read_blob(s["path"], ref, rel_path)
    if raw_b is None:
        return page_shell("Not Found", "repos", user, f"{render_repo_hero(s, 'code', health)}<div class='gh-container'><div class='gh-box' style='padding:20px;'>File not found: {html.escape(rel_path)}</div></div>")

    rid = html.escape(s["id"])
    ref_q = urllib.parse.quote(ref, safe="")
    path_q = urllib.parse.quote(rel_path.strip("/"))
    filename = os.path.basename(rel_path)
    ext = os.path.splitext(filename)[1].lower()

    parts = rel_path.strip("/").split("/")
    crumbs = [f'<a href="/repo/{rid}/tree/{ref_q}">{rid}</a>']
    acc = []
    for idx, p in enumerate(parts):
        acc.append(p)
        j = "/".join(acc)
        if idx == len(parts) - 1:
            crumbs.append(f"<strong>{html.escape(p)}</strong>")
        else:
            crumbs.append(f'<a href="/repo/{rid}/tree/{ref_q}/{urllib.parse.quote(j)}">{html.escape(p)}</a>')

    hist_ref = "HEAD" if ref == "WORKING" else ref
    last_lg = git(s["path"], "log", "-n", "1", "--format=%H%x1f%h%x1f%an%x1f%ae%x1f%at%x1f%s", hist_ref, "--", rel_path.strip("/"))
    last_banner = ""
    if last_lg.returncode == 0 and last_lg.stdout.strip():
        p = last_lg.stdout.strip().split("\x1f")
        if len(p) >= 6:
            av = render_avatar(p[2], p[3], size=20)
            last_banner = f'<div class="gh-box-header" style="border-bottom:1px solid var(--gh-border-muted);background:var(--gh-bg);"><div style="display:flex;align-items:center;gap:8px;">{av}<strong>{html.escape(p[2])}</strong><a href="/repo/{rid}/commit/{p[0]}" style="color:var(--gh-fg-muted);">{html.escape(p[5])}</a></div><div class="mono" style="font-size:12px;color:var(--gh-fg-muted);"><a href="/repo/{rid}/commit/{p[0]}">{p[1]}</a> · {rel_time(int(p[4] or 0))}</div></div>'

    is_image = ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp")
    view_param = (query_params.get("view") or [""])[0]
    content_html = ""
    line_count = 0
    text_str = ""
    if is_image and mode != "blame":
        bg = "background:repeating-conic-gradient(var(--gh-bg-subtle) 0% 25%, transparent 0% 50%) 50%/16px 16px;padding:16px;border-radius:8px;border:1px solid var(--gh-border);" if ext == ".svg" else ""
        content_html = f'<div style="padding:32px;text-align:center;"><img src="/repo/{rid}/raw/{ref_q}/{path_q}" style="max-width:280px;max-height:280px;{bg}"></div>'
        if ext == ".svg":
            text_str = raw_b.decode("utf-8", errors="replace")
    else:
        text_str = raw_b.decode("utf-8", errors="replace")
        line_count = len(text_str.splitlines())
        if ext == ".md" and mode == "blob" and view_param != "code":
            rendered = render_markdown(text_str, repo_id=s["id"], ref=ref, base_dir=os.path.dirname(rel_path.strip("/")))
            content_html = f'<div class="markdown-body">{rendered}</div>'
        elif mode == "blame":
            hi_lines = highlight_lines(text_str, filename)
            bl = git(s["path"], "blame", "--line-porcelain", hist_ref, "--", rel_path.strip("/"))
            blame_rows: List[Tuple[str, str, str, int]] = []
            if bl.returncode == 0:
                meta_map: Dict[str, Dict[str, Any]] = {}
                cur_sha = ""
                for ln in bl.stdout.splitlines():
                    if re.match(r"^[0-9a-f]{40}\s+\d+\s+\d+", ln):
                        cur_sha = ln.split()[0]
                        meta_map.setdefault(cur_sha, {"author": "", "ts": 0, "summary": ""})
                    elif ln.startswith("author "):
                        meta_map[cur_sha]["author"] = ln[7:]
                    elif ln.startswith("author-time "):
                        meta_map[cur_sha]["ts"] = int(ln[12:] or 0)
                    elif ln.startswith("summary "):
                        meta_map[cur_sha]["summary"] = ln[8:]
                    elif ln.startswith("\t"):
                        m = meta_map.get(cur_sha, {})
                        blame_rows.append((cur_sha, m.get("author", ""), m.get("summary", ""), m.get("ts", 0)))
            trs = []
            prev_sha = None
            for idx, code_h in enumerate(hi_lines, 1):
                b_sha, b_auth, b_sum, b_ts = blame_rows[idx - 1] if idx - 1 < len(blame_rows) else ("", "", "", 0)
                same = b_sha == prev_sha and b_sha != ""
                prev_sha = b_sha
                sep_cls = "" if same or idx == 1 else " blame-group-sep"
                if same:
                    meta_td = '<td class="blame-meta" style="border-left-color:transparent;"></td>'
                else:
                    meta_td = f'<td class="blame-meta"><a href="/repo/{rid}/commit/{b_sha}" title="{html.escape(b_sum)}">{html.escape(b_sum[:26] or b_sha[:7])}</a> · <strong>{html.escape(b_auth[:14])}</strong> · {rel_time(b_ts)}</td>'
                trs.append(f'<tr id="LC{idx}" class="code-line{sep_cls}">{meta_td}<td class="line-num" data-line="{idx}">{idx}</td><td class="line-code"><div class="highlight">{code_h}</div></td></tr>')
            content_html = f'<div class="code-table-wrap"><table class="code-table">{"".join(trs)}</table></div>'
        else:
            hi_lines = highlight_lines(text_str, filename)
            trs = [
                f'<tr id="LC{idx}" class="code-line"><td class="line-num" data-line="{idx}">{idx}</td><td class="line-code"><div class="highlight">{code_h}</div></td></tr>'
                for idx, code_h in enumerate(hi_lines, 1)
            ]
            content_html = f'<div class="code-table-wrap"><table class="code-table">{"".join(trs)}</table></div>'

    md_toggle = ""
    if ext == ".md":
        is_code_v = view_param == "code" and mode == "blob"
        md_toggle = f"""
        <a class="gh-btn gh-btn-sm {'gh-btn-primary' if not is_code_v and mode=='blob' else ''}" href="/repo/{rid}/blob/{ref_q}/{path_q}">Preview</a>
        <a class="gh-btn gh-btn-sm {'gh-btn-primary' if is_code_v else ''}" href="/repo/{rid}/blob/{ref_q}/{path_q}?view=code">Code</a>"""

    raw_textarea = f'<textarea id="raw-code-source" style="display:none">{html.escape(text_str)}</textarea>' if text_str else ""

    body = f"""
    {render_repo_hero(s, 'code', health)}
    <main class="gh-container">
      {f'<div style="padding:9px 13px;margin-bottom:12px;border-radius:8px;background:var(--gh-success-bg);color:var(--gh-success);border:1px solid var(--gh-success-border);font-size:13px;">Committed changes successfully (<span class="mono">{html.escape((query_params.get("committed") or [""])[0])}</span>).</div>' if (query_params.get("committed") or [""])[0] else ''}
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
        <div style="font-size:13px;font-family:var(--gh-mono);">{' / '.join(crumbs)} <span class="gh-badge">{html.escape(ref)}</span></div>
        <a class="gh-btn gh-btn-sm" href="/repo/{rid}/commits/{ref_q}?path={path_q}">File History</a>
      </div>

      <div class="gh-box">
        {last_banner}
        <div class="gh-box-header">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            {md_toggle}
            <span class="mono" style="font-size:12px;color:var(--gh-fg-muted);">{line_count} lines · {format_size(len(raw_b))}</span>
          </div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            {raw_textarea}
            <button id="copy-code-btn" type="button" class="gh-btn gh-btn-sm">Copy</button>
            <a class="gh-btn gh-btn-sm" href="/repo/{rid}/raw/{ref_q}/{path_q}" target="_blank">Raw</a>
            <a class="gh-btn gh-btn-sm {'gh-btn-primary' if mode=='blame' else ''}" href="/repo/{rid}/blame/{ref_q}/{path_q}">Blame</a>
            {f'<a class="gh-btn gh-btn-sm" href="/repo/{rid}/edit/{ref_q}/{path_q}" title="Edit this file">✎ Edit</a>' if (is_editable_repo(repo_cfg) and (not is_image or ext == '.svg')) else ''}
          </div>
        </div>
        {content_html}
      </div>
    </main>"""
    return page_shell(f"{filename} · {s['id']}", "repos", user, body, len(REPOS_REGISTRY))


def render_commits_list(repo_cfg: Dict[str, Any], ref: str, filter_path: str, user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    s = get_repo_summary(repo_cfg)
    hist_ref = "HEAD" if ref == "WORKING" or not ref else ref
    cmd = ["log", "-n", "120", "--format=%H%x1f%h%x1f%an%x1f%ae%x1f%at%x1f%s", hist_ref]
    if filter_path:
        cmd.extend(["--", filter_path])
    lg = git(s["path"], *cmd)

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    if lg.returncode == 0:
        for line in lg.stdout.splitlines():
            p = line.split("\x1f")
            if len(p) >= 6:
                ts = int(p[4] or 0)
                day = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%b %d, %Y")
                grouped.setdefault(day, []).append({
                    "sha": p[0], "short": p[1], "author": p[2], "email": p[3], "ts": ts, "msg": p[5]
                })

    rid = html.escape(s["id"])
    sections = []
    for day, cmts in grouped.items():
        rows = []
        for c in cmts:
            av = render_avatar(c["author"], c["email"], size=22)
            rows.append(f"""
            <div class="commit-row">
              <div style="min-width:0;flex:1;">
                {render_commit_link(c['msg'], f"/repo/{rid}/commit/{c['sha']}", style="font-weight:600;color:var(--gh-fg);")}
                <div style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--gh-fg-muted);margin-top:3px;">
                  {av} <strong>{html.escape(c['author'])}</strong> committed {rel_time(c['ts'])}
                </div>
              </div>
              <div style="display:flex;gap:6px;align-items:center;">
                <a class="gh-btn gh-btn-sm mono" href="/repo/{rid}/commit/{c['sha']}">{c['short']}</a>
                <a class="gh-btn gh-btn-sm" href="/repo/{rid}/tree/{c['sha']}" title="Browse repository at this commit">&lt;&gt;</a>
              </div>
            </div>""")
        sections.append(f'<div style="font-size:13px;font-weight:600;color:var(--gh-fg-muted);margin:14px 0 6px;">Commits on {day}</div><div class="gh-box">{"".join(rows)}</div>')

    filter_note = f'<div class="gh-badge gh-badge-blue" style="margin-bottom:10px;">Filtering path: {html.escape(filter_path)} · <a href="/repo/{rid}/commits">Clear</a></div>' if filter_path else ""
    body = f"""
    {render_repo_hero(s, 'commits', health)}
    <main class="gh-container gh-container-wide">
      {filter_note}
      {''.join(sections) if sections else '<div class="gh-box" style="padding:20px;">No commits found.</div>'}
    </main>"""
    return page_shell(f"Commits · {s['id']}", "repos", user, body, len(REPOS_REGISTRY))



def render_commit_diff(repo_cfg: Dict[str, Any], sha: str, user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    s = get_repo_summary(repo_cfg)
    rid = html.escape(s["id"])
    meta = git(s["path"], "show", "-s", "--format=%H%x1f%h%x1f%P%x1f%an%x1f%ae%x1f%at%x1f%s%x1f%b", sha)
    if meta.returncode != 0 or not meta.stdout.strip():
        return page_shell("Commit Not Found", "repos", user, f"{render_repo_hero(s, 'commits', health)}<div class='gh-container'><div class='gh-box' style='padding:20px;'>Commit not found.</div></div>")
    parts = meta.stdout.split("\x1f")
    full_sha, short_sha, _, author, email, ts_s, subj = parts[:7]
    body_txt = parts[7].strip() if len(parts) > 7 else ""
    av = render_avatar(author, email, size=24)

    patch = git(s["path"], "show", "--format=", "--patch", "--no-color", full_sha).stdout
    files_diff: List[Dict[str, Any]] = []
    cur_file = None
    for ln in patch.splitlines():
        if ln.startswith("diff --git "):
            if cur_file:
                files_diff.append(cur_file)
            m = re.match(r"^diff --git a/(.*) b/(.*)$", ln)
            fname = m.group(2) if m else ln
            cur_file = {"name": fname, "lines": [], "adds": 0, "dels": 0, "status": "M", "binary": False}
        elif cur_file is not None:
            if ln.startswith("new file mode"):
                cur_file["status"] = "A"
                continue
            if ln.startswith("deleted file mode"):
                cur_file["status"] = "D"
                continue
            if ln.startswith("rename from") or ln.startswith("rename to"):
                cur_file["status"] = "R"
                continue
            if ln.startswith("Binary files "):
                cur_file["binary"] = True
                continue
            if ln.startswith(("index ", "--- ", "+++ ", "similarity index ")):
                continue
            if ln.startswith("+"):
                cur_file["adds"] += 1
            elif ln.startswith("-"):
                cur_file["dels"] += 1
            cur_file["lines"].append(ln)
    if cur_file:
        files_diff.append(cur_file)

    status_meta = {
        "A": ("Added", "var(--gh-success)", "var(--gh-success-bg)"),
        "M": ("Modified", "var(--gh-warn)", "var(--gh-warn-bg)"),
        "D": ("Deleted", "var(--gh-danger)", "var(--gh-danger-bg)"),
        "R": ("Renamed", "var(--gh-accent)", "var(--gh-accent-subtle)"),
    }

    diff_boxes = []
    file_list_items = []
    summary_rows = []
    for idx, fd in enumerate(files_diff):
        anchor = f"diff-file-{idx}"
        st_lbl, st_fg, st_bg = status_meta.get(fd["status"], status_meta["M"])
        tot_chg = max(1, fd["adds"] + fd["dels"])
        green_n = min(5, round((fd["adds"] / tot_chg) * 5)) if fd["adds"] else 0
        red_n = min(5 - green_n, round((fd["dels"] / tot_chg) * 5)) if fd["dels"] else 0
        grey_n = max(0, 5 - green_n - red_n)
        stat_blocks = (
            '<span class="cf-stat-blocks" title="' + f'+{fd["adds"]} -{fd["dels"]}' + '">'
            + '<i class="cf-blk add"></i>' * green_n
            + '<i class="cf-blk del"></i>' * red_n
            + '<i class="cf-blk"></i>' * grey_n
            + '</span>'
        )
        file_list_items.append(f"""
          <a class="cf-item" data-fname="{html.escape(fd['name'].lower())}" href="#{anchor}" onclick="return cfJumpTo('{anchor}')">
            <span class="cf-st" style="color:{st_fg};background:{st_bg};border-color:{st_fg};" title="{st_lbl}">{fd['status']}</span>
            <span class="cf-name mono" title="{html.escape(fd['name'])}">{html.escape(fd['name'])}</span>
            <span class="cf-delta mono">{f'<span class="cf-add">+{fd["adds"]}</span>' if fd['adds'] else ''}{f' <span class="cf-del">-{fd["dels"]}</span>' if fd['dels'] else ''}</span>
          </a>""")

        summary_rows.append(f"""
          <tr data-fname="{html.escape(fd['name'].lower())}">
            <td style="width:96px;"><span class="cf-pill" style="color:{st_fg};background:{st_bg};">{st_lbl}</span></td>
            <td><a class="mono cf-row-link" href="#{anchor}" onclick="return cfJumpTo('{anchor}')">{html.escape(fd['name'])}</a></td>
            <td class="mono" style="white-space:nowrap;text-align:right;width:155px;">
              {'<span class="cf-add">+' + str(fd['adds']) + '</span> ' if fd['adds'] else ''}
              {'<span class="cf-del">-' + str(fd['dels']) + '</span> ' if fd['dels'] else ''}
              {stat_blocks}
            </td>
            <td style="white-space:nowrap;text-align:right;width:150px;">
              <button type="button" class="gh-btn gh-btn-sm" onclick="cfJumpTo('{anchor}')">Diff</button>
              {'' if fd['status'] == 'D' else f'<a class="gh-btn gh-btn-sm" href="/repo/{rid}/blob/{full_sha}/{urllib.parse.quote(fd["name"])}">File</a>'}
            </td>
          </tr>""")

        trs = []
        old_n = 0
        new_n = 0
        for ln in fd["lines"]:
            if ln.startswith("@@"):
                m_h = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", ln)
                if m_h:
                    old_n = int(m_h.group(1))
                    new_n = int(m_h.group(2))
                trs.append(f'<tr class="diff-hunk"><td colspan="3" class="mono">{html.escape(ln)}</td></tr>')
            elif ln.startswith("+"):
                trs.append(f'<tr class="diff-add"><td class="diff-num mono"></td><td class="diff-num mono">{new_n}</td><td class="diff-code mono">{html.escape(ln)}</td></tr>')
                new_n += 1
            elif ln.startswith("-"):
                trs.append(f'<tr class="diff-del"><td class="diff-num mono">{old_n}</td><td class="diff-num mono"></td><td class="diff-code mono">{html.escape(ln)}</td></tr>')
                old_n += 1
            else:
                trs.append(f'<tr><td class="diff-num mono">{old_n}</td><td class="diff-num mono">{new_n}</td><td class="diff-code mono">{html.escape(ln)}</td></tr>')
                old_n += 1
                new_n += 1
        diff_inner = (
            '<div style="padding:14px 16px;font-size:12.5px;color:var(--gh-fg-muted);">Binary file changed.</div>'
            if fd["binary"] and not trs
            else f'<div class="code-table-wrap"><table class="diff-table">{"".join(trs)}</table></div>'
        )
        diff_boxes.append(f"""
        <div class="gh-box cf-diff-box" id="{anchor}" data-fname="{html.escape(fd['name'].lower())}">
          <div class="gh-box-header cf-diff-hdr" onclick="cfToggleBox(this)">
            <div style="display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap;">
              <span class="cf-chev" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor"><path d="M12.78 5.22a.749.749 0 0 1 0 1.06l-4.25 4.25a.749.749 0 0 1-1.06 0L3.22 6.28a.749.749 0 1 1 1.06-1.06L8 8.939l3.72-3.719a.749.749 0 0 1 1.06 0Z"/></svg></span>
              <span class="cf-st" style="color:{st_fg};background:{st_bg};border-color:{st_fg};" title="{st_lbl}">{fd['status']}</span>
              <a class="mono cf-hdr-path" onclick="event.stopPropagation()" href="/repo/{rid}/blob/{full_sha}/{urllib.parse.quote(fd['name'])}">{html.escape(fd['name'])}</a>
              <span class="cf-hdr-stat mono">
                {'<span class="cf-add">+' + str(fd['adds']) + '</span>' if fd['adds'] else ''}
                {'<span class="cf-del">-' + str(fd['dels']) + '</span>' if fd['dels'] else ''}
                {stat_blocks}
              </span>
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;" onclick="event.stopPropagation()">
              {'' if fd['status'] == 'D' else f'<a class="gh-btn gh-btn-sm" href="/repo/{rid}/blob/{full_sha}/{urllib.parse.quote(fd["name"])}">View file</a>'}
            </div>
          </div>
          <div class="cf-diff-body">{diff_inner}</div>
        </div>""")

    total_adds = sum(f["adds"] for f in files_diff)
    total_dels = sum(f["dels"] for f in files_diff)
    body = f"""
    {render_repo_hero(s, 'commits', health)}
    <link rel="stylesheet" href="/static/commit_diff.css">
    <main class="gh-container gh-container-wide">
      <div class="gh-box">
        <div class="gh-box-header">
          <div>
            <h2 style="margin:0;font-size:17px;">{linkify_paperclip_ids(subj)}</h2>
            {f'<pre style="margin:8px 0 0;font-size:12.5px;color:var(--gh-fg-muted);white-space:pre-wrap;">{linkify_paperclip_ids(body_txt)}</pre>' if body_txt else ''}
          </div>
          <a class="gh-btn gh-btn-sm" href="/repo/{rid}/tree/{full_sha}">Browse files</a>
        </div>
        <div style="padding:10px 14px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;font-size:12.5px;">
          <div style="display:flex;align-items:center;gap:8px;">{av}<strong>{html.escape(author)}</strong> committed {rel_time(int(ts_s or 0))}</div>
          <div class="mono" style="color:var(--gh-fg-muted);">commit {full_sha}</div>
        </div>
      </div>

      <div class="cf-tabs" role="tablist">
        <button type="button" class="cf-tab active" id="cfTab-diff" onclick="cfSwitchTab('diff')">
          <span>Diff</span><span class="cf-count">{len(files_diff)}</span>
        </button>
        <button type="button" class="cf-tab" id="cfTab-files" onclick="cfSwitchTab('files')">
          <span>Files changed</span><span class="cf-count">{len(files_diff)}</span>
        </button>
        <div class="cf-meta-bar">
          <span><strong class="cf-add">+{total_adds}</strong> additions · <strong class="cf-del">-{total_dels}</strong> deletions</span>
          <button type="button" class="gh-btn gh-btn-sm" onclick="cfToggleAll(true)">Collapse all</button>
          <button type="button" class="gh-btn gh-btn-sm" onclick="cfToggleAll(false)">Expand all</button>
        </div>
      </div>

      <section id="cfPane-diff" class="cf-layout">
        <aside class="cf-sidebar">
          <div class="cf-side-hdr">
            <input type="search" class="cf-filter" id="cfFilterInput" placeholder="Filter changed files…" oninput="cfFilterFiles(this.value)" />
          </div>
          <div id="cfFileList">{''.join(file_list_items) or '<div style="padding:12px;font-size:12px;color:var(--gh-fg-muted);">No file changes.</div>'}</div>
        </aside>
        <div style="min-width:0;">{''.join(diff_boxes)}</div>
      </section>

      <section id="cfPane-files" style="display:none;">
        <div class="gh-box">
          <div class="gh-box-header">
            <strong style="font-size:13px;">{len(files_diff)} file(s) changed in {short_sha}</strong>
            <input type="search" class="cf-filter" style="max-width:240px;" placeholder="Filter files…" oninput="cfFilterFiles(this.value)" />
          </div>
          <div class="code-table-wrap">
            <table class="cf-summary-tbl">
              <thead><tr><th>Status</th><th>File path</th><th style="text-align:right;">Changes</th><th style="text-align:right;">Actions</th></tr></thead>
              <tbody id="cfSummaryBody">{''.join(summary_rows)}</tbody>
            </table>
          </div>
        </div>
      </section>
    </main>
    <script src="/static/commit_diff.js" defer></script>"""
    return page_shell(f"Commit {short_sha} · {s['id']}", "repos", user, body, len(REPOS_REGISTRY))



def render_contributors(repo_cfg: Dict[str, Any], user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    s = get_repo_summary(repo_cfg)
    sl = git(s["path"], "shortlog", "-sne", "HEAD")
    rows = []
    if sl.returncode == 0:
        for line in sl.stdout.splitlines():
            m = re.match(r"^\s*(\d+)\s+(.*)\s+<([^>]*)>\s*$", line)
            if not m:
                continue
            cnt, auth, email = int(m.group(1)), m.group(2), m.group(3)
            last_lg = git(s["path"], "log", "-n", "1", f"--author={auth}", "--format=%H%x1f%at%x1f%s")
            last_cell = "—"
            if last_lg.returncode == 0 and last_lg.stdout.strip():
                p = last_lg.stdout.strip().split("\x1f")
                if len(p) >= 3:
                    last_cell = f'<a href="/repo/{html.escape(s["id"])}/commit/{p[0]}">{html.escape(p[2])}</a> ({rel_time(int(p[1] or 0))})'
            rows.append(f"<tr><td><div style='display:flex;align-items:center;gap:8px;'>{render_avatar(auth, email, 24)}<div><strong>{html.escape(auth)}</strong><div class='mono' style='font-size:11.5px;color:var(--gh-fg-muted);'>{html.escape(email)}</div></div></div></td><td class='mono'><strong>{cnt}</strong></td><td>{last_cell}</td></tr>")

    body = f"""
    {render_repo_hero(s, 'contributors', health)}
    <main class="gh-container">
      <div class="gh-box">
        <div class="gh-box-header"><strong>Contributors &amp; Recent Modifications</strong></div>
        <table class="gh-table">
          <thead><tr><th>Author</th><th>Commits</th><th>Latest Modification</th></tr></thead>
          <tbody>{''.join(rows) if rows else '<tr><td colspan="3">No contributors yet.</td></tr>'}</tbody>
        </table>
      </div>
    </main>"""
    return page_shell(f"Contributors · {s['id']}", "repos", user, body, len(REPOS_REGISTRY))


def render_repo_live(repo_cfg: Dict[str, Any], user: Dict[str, str]) -> bytes:
    health = probe_service_health(force=True)
    s = get_repo_summary(repo_cfg)
    h = health.get(s["id"], {})
    is_up = bool(h.get("ok"))
    uplink_block = ""
    if s.get("github_uplink"):
        um = s.get("uplink_meta") or {}
        cmts = gh_api_cached(f"repos/{s['github_uplink']}/commits?per_page=8", ttl=180) or []
        cmt_rows = ""
        if isinstance(cmts, list):
            for c in cmts:
                sha = c.get("sha", "")
                cm = c.get("commit") or {}
                msg = (cm.get("message") or "").splitlines()[0]
                auth = (cm.get("author") or {}).get("name", "")
                dt = parse_iso_rel((cm.get("author") or {}).get("date", ""))
                cmt_rows += f'<div class="commit-row"><div>{render_commit_link(msg, c.get("html_url", "#"), ext=True)}<div style="font-size:12px;color:var(--gh-fg-muted);">{html.escape(auth)} · {dt}</div></div><span class="mono gh-badge">{sha[:7]}</span></div>'
        uplink_block = f"""
        <div class="gh-box">
          <div class="gh-box-header">
            <strong>GitHub Uplink Source of Truth: {html.escape(s['github_uplink'])}</strong>
            <a class="gh-btn gh-btn-sm" href="{html.escape(um.get('html_url', 'https://github.com/' + s['github_uplink']))}" target="_blank" rel="noopener">Open on GitHub ↗</a>
          </div>
          <div style="padding:14px;">
            <p style="margin:0 0 10px;color:var(--gh-fg-muted);">{html.escape(um.get('description') or 'Synced remote repository')}</p>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
              <span class="gh-badge">Default branch: {html.escape(str(um.get('default_branch', 'main')))}</span>
              <span class="gh-badge">Pushed: {parse_iso_rel(um.get('pushed_at', ''))}</span>
              <span class="gh-badge">Size: {um.get('size', 0)} KB</span>
            </div>
          </div>
          {cmt_rows}
        </div>"""

    body = f"""
    {render_repo_hero(s, 'live', health)}
    <main class="gh-container">
      <div class="gh-box">
        <div class="gh-box-header"><strong>Live Production Runtime</strong><a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">Launch {html.escape(s['live_label'])} ↗</a></div>
        <table class="gh-table">
          <tbody>
            <tr><th>Live URL</th><td><a href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">{html.escape(s['live_url'])} ↗</a></td></tr>
            <tr><th>Probe Status</th><td><span class="gh-badge {'gh-badge-green' if is_up else 'gh-badge-red'}"><span class="{'live-dot' if is_up else 'live-dot down'}"></span> HTTP {h.get('code', 0)} · {h.get('ms', 0)}ms</span> <span style="font-size:12px;color:var(--gh-fg-muted);margin-left:6px;">({html.escape(h.get('source', 'unknown'))}{(' · ' + html.escape(h.get('checked_at', '')) + ' UTC') if h.get('checked_at') else ''})</span></td></tr>
            <tr><th>Uptime Kuma Monitor</th><td>{f'#{s.get("kuma_monitor_id")} · {html.escape(s.get("kuma_monitor_name", ""))}' if s.get("kuma_monitor_id") else '—'}</td></tr>
            <tr><th>Deployed Version</th><td class="mono">{html.escape(s['version_str'])}</td></tr>
            <tr><th>Runtime Stack</th><td>{html.escape(s['runtime'])}</td></tr>
            <tr><th>Local Path / Node</th><td class="mono">{html.escape(s['node'])} : {html.escape(s['path'])}</td></tr>
            <tr><th>Health Probe Endpoint</th><td class="mono">{html.escape(h.get('health_url') or s.get('health_url', '—'))} <span style="font-size:11.5px;color:var(--gh-fg-muted);">(inherited from Uptime Kuma)</span></td></tr>
          </tbody>
        </table>
      </div>
      {uplink_block}
    </main>"""
    return page_shell(f"Live · {s['id']}", "repos", user, body, len(REPOS_REGISTRY))


