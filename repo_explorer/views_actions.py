"""GitHub-Actions-style workflow monitor for firm-doc-hook (/actions, /actions/<id>, /repo/<id>/actions)."""
from __future__ import annotations

import datetime as dt
import html
import json
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import REPOS_REGISTRY, REPO_MAP
from .git_ops import get_repo_summary, rel_time
from .render import linkify_paperclip_ids, page_shell, render_commit_link, render_repo_hero
from .services import probe_service_health

HOOK_DB_PATH = Path("/var/lib/firm-doc-hook/events.db")
PAPERCLIP_BASE_URL = "https://paperclip.rohan.run.place"
PAPERCLIP_API_BASE = "http://172.30.0.7:3100"
PAPERCLIP_COMPANY_ID = "3686b526-37c3-493b-957b-722b30270cef"
_PC_CACHE: Dict[str, Any] = {"ts": 0.0, "by_id": {}}
_PC_LOCK = threading.Lock()
HOOKED_REPOS = [
    "myai", "browser-gateway", "browser-infra", "authelia-nginx", "ai-gateway",
    "paperclip", "db-explorer", "jobs", "incident-viewer", "repo-explorer", "run-ui", "firm-site", "firm-brand", "agent-driver", "firm-config-history",
]


def _fetch_paperclip_statuses(force: bool = False) -> Dict[str, Dict[str, str]]:
    """Non-blocking cache read refreshed by background daemon thread (never stalls UI clicks)."""
    _ensure_bg_refresh()
    if force:
        threading.Thread(target=_refresh_paperclip_once, daemon=True).start()
    with _PC_LOCK:
        return dict(_PC_CACHE["by_id"])

def _effective_state(row: Dict[str, Any], pc_map: Dict[str, Dict[str, str]]) -> tuple[str, str]:
    """Return (visual_state, label) combining hook dispatch state + live Paperclip issue state.
    visual_state in: queued | running | success | error | skipped
    """
    hst = str(row.get("status") or "")
    if hst == "pending":
        return "queued", "Queued (debounce)"
    if hst == "skipped":
        return "skipped", "Skipped"
    if hst == "error":
        return "error", "Failed"
    if hst == "dispatched":
        iid = str(row.get("paperclip_issue_id") or "")
        pc_st = (pc_map.get(iid) or {}).get("status", "")
        if pc_st in ("done", "completed", "closed"):
            return "success", "Completed"
        if pc_st in ("in_progress", "running"):
            return "running", "In progress"
        if pc_st in ("in_review",):
            return "running", "In review"
        if pc_st in ("blocked",):
            return "error", "Blocked"
        if pc_st in ("cancelled", "canceled"):
            return "skipped", "Cancelled"
        if pc_st in ("todo", "backlog", "open", "pending"):
            return "queued", "Waiting for agent"
        return "running", "Dispatched"
    return "queued", hst.title()


def _connect_ro() -> Optional[sqlite3.Connection]:
    if not HOOK_DB_PATH.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{HOOK_DB_PATH}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception:
        return None


_TIMER_CACHE: Dict[str, Any] = {"ts": 0.0, "active": False}
_PC_BG_STARTED = False


def _refresh_paperclip_once() -> None:
    by_id: Dict[str, Dict[str, str]] = {}
    hdrs = {
        "Host": "paperclip",
        "remote-user": "rohan",
        "remote-email": "rohan@rohan.run.place",
        "remote-name": "rohan",
        "remote-groups": "admins",
        "Origin": PAPERCLIP_BASE_URL,
    }
    try:
        req = urllib.request.Request(
            f"{PAPERCLIP_API_BASE}/api/companies/{PAPERCLIP_COMPANY_ID}/issues?limit=200",
            headers=hdrs,
        )
        raw = json.loads(urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "replace"))
        arr = raw if isinstance(raw, list) else raw.get("issues", raw.get("items", []))
        for iss in arr:
            iid = str(iss.get("id") or "")
            if iid:
                by_id[iid] = {
                    "status": str(iss.get("status") or "").lower(),
                    "identifier": str(iss.get("identifier") or ""),
                    "title": str(iss.get("title") or ""),
                }
        with _PC_LOCK:
            _PC_CACHE["ts"] = time.time()
            _PC_CACHE["by_id"] = by_id
    except Exception:
        pass


