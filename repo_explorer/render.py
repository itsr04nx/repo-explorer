"""Shared rendering helpers: syntax highlighting, Markdown, page shell, and repo hero."""
from __future__ import annotations

import functools
import html
import json
import os
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name, get_lexer_for_filename, guess_lexer
from pygments.util import ClassNotFound

from .config import DIST_DIR, REPOS_REGISTRY
from .services import gh_api_cached, render_avatar

def highlight_lines(code: str, filename: str) -> List[str]:
    try:
        lexer = get_lexer_for_filename(filename, stripall=False)
    except ClassNotFound:
        try:
            lexer = guess_lexer(code[:2048])
        except ClassNotFound:
            lexer = TextLexer()
    fmt = HtmlFormatter(nowrap=True)
    rendered = highlight(code, lexer, fmt)
    lines = rendered.splitlines()
    if code.endswith("\n") and len(lines) < code.count("\n"):
        lines.append("")
    return lines


def render_markdown(md_text: str, repo_id: Optional[str] = None, ref: str = "main", base_dir: str = "") -> str:
    """Clean Markdown -> GitHub HTML renderer with Pygments fenced code blocks & tables."""
    lines = md_text.splitlines()
    out: List[str] = []
    i = 0

    def inline_fmt(s: str) -> str:
        tokens: List[str] = []

        def hold_code(m):
            tokens.append(f"<code>{html.escape(m.group(1))}</code>")
            return f"\x00CODE{len(tokens)-1}\x00"

        s = re.sub(r"`([^`]+)`", hold_code, s)
        s = html.escape(s)
        s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", lambda m: f'<img src="{html.escape(m.group(2))}" alt="{html.escape(m.group(1))}" style="max-width:100%;">', s)

        def link_sub(m):
            txt, href = m.group(1), m.group(2).strip()
            if repo_id and not href.startswith(("http://", "https://", "#", "mailto:", "/")):
                resolved = os.path.normpath(os.path.join(base_dir, href)).lstrip("./")
                href = f"/repo/{repo_id}/blob/{urllib.parse.quote(ref)}/{urllib.parse.quote(resolved)}"
            ext_attr = ' target="_blank" rel="noopener"' if href.startswith(("http://", "https://")) else ""
            return f'<a href="{html.escape(href)}"{ext_attr}>{txt}</a>'

        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link_sub, s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
        for idx, tok in enumerate(tokens):
            s = s.replace(f"\x00CODE{idx}\x00", tok)
        return s

    while i < len(lines):
        ln = lines[i]
        m_fence = re.match(r"^```([a-zA-Z0-9_+-]*)\s*$", ln)
        if m_fence:
            lang = m_fence.group(1).strip().lower()
            code_buf = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                code_buf.append(lines[i])
                i += 1
            i += 1
            code_str = "\n".join(code_buf)
            try:
                lexer = get_lexer_by_name(lang) if lang else TextLexer()
            except ClassNotFound:
                lexer = TextLexer()
            out.append(highlight(code_str, lexer, HtmlFormatter(cssclass="highlight")))
            continue

        if not ln.strip():
            i += 1
            continue

        if re.match(r"^(\-{3,}|\*{3,}|_{3,})\s*$", ln):
            out.append("<hr>")
            i += 1
            continue

        m_h = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m_h:
            lvl = len(m_h.group(1))
            out.append(f"<h{lvl}>{inline_fmt(m_h.group(2))}</h{lvl}>")
            i += 1
            continue

        if ln.startswith(">"):
            bq = []
            while i < len(lines) and lines[i].startswith(">"):
                bq.append(lines[i].lstrip(">").strip())
                i += 1
            out.append(f"<blockquote><p>{'<br>'.join(inline_fmt(x) for x in bq)}</p></blockquote>")
            continue

        if "|" in ln and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", lines[i + 1]):
            headers = [c.strip() for c in ln.strip().strip("|").split("|")]
            i += 2
            rows_html = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                cols = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows_html.append("<tr>" + "".join(f"<td>{inline_fmt(c)}</td>" for c in cols) + "</tr>")
                i += 1
            thead = "<tr>" + "".join(f"<th>{inline_fmt(h)}</th>" for h in headers) + "</tr>"
            out.append(f"<table><thead>{thead}</thead><tbody>{''.join(rows_html)}</tbody></table>")
            continue

        if re.match(r"^\s*[-*+]\s+", ln):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(f"<li>{inline_fmt(re.sub(r'^\s*[-*+]\s+', '', lines[i]))}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        if re.match(r"^\s*\d+\.\s+", ln):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(f"<li>{inline_fmt(re.sub(r'^\s*\d+\.\s+', '', lines[i]))}</li>")
                i += 1
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        para = []
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,6}\s|```|>|\s*[-*+]\s|\s*\d+\.\s|---)", lines[i]):
            if "|" in lines[i] and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|", lines[i + 1]):
                break
            para.append(inline_fmt(lines[i]))
            i += 1
        out.append(f"<p>{' '.join(para)}</p>")

    return "\n".join(out)


_PAPERCLIP_ID_RE = re.compile(r"\b(ROH-\d+)\b")
_PAPERCLIP_ISSUE_URL = "https://paperclip.rohan.run.place/ROH/issues/"


def linkify_paperclip_ids(text: str) -> str:
    """HTML-escape text and strictly autolink uppercase Paperclip issue IDs (ROH-<digits>)."""
    escaped = html.escape(text or "")
    return _PAPERCLIP_ID_RE.sub(
        lambda m: (
            f'<a class="gh-pc-link mono" '
            f'href="{_PAPERCLIP_ISSUE_URL}{m.group(1)}" '
            f'target="_blank" rel="noopener" '
            f'title="Open {m.group(1)} in Paperclip">{m.group(1)}</a>'
        ),
        escaped,
    )


def render_commit_link(text: str, href: str, cls: str = "", style: str = "", ext: bool = False) -> str:
    """Render commit message linking normal text to commit href and strict ROH-<digits> to Paperclip (no nested <a>)."""
    raw = text or ""
    if not _PAPERCLIP_ID_RE.search(raw):
        ca = f' class="{cls}"' if cls else ""
        sa = f' style="{style}"' if style else ""
        ea = ' target="_blank" rel="noopener"' if ext else ""
        return f'<a{ca} href="{html.escape(href)}"{sa}{ea}>{html.escape(raw)}</a>'
    ca = f' class="{cls}"' if cls else ""
    sa = f' style="{style}"' if style else ""
    ea = ' target="_blank" rel="noopener"' if ext else ""
    ehref = html.escape(href)
    parts: List[str] = []
    pos = 0
    for m in _PAPERCLIP_ID_RE.finditer(raw):
        seg = raw[pos:m.start()]
        if seg:
            parts.append(f'<a{ca} href="{ehref}"{sa}{ea}>{html.escape(seg)}</a>')
        pid = m.group(1)
        parts.append(
            f'<a class="gh-pc-link mono" href="{_PAPERCLIP_ISSUE_URL}{pid}" '
            f'target="_blank" rel="noopener" title="Open {pid} in Paperclip">{pid}</a>'
        )
        pos = m.end()
    tail = raw[pos:]
    if tail:
        parts.append(f'<a{ca} href="{ehref}"{sa}{ea}>{html.escape(tail)}</a>')
    return "".join(parts)


def _repo_switcher_json() -> str:
    items = [
        {
            "id": r["id"],
            "name": r.get("name") or r["id"],
            "category": r.get("category") or "",
            "node": r.get("node") or "",
            "icon": r.get("icon") or "repo.svg",
            "desc": r.get("description") or "",
        }
        for r in REPOS_REGISTRY
    ]
    return json.dumps(items, separators=(",", ":")).replace("</", "<\\/")


def page_shell(title: str, active_tab: str, user: Dict[str, str], body_html: str, core_count: int = 0, gh_count: int = 0) -> bytes:
    avatar = render_avatar(user.get("name") or user.get("user") or "rohan", user.get("email", ""), size=26)
    disp = html.escape(user.get("name") or user.get("user") or "User")
    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} — rohan-homelab</title>
  <link rel="icon" type="image/png" sizes="32x32" href="https://ui.rohan.run.place/brand/assets/repo/favicon-32.png">
  <link rel="icon" type="image/x-icon" href="https://ui.rohan.run.place/brand/assets/repo/favicon.ico">
  <link rel="apple-touch-icon" sizes="180x180" href="https://ui.rohan.run.place/brand/assets/repo/apple-touch-icon.png">
  <script>/* Pre-paint theme (anti-flash), matching run-ui.js getTheme(): rui_theme cookie > localStorage rui-theme > prefers-color-scheme. Runs before CSS paint. */(function(){{try{{var m=document.cookie.match(/(?:^|;\\s*)rui_theme=(dark|light)(?:;|$)/),v=m?m[1]:localStorage.getItem("rui-theme"),t=(v==="dark"||v==="light")?v:(window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");document.documentElement.setAttribute("data-theme",t);document.documentElement.style.colorScheme=t;}}catch(e){{}}}})();</script>
  <link rel="stylesheet" href="https://ui.rohan.run.place/run-ui.css?v=20261221_global">
  <link rel="stylesheet" href="/static/style.css?v=20261229_header">
  <link rel="stylesheet" href="/static/pygments.css">
  <link rel="stylesheet" href="/static/repo_switcher.css?v=20261223_1">
  <link rel="stylesheet" href="/static/actions.css">
  <link rel="stylesheet" href="/static/commit_diff.css">
  <link rel="stylesheet" href="/static/code_intel.css?v=20261225_theme2">
  <link rel="stylesheet" href="/static/editor.css?v=20261225_ed2">
  <link rel="stylesheet" href="/static/sg_chat.css?v=20261225_ds5">
  <script src="/static/app.js"></script>
  <script src="/static/spa.js?v=20261223_1" defer></script>
  <script src="/static/repo_switcher.js?v=20261223_1" defer></script>
</head>
<body>
<header class="gh-header rui-navbar-brand">
  <div class="gh-header-top">
    <a class="gh-logo-link" href="/">
      <img src="https://ui.rohan.run.place/brand/assets/repo/icon-128.png" alt="Repo Explorer" style="border-radius:6px;">
      <span>rohan-homelab</span>
      <span class="gh-org-pill">repo.rohan.run.place</span>
    </a>
    <button type="button" class="gh-rs-header-btn" data-repo-switcher-open="header" aria-haspopup="dialog" aria-expanded="false" title="Switch repository (Ctrl+K)">
      <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 .75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8Z"/></svg>
      <span class="gh-rs-header-label">Repos</span>
      <svg width="12" height="12" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4.427 7.427l3.396 3.396a.25.25 0 0 0 .354 0l3.396-3.396A.25.25 0 0 0 11.396 7H4.604a.25.25 0 0 0-.177.427Z"/></svg>
      <span class="gh-rs-kbd">Ctrl+K</span>
    </button>
    <form class="gh-search-form" action="/search" method="get">
      <svg class="gh-search-icon" width="14" height="14" viewBox="0 0 16 16" fill="currentColor"><path d="M10.68 11.74a6 6 0 0 1-7.922-8.982 6 6 0 0 1 8.982 7.922l3.04 3.04a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215ZM11.5 7a4.499 4.499 0 1 0-8.997 0A4.499 4.499 0 0 0 11.5 7Z"/></svg>
      <input id="global-search" class="gh-search-input" type="search" name="q" placeholder="Search code, files, commits across repos...">
      <span class="gh-search-kbd">/</span>
    </form>
    <div class="gh-header-actions">
      <button type="button" class="gh-btn gh-btn-sm" onclick="toggleTheme()" title="Toggle GitHub Light / Dark Theme">
        <svg id="icon-sun" width="14" height="14" viewBox="0 0 16 16" fill="currentColor" style="display:none"><path d="M8 12a4 4 0 1 1 0-8 4 4 0 0 1 0 8Zm0-1.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Zm5.657-8.157a.75.75 0 0 1 0 1.061l-1.061 1.06a.749.749 0 0 1-1.275-.326.749.749 0 0 1 .215-.734l1.06-1.06a.75.75 0 0 1 1.06 0Zm-9.193 9.193a.75.75 0 0 1 0 1.06l-1.06 1.061a.75.75 0 1 1-1.061-1.06l1.06-1.061a.75.75 0 0 1 1.061 0ZM8 0a.75.75 0 0 1 .75.75v1.5a.75.75 0 0 1-1.5 0V.75A.75.75 0 0 1 8 0ZM3 8a.75.75 0 0 1-.75.75H.75a.75.75 0 0 1 0-1.5h1.5A.75.75 0 0 1 3 8Zm13 0a.75.75 0 0 1-.75.75h-1.5a.75.75 0 0 1 0-1.5h1.5A.75.75 0 0 1 16 8Zm-8 5a.75.75 0 0 1 .75.75v1.5a.75.75 0 0 1-1.5 0v-1.5A.75.75 0 0 1 8 13Zm3.536-1.464a.75.75 0 0 1 1.06 0l1.061 1.06a.75.75 0 0 1-1.06 1.061l-1.061-1.06a.75.75 0 0 1 0-1.061ZM2.343 2.343a.75.75 0 0 1 1.061 0l1.06 1.061a.751.751 0 0 1-.018 1.042.751.751 0 0 1-1.042.018l-1.06-1.06a.75.75 0 0 1 0-1.061Z"/></svg>
        <svg id="icon-moon" width="14" height="14" viewBox="0 0 16 16" fill="currentColor"><path d="M9.598 1.591a.749.749 0 0 1 .785-.175 7.001 7.001 0 1 1-8.967 8.967.75.75 0 0 1 .961-.96 5.5 5.5 0 0 0 7.046-7.046.75.75 0 0 1 .175-.786Zm1.616 1.945a7 7 0 0 1-7.678 7.678 5.499 5.499 0 1 0 7.678-7.678Z"/></svg>
        <span id="theme-label">Light</span>
      </button>
      <a class="gh-btn gh-btn-sm" href="/sync" title="Sync nodes &amp; refresh GitHub uplink">Sync Uplink</a>
      <a class="gh-btn gh-btn-sm" href="https://auth.rohan.run.place/" target="_blank" rel="noopener">SSO Portal</a>
      <span style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;" title="{disp}">{avatar}<span class="mono">{disp}</span></span>
    </div>
  </div>
  <nav class="gh-nav-tabs">
    <a class="gh-tab {'active' if active_tab=='repos' else ''}" href="/">Core Repositories <span class="gh-counter">{core_count or len(REPOS_REGISTRY)}</span></a>
    <a class="gh-tab {'active' if active_tab=='actions' else ''}" href="/actions">Actions</a>
    <a class="gh-tab {'active' if active_tab=='services' else ''}" href="/services">Live Production Apps</a>
    <a class="gh-tab {'active' if active_tab=='uplink' else ''}" href="/uplink">GitHub Uplink {f'<span class=\"gh-counter\">{gh_count}</span>' if gh_count else ''}</a>
    <a class="gh-tab {'active' if active_tab=='activity' else ''}" href="/activity">Audit &amp; History</a>
    <a class="gh-tab {'active' if active_tab=='search' else ''}" href="/search">Code Search &amp; Intel</a>
  </nav>
</header>
<script type="application/json" id="repo-switcher-data">{_repo_switcher_json()}</script>
<div id="spa-root">
{body_html}
</div>
<script src="/static/editor.js?v=20261225_ed" defer></script>
<script src="/static/sg_chat.js?v=20261225_ds6" defer></script>
{'<script src="/static/enhance.js" defer></script>' if (DIST_DIR / "enhance.js").is_file() else ''}
</body>
</html>"""
    return html_doc.encode("utf-8")


def icon_file_svg() -> str:
    return '<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" style="color:var(--gh-fg-muted);flex-shrink:0"><path d="M2 1.75C2 .784 2.784 0 3.75 0h6.586c.464 0 .909.184 1.237.513l2.914 2.914c.329.328.513.773.513 1.237v9.586A1.75 1.75 0 0 1 13.25 16h-9.5A1.75 1.75 0 0 1 2 14.25Zm1.75-.25a.25.25 0 0 0-.25.25v12.5c0 .138.112.25.25.25h9.5a.25.25 0 0 0 .25-.25V6h-2.75A1.75 1.75 0 0 1 9 4.25V1.5Zm6.75.062V4.25c0 .138.112.25.25.25h2.688l-.011-.013-2.914-2.914-.013-.011Z"/></svg>'


def icon_dir_svg() -> str:
    return '<svg width="16" height="16" viewBox="0 0 16 16" fill="#54aeff" style="flex-shrink:0"><path d="M1.75 1A1.75 1.75 0 0 0 0 2.75v10.5C0 14.216.784 15 1.75 15h12.5A1.75 1.75 0 0 0 16 13.25v-8.5A1.75 1.75 0 0 0 14.25 3H7.5a.25.25 0 0 1-.2-.1l-.9-1.2C6.07 1.26 5.55 1 5 1H1.75Z"/></svg>'



def render_repo_hero(s: Dict[str, Any], subtab: str, health_map: Dict[str, Any]) -> str:
    h = health_map.get(s["id"], {})
    is_up = bool(h.get("ok"))
    dot_cls = "live-dot" if is_up else "live-dot down"
    status_txt = f"Live · HTTP {h.get('code', 0)} · {h.get('ms', 0)}ms" if is_up else "Offline"
    uplink_btn = ""
    if s.get("github_uplink"):
        uplink_btn = f'<a class="gh-btn gh-btn-sm" href="/uplink/{html.escape(s["github_uplink"])}">GitHub Uplink ({html.escape(s["github_uplink"])})</a>'
    rid = html.escape(s["id"])
    return f"""
    <div class="repo-hero">
      <div class="repo-hero-inner">
        <div class="repo-hero-row">
          <div class="repo-hero-title">
            <img src="{html.escape(s['icon'] if str(s['icon']).startswith(('http://', 'https://', '/')) else '/icons/' + str(s['icon']))}" alt="" style="width:32px;height:32px;object-fit:contain;border-radius:6px;">
            <h1 style="display:inline-flex;align-items:center;gap:4px;"><a href="/">rohan-homelab</a> <span style="color:var(--gh-fg-muted);font-weight:400;">/</span> <button type="button" class="gh-rs-hero-btn" data-repo-switcher-open="hero" aria-haspopup="dialog" aria-expanded="false" title="Switch repository (Ctrl+K)"><span>{html.escape(s['id'])}</span><svg class="gh-rs-chev" width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4.427 7.427l3.396 3.396a.25.25 0 0 0 .354 0l3.396-3.396A.25.25 0 0 0 11.396 7H4.604a.25.25 0 0 0-.177.427Z"/></svg></button></h1>
            <span class="gh-badge">{html.escape(s['node'])}</span>
            <span class="gh-badge {'gh-badge-green' if is_up else 'gh-badge-red'}"><span class="{dot_cls}"></span> {html.escape(s['version_str'])} ({status_txt})</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            {uplink_btn}
            <a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">Open {html.escape(s['live_label'])} ↗</a>
          </div>
        </div>
        <div class="repo-subtabs">
          <a class="gh-tab {'active' if subtab=='code' else ''}" href="/repo/{rid}">Code</a>
          <a class="gh-tab {'active' if subtab=='commits' else ''}" href="/repo/{rid}/commits">Commits <span class="gh-counter">{s['commit_count']}</span></a>
          <a class="gh-tab {'active' if subtab=='actions' else ''}" href="/repo/{rid}/actions">Actions</a>
          <a class="gh-tab {'active' if subtab=='contributors' else ''}" href="/repo/{rid}/contributors">Who Modified</a>
          <a class="gh-tab {'active' if subtab=='live' else ''}" href="/repo/{rid}/live">Live Production &amp; Uplink</a>
          <a class="gh-tab {'active' if subtab=='settings' else ''}" href="/repo/{rid}/settings">Settings</a>
        </div>
      </div>
    </div>"""



@functools.lru_cache(maxsize=1)
def build_pygments_css() -> bytes:
    light = HtmlFormatter(style="default").get_style_defs('html[data-theme="light"] .highlight')
    dark = HtmlFormatter(style="github-dark").get_style_defs('html[data-theme="dark"] .highlight')
    extra = 'html[data-theme="light"] .highlight, html[data-theme="dark"] .highlight { background: transparent !important; }\n'
    return (light + "\n" + dark + "\n" + extra).encode("utf-8")