def _ensure_bg_refresh() -> None:
    global _PC_BG_STARTED
    with _PC_LOCK:
        if _PC_BG_STARTED:
            return
        _PC_BG_STARTED = True

    def _loop() -> None:
        while True:
            _refresh_paperclip_once()
            try:
                r = subprocess.run(
                    ["systemctl", "is-active", "firm-doc-hook-dispatch.timer"],
                    capture_output=True, text=True, timeout=2,
                )
                _TIMER_CACHE["active"] = (r.stdout.strip() == "active")
                _TIMER_CACHE["ts"] = time.time()
            except Exception:
                pass
            time.sleep(20)

    threading.Thread(target=_loop, daemon=True, name="pc-status-refresh").start()


def _timer_active() -> bool:
    _ensure_bg_refresh()
    if _TIMER_CACHE["ts"] > 0:
        return bool(_TIMER_CACHE["active"])
    try:
        r = subprocess.run(
            ["systemctl", "is-active", "firm-doc-hook-dispatch.timer"],
            capture_output=True, text=True, timeout=2,
        )
        ok = (r.stdout.strip() == "active")
        _TIMER_CACHE["active"] = ok
        _TIMER_CACHE["ts"] = time.time()
        return ok
    except Exception:
        return False


def get_actions_counts(repo: str = "") -> Dict[str, int]:
    out = {"total": 0, "pending": 0, "dispatched": 0, "skipped": 0, "error": 0}
    conn = _connect_ro()
    if not conn:
        return out
    try:
        if repo:
            rows = conn.execute("SELECT status, COUNT(*) FROM events WHERE repo=? GROUP BY status", (repo,)).fetchall()
        else:
            rows = conn.execute("SELECT status, COUNT(*) FROM events GROUP BY status").fetchall()
        for st, cnt in rows:
            out[str(st)] = int(cnt)
            out["total"] += int(cnt)
    except Exception:
        pass
    finally:
        conn.close()
    return out


def _status_icon(status: str) -> str:
    if status in ("success",):
        return (
            '<svg class="ga-ico ga-ok" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" aria-label="Completed">'
            '<path d="M8 16A8 8 0 1 1 8 0a8 8 0 0 1 0 16Zm3.78-9.72a.751.751 0 0 0-.018-1.042.751.751 0 0 0-1.042-.018L6.75 9.19 5.28 7.72a.751.751 0 0 0-1.042.018.751.751 0 0 0-.018 1.042l2 2a.75.75 0 0 0 1.06 0Z"/></svg>'
        )
    if status in ("running", "dispatched"):
        return (
            '<svg class="ga-ico ga-running ga-spin" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-label="In progress">'
            '<circle cx="8" cy="8" r="6" stroke-opacity="0.28"/><path d="M8 2a6 6 0 0 1 6 6" stroke-linecap="round"/></svg>'
        )
    if status in ("pending", "queued"):
        return (
            '<svg class="ga-ico ga-pending" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" aria-label="Queued">'
            '<path d="M8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM1.5 8a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Zm7-3.25v2.992l2.028.812a.75.75 0 0 1-.557 1.392l-2.5-1A.751.751 0 0 1 7 8.25v-3.5a.75.75 0 0 1 1.5 0Z"/></svg>'
        )
    if status == "error":
        return (
            '<svg class="ga-ico ga-err" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" aria-label="Failed">'
            '<path d="M2.343 13.657A8 8 0 1 1 13.658 2.343 8 8 0 0 1 2.343 13.657ZM6.03 4.97a.751.751 0 0 0-1.042.018.751.751 0 0 0-.018 1.042L6.94 8 4.97 9.97a.749.749 0 0 0 .326 1.275.749.749 0 0 0 .734-.215L8 9.06l1.97 1.97a.749.749 0 0 0 1.275-.326.749.749 0 0 0-.215-.734L9.06 8l1.97-1.97a.749.749 0 0 0-.326-1.275.749.749 0 0 0-.734.215L8 6.94Z"/></svg>'
        )
    return (
        '<svg class="ga-ico ga-skip" viewBox="0 0 16 16" width="16" height="16" fill="currentColor" aria-label="Skipped">'
        '<path d="M8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM1.5 8a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Zm9.78-2.22-5.5 5.5a.749.749 0 0 1-1.275-.326.749.749 0 0 1 .215-.734l5.5-5.5a.751.751 0 0 1 1.042.018.751.751 0 0 1 .018 1.042Z"/></svg>'
    )


def _status_label(status: str) -> str:
    return {
        "pending": "Queued (debounce)",
        "dispatched": "Dispatched",
        "skipped": "Skipped",
        "error": "Failed",
    }.get(status, status.title())


def _paperclip_link(ident: str, issue_id: str) -> str:
    if not ident and not issue_id:
        return '<span class="ga-muted">—</span>'
    label = ident or issue_id[:8]
    href = f"{PAPERCLIP_BASE_URL}/ROH/issues/{urllib.parse.quote(ident)}" if ident else f"{PAPERCLIP_BASE_URL}/issues/{urllib.parse.quote(issue_id)}"
    return f'<a class="gh-badge gh-badge-blue mono" href="{href}" target="_blank" rel="noopener">{html.escape(label)} ↗</a>'


def _fmt_epoch_rel(epoch: Any) -> str:
    try:
        return rel_time(int(epoch))
    except Exception:
        return "—"


def _query_runs(repo: str = "", status: str = "", q: str = "", limit: int = 100) -> List[Dict[str, Any]]:
    conn = _connect_ro()
    if not conn:
        return []
    try:
        clauses: List[str] = []
        params: List[Any] = []
        if repo:
            clauses.append("repo = ?")
            params.append(repo)
        if status and status in ("pending", "dispatched", "skipped", "error"):
            clauses.append("status = ?")
            params.append(status)
        if q:
            clauses.append("(subject LIKE ? OR short_sha LIKE ? OR author LIKE ? OR target_agent LIKE ? OR paperclip_identifier LIKE ? OR repo LIKE ?)")
            like = f"%{q}%"
            params.extend([like] * 6)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _repo_counts() -> Dict[str, int]:
    conn = _connect_ro()
    if not conn:
        return {}
    try:
        return {str(r[0]): int(r[1]) for r in conn.execute("SELECT repo, COUNT(*) FROM events GROUP BY repo").fetchall()}
    finally:
        conn.close()


def render_actions_page(
    user: Dict[str, str],
    repo_filter: str = "",
    status_filter: str = "",
    q: str = "",
    rcfg: Optional[Dict[str, Any]] = None,
    flash_msg: str = "",
) -> bytes:
    counts = get_actions_counts(repo_filter)
    global_counts = get_actions_counts()
    repo_c = _repo_counts()
    runs = _query_runs(repo=repo_filter, status=status_filter, q=q, limit=120)
    pc_map = _fetch_paperclip_statuses()
    timer_on = _timer_active()

    denom = max(counts["dispatched"] + counts["error"], 1)
    success_pct = int(round(counts["dispatched"] * 100 / denom)) if (counts["dispatched"] + counts["error"]) else 100

    base_url = f"/repo/{html.escape(repo_filter)}/actions" if rcfg else "/actions"

    def filter_href(r: str = "", st: str = "") -> str:
        params: Dict[str, str] = {}
        if not rcfg and r:
            params["repo"] = r
        if st:
            params["status"] = st
        if q:
            params["q"] = q
        qs = urllib.parse.urlencode(params)
        return f"{base_url}?{qs}" if qs else base_url

    # Sidebar
    status_items = ""
    for key, label, cnt_val in [
        ("", "All runs", counts["total"]),
        ("pending", "Queued", counts["pending"]),
        ("dispatched", "Dispatched", counts["dispatched"]),
        ("skipped", "Skipped", counts["skipped"]),
        ("error", "Failed", counts["error"]),
    ]:
        cls = "ga-side-item active" if status_filter == key else "ga-side-item"
        status_items += (
            f'<a class="{cls}" href="{filter_href(repo_filter, key)}">'
            f'<span>{label}</span><span class="gh-counter">{cnt_val}</span></a>'
        )

    repo_sidebar = ""
    if not rcfg:
        repo_sidebar = '<div class="ga-side-hdr">Repositories</div>'
        repo_sidebar += f'<a class="ga-side-item {"active" if not repo_filter else ""}" href="{filter_href("", status_filter)}"><span>All repositories</span><span class="gh-counter">{global_counts["total"]}</span></a>'
        for rname in HOOKED_REPOS:
            cls = "ga-side-item active" if repo_filter == rname else "ga-side-item"
            repo_sidebar += (
                f'<a class="{cls}" href="{filter_href(rname, status_filter)}">'
                f'<span class="mono">{html.escape(rname)}</span>'
                f'<span class="gh-counter">{repo_c.get(rname, 0)}</span></a>'
            )

    # Runs list
    if not runs:
        runs_html = (
            '<div class="ga-empty">'
            '<strong>No workflow runs match this filter yet.</strong>'
            '<div>Push or commit a config/code change via <code>firm-change</code> or <code>git commit</code> to trigger <code>firm-doc-hook</code>.</div>'
            '</div>'
        )
    else:
        row_parts = []
        for r in runs:
            st = str(r["status"])
            vis, vis_lbl = _effective_state(r, pc_map)
            rid = int(r["id"])
            rp = html.escape(r["repo"])
            sha = html.escape(r["short_sha"])
            subj = html.escape(r["subject"])
            auth = html.escape(r["author"])
            agent = html.escape(r["target_agent"] or "—")
            ident_html = _paperclip_link(r.get("paperclip_identifier") or "", r.get("paperclip_issue_id") or "")
            rel = _fmt_epoch_rel(r.get("created_epoch"))
            extra_note = ""
            if st == "skipped" and r.get("skip_reason"):
                extra_note = f' · <span class="ga-muted">{html.escape(r["skip_reason"])}</span>'
            elif st == "error" and r.get("error"):
                extra_note = f' · <span style="color:var(--gh-danger)">{html.escape(r["error"][:72])}</span>'
            elif st == "dispatched" and r.get("dispatched_at"):
                extra_note = f' · dispatched {html.escape(r["dispatched_at"][11:19])}Z'
            row_parts.append(f"""
            <div class="ga-row">
              <div class="ga-row-ico">{_status_icon(vis)}</div>
              <div class="ga-row-main">
                <span class="ga-row-title">{render_commit_link(r["subject"], f"/actions/{rid}", cls="ga-row-title")}</span>
                <div class="ga-row-meta">
                  <span class="mono">#{rid}</span>
                  <span>·</span>
                  <a href="/repo/{rp}"><strong>{rp}</strong></a>
                  <span>·</span>
                  <a class="mono" href="/repo/{rp}/commit/{sha}">{sha}</a>
                  <span>·</span>
                  <span>by {auth}</span>
                  <span>·</span>
                  <span>{rel}{extra_note}</span>
                </div>
              </div>
              <div class="ga-row-right">
                <span class="ga-agent-pill" title="Assigned Paperclip agent">{agent}</span>
                {ident_html}
                <span class="ga-status-pill ga-st-{vis}">{html.escape(vis_lbl)}</span>
              </div>
            </div>""")
        runs_html = "".join(row_parts)

    flash_html = f'<div class="ga-flash">{html.escape(flash_msg)}</div>' if flash_msg else ""

    hero_html = ""
    if rcfg:
        health = probe_service_health()
        s = get_repo_summary(rcfg)
        hero_html = render_repo_hero(s, "actions", health)

    auto_script = """
    <script>
    (function(){
      var key = 'ga_auto_refresh';
      var cb = document.getElementById('gaAutoRefresh');
      if (!cb) return;
      cb.checked = localStorage.getItem(key) === '1';
      var t = null;
      function schedule(){
        if (t) clearTimeout(t);
        if (cb.checked) t = setTimeout(function(){ location.reload(); }, 15000);
      }
      cb.addEventListener('change', function(){
        localStorage.setItem(key, cb.checked ? '1' : '0');
        schedule();
      });
      schedule();
    })();
    </script>"""

    body = f"""
    <link rel="stylesheet" href="/static/actions.css">
    {hero_html}
    <main class="gh-container">
      {flash_html}
      <div class="ga-topbar">
        <div>
          <h2 class="ga-h2">Actions · Doc Sync Workflows</h2>
          <div class="ga-sub">
            <span class="gh-badge {'gh-badge-green' if timer_on else 'gh-badge-red'}"><span class="{'live-dot' if timer_on else 'live-dot down'}"></span> Dispatcher timer: {'active (2m loop · 5m debounce)' if timer_on else 'inactive'}</span>
            <span class="ga-muted" style="margin-left:8px;">11 repos hooked · <code>memory</code> excluded</span>
          </div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <label class="ga-auto-lbl"><input type="checkbox" id="gaAutoRefresh"> Auto-refresh (15s)</label>
          <a class="gh-btn gh-btn-sm" href="{filter_href(repo_filter, status_filter)}">Refresh</a>
          <form method="post" action="/actions/dispatch" style="margin:0;">
            <button class="gh-btn gh-btn-sm gh-btn-primary" type="submit" title="Flush all queued commits to Paperclip immediately (bypass debounce)">Run dispatcher now</button>
          </form>
        </div>
      </div>

      <div class="ga-kpis">
        <div class="ga-kpi"><span class="ga-kpi-l">Total runs</span><strong class="ga-kpi-v">{counts['total']}</strong></div>
        <div class="ga-kpi"><span class="ga-kpi-l">Queued</span><strong class="ga-kpi-v ga-c-pending">{counts['pending']}</strong></div>
        <div class="ga-kpi"><span class="ga-kpi-l">Dispatched</span><strong class="ga-kpi-v ga-c-ok">{counts['dispatched']}</strong></div>
        <div class="ga-kpi"><span class="ga-kpi-l">Skipped</span><strong class="ga-kpi-v">{counts['skipped']}</strong></div>
        <div class="ga-kpi"><span class="ga-kpi-l">Failed</span><strong class="ga-kpi-v ga-c-err">{counts['error']}</strong></div>
        <div class="ga-kpi"><span class="ga-kpi-l">Success rate</span><strong class="ga-kpi-v">{success_pct}%</strong></div>
      </div>

      <div class="ga-layout {'ga-layout-single' if rcfg else ''}">
        <aside class="ga-sidebar">
          <div class="ga-side-hdr">Workflows</div>
          <a class="ga-side-item active" href="/actions"><span>Doc Sync Hook</span><span class="gh-counter">firm</span></a>
          <div class="ga-side-hdr">Run status</div>
          {status_items}
          {repo_sidebar}
        </aside>

        <section class="gh-box" style="margin:0;">
          <div class="gh-box-header" style="gap:10px;flex-wrap:wrap;">
            <strong>{len(runs)} workflow run{'' if len(runs)==1 else 's'}{f' · {html.escape(repo_filter)}' if repo_filter else ''}{f' · {_status_label(status_filter)}' if status_filter else ''}</strong>
            <form method="get" action="{base_url}" style="display:flex;gap:6px;margin-left:auto;">
              {f'<input type="hidden" name="repo" value="{html.escape(repo_filter)}">' if (not rcfg and repo_filter) else ''}
              {f'<input type="hidden" name="status" value="{html.escape(status_filter)}">' if status_filter else ''}
              <input class="ga-search" type="search" name="q" value="{html.escape(q)}" placeholder="Filter runs, SHA, agent, ROH-...">
            </form>
          </div>
          <div class="ga-list">{runs_html}</div>
        </section>
      </div>
    </main>
    {auto_script}"""
    title = f"Actions · {repo_filter}" if rcfg else "Actions · Workflow Runs"
    return page_shell(title, "actions", user, body, len(REPOS_REGISTRY))


def render_action_run_detail(run_id: int, user: Dict[str, str], flash_msg: str = "") -> bytes:
    conn = _connect_ro()
    row = None
    if conn:
        try:
            r = conn.execute("SELECT * FROM events WHERE id = ?", (run_id,)).fetchone()
            row = dict(r) if r else None
        finally:
            conn.close()

    if not row:
        return page_shell(
            f"Run #{run_id} not found",
            "actions",
            user,
            f"<div class='gh-container'><div class='gh-box' style='padding:24px;'>Workflow run #{run_id} not found. <a href='/actions'>Back to Actions</a></div></div>",
        )

    st = str(row["status"])
    pc_map = _fetch_paperclip_statuses()
    vis, vis_lbl = _effective_state(row, pc_map)
    pc_status = (pc_map.get(str(row.get("paperclip_issue_id") or "")) or {}).get("status", "")
    rp = html.escape(row["repo"])
    sha = html.escape(row["short_sha"])
    files = json.loads(row.get("changed_files") or "[]")
    ident_html = _paperclip_link(row.get("paperclip_identifier") or "", row.get("paperclip_issue_id") or "")

    # 4-stage pipeline step states (live synced with Paperclip!)
    s1 = "done"
    s2 = "skip" if (st == "skipped") else ("pending" if st == "pending" else "done")
    s3 = "skip" if st == "skipped" else ("pending" if st == "pending" else ("err" if st == "error" and not row.get("target_agent") else "done"))
    s4 = "done" if vis == "success" else ("running" if vis == "running" else ("err" if vis == "error" else ("skip" if vis == "skipped" else "pending")))

    def step_card(num: str, name: str, sub: str, state: str) -> str:
        icon_key = {"done": "success", "running": "running", "err": "error", "skip": "skipped"}.get(state, "pending")
        icon = _status_icon(icon_key)
        return f"""
        <div class="ga-step ga-step-{state}">
          <div class="ga-step-ico">{icon}</div>
          <div>
            <div class="ga-step-title">{num}. {html.escape(name)}</div>
            <div class="ga-step-sub">{html.escape(sub)}</div>
          </div>
        </div>"""

    # Build GitHub-Actions-style console log lines
    log_lines: List[str] = [
        f"[{row['created_at']}] ::group::1. Git post-commit hook",
        f"  repo      = {row['repo']}",
        f"  commit    = {row['commit_sha']}",
        f"  author    = {row['author']}" + (f" ({row['actor_slug']})" if row.get("actor_slug") else ""),
        f"  subject   = {row['subject']}",
        f"  files     = {len(files)} changed ({row.get('relevant_count', 0)} doc-relevant)",
        f"[{row['created_at']}] ::endgroup::",
        f"[{row['created_at']}] ::group::2. Changed files & secret-free diffstat",
    ]
    for f in files[:60]:
        log_lines.append(f"  M  {f}")
    if len(files) > 60:
        log_lines.append(f"  ... (+{len(files) - 60} more files)")
    if row.get("diff_stat"):
        log_lines.append("  ---")
        for dl in str(row["diff_stat"]).splitlines():
            log_lines.append(f"  {dl}")
    log_lines.append(f"[{row['created_at']}] ::endgroup::")
    log_lines.append(f"[{row['created_at']}] ::group::3. Routing & Paperclip dispatch")
    log_lines.append(f"  target_agent = {row.get('target_agent') or 'unassigned'}")
    log_lines.append(f"  status       = {st}")
    if row.get("skip_reason"):
        log_lines.append(f"  skip_reason  = {row['skip_reason']}")
    if row.get("paperclip_identifier") or row.get("paperclip_issue_id"):
        log_lines.append(f"  ticket       = {row.get('paperclip_identifier')} ({row.get('paperclip_issue_id')})")
    if row.get("dispatched_at"):
        log_lines.append(f"  dispatched   = {row['dispatched_at']}")
    if row.get("error"):
        log_lines.append(f"  ERROR        = {row['error']}")
    log_lines.append(f"[{row.get('dispatched_at') or row['created_at']}] ::endgroup::")

    log_html = "\n".join(
        f'<span class="ga-ln">{i:02d}</span>{html.escape(ln)}'
        for i, ln in enumerate(log_lines, 1)
    )

    # Action controls
    ctrl_btns = []
    if st == "pending":
        ctrl_btns.append(
            '<form method="post" action="/actions/dispatch" style="margin:0;">'
            '<button class="gh-btn gh-btn-sm gh-btn-primary" type="submit">Dispatch now</button></form>'
        )
        ctrl_btns.append(
            f'<form method="post" action="/actions/{run_id}/skip" style="margin:0;">'
            '<button class="gh-btn gh-btn-sm" type="submit">Skip run</button></form>'
        )
    elif st in ("error", "skipped"):
        ctrl_btns.append(
            f'<form method="post" action="/actions/{run_id}/requeue" style="margin:0;">'
            '<button class="gh-btn gh-btn-sm gh-btn-primary" type="submit">Re-queue run</button></form>'
        )

    flash_html = f'<div class="ga-flash">{html.escape(flash_msg)}</div>' if flash_msg else ""

    body = f"""
    <link rel="stylesheet" href="/static/actions.css">
    <main class="gh-container">
      {flash_html}
      <div style="margin-bottom:10px;font-size:12.5px;">
        <a href="/actions">&larr; All workflow runs</a>
        <span class="ga-muted"> / </span>
        <a href="/repo/{rp}/actions">{rp}</a>
        <span class="ga-muted"> / Run #{run_id}</span>
      </div>
      <div class="ga-detail-head gh-box">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:14px 16px;">
          <div style="display:flex;gap:10px;align-items:flex-start;min-width:0;flex:1;">
            <div style="margin-top:3px;">{_status_icon(vis)}</div>
            <div style="min-width:0;">
              <h2 class="ga-h2" style="margin:0 0 4px;">{linkify_paperclip_ids(row['subject'])}</h2>
              <div class="ga-row-meta">
                <span class="ga-status-pill ga-st-{vis}">{html.escape(vis_lbl)}</span>
                <span class="mono">#{run_id}</span>
                <span>·</span>
                <a href="/repo/{rp}"><strong>{rp}</strong></a>
                <span>·</span>
                <a class="mono" href="/repo/{rp}/commit/{sha}">{sha}</a>
                <span>·</span>
                <span>by {html.escape(row['author'])}</span>
                <span>·</span>
                <span>queued {_fmt_epoch_rel(row.get('created_epoch'))}</span>
              </div>
            </div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            {ident_html}
            {''.join(ctrl_btns)}
          </div>
        </div>
      </div>

      <div class="ga-steps-grid">
        {step_card("1", "Git post-commit hook", f"{row['repo']} @ {row['short_sha']}", s1)}
        {step_card("2", "Filter & debounce", row.get("skip_reason") or f"{row.get('relevant_count',0)} relevant file(s)", s2)}
        {step_card("3", "Route to agent", row.get("target_agent") or "—", s3)}
        {step_card("4", "Paperclip execution", f"{row.get('paperclip_identifier') or '—'} · {pc_status or vis_lbl}", s4)}
      </div>

      <div class="gh-box" style="margin-top:14px;">
        <div class="gh-box-header">
          <strong>Workflow Job Logs</strong>
          <span class="mono ga-muted">{len(log_lines)} lines</span>
        </div>
        <pre class="ga-console">{log_html}</pre>
      </div>
    </main>"""
    return page_shell(f"Run #{run_id} · Actions", "actions", user, body, len(REPOS_REGISTRY))


def run_hook_dispatch() -> str:
    r = subprocess.run(
        ["/usr/local/bin/firm-doc-hook", "dispatch", "--force"],
        capture_output=True, text=True, timeout=30,
    )
    return (r.stdout + r.stderr).strip() or "Dispatched."


def run_hook_skip(run_id: int) -> str:
    r = subprocess.run(
        ["/usr/local/bin/firm-doc-hook", "skip", str(int(run_id))],
        capture_output=True, text=True, timeout=10,
    )
    return (r.stdout + r.stderr).strip() or f"Skipped #{run_id}."


def run_hook_requeue(run_id: int) -> str:
    conn = sqlite3.connect(str(HOOK_DB_PATH), timeout=10.0)
    try:
        cur = conn.execute(
            "UPDATE events SET status='pending', skip_reason='', error='' WHERE id=?",
            (int(run_id),),
        )
        conn.commit()
        return f"Re-queued run #{run_id}." if cur.rowcount else f"Run #{run_id} not found."
    finally:
        conn.close()
