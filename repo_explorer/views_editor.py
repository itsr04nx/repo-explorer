"""GitHub.com-faithful web file editor, live diff/Markdown preview, and Commit changes modal."""
from __future__ import annotations

import difflib
import html
import os
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .config import (
    REPOS_REGISTRY,
    _CACHE_LOCK,
    _SUMMARY_CACHE,
    _TREE_CACHE,
)
from .git_ops import get_repo_summary, read_blob
from .render import page_shell, render_repo_hero
from .services import probe_service_health

SECRET_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("firm_key", re.compile(r"\bsk-firm-[0-9a-f]{16,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----")),
]

BLOCKED_NAMES = {".env", "id_rsa", "id_ed25519", "credentials.json", "secrets.json", "auth.json"}
BLOCKED_EXTS = {".key", ".pem", ".crt", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3", ".pyc", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".zip", ".gz", ".tar", ".pdf"}
MAX_EDIT_BYTES = 512 * 1024


def is_editable_repo(repo_cfg: Dict[str, Any]) -> bool:
    p = str(repo_cfg.get("path") or "")
    rid = str(repo_cfg.get("id") or "")
    if not p or p.startswith("/var/lib/firm-repo-mirrors") or rid == "firm-config-history":
        return False
    return os.path.isdir(os.path.join(p, ".git"))


def _safe_rel_path(repo_path: str, rel: str) -> Tuple[str, Path]:
    clean = (rel or "").replace("\\", "/").strip().lstrip("/")
    if not clean or "\x00" in clean:
        raise ValueError("Invalid file path")
    parts = clean.split("/")
    if any(p in ("", ".", "..", ".git") for p in parts):
        raise ValueError("Unsafe path segment")
    base = Path(repo_path).resolve()
    full = (base / clean).resolve()
    if base not in full.parents:
        raise ValueError("Path escapes repository root")
    name = parts[-1].lower()
    if name in BLOCKED_NAMES or name.startswith(".env.") or os.path.splitext(name)[1] in BLOCKED_EXTS:
        raise ValueError(f"Editing '{parts[-1]}' is blocked (secret or binary file)")
    return clean, full


def _git(repo_path: str, *args: str, user: Dict[str, str] | None = None) -> subprocess.CompletedProcess:
    cmd = ["git", "-c", "safe.directory=*"]
    if user:
        uname = (user.get("name") or user.get("user") or "rohan").strip()
        uemail = (user.get("email") or f"{user.get('user') or 'rohan'}@rohan.run.place").strip()
        cmd.extend(["-c", f"user.name={uname}", "-c", f"user.email={uemail}"])
    cmd.extend(["-C", repo_path, *args])
    return subprocess.run(cmd, capture_output=True, text=True, timeout=20)


def _clear_repo_caches(repo_path: str) -> None:
    with _CACHE_LOCK:
        _SUMMARY_CACHE.pop(repo_path, None)
        for k in [k for k in _TREE_CACHE if k.startswith(repo_path)]:
            _TREE_CACHE.pop(k, None)


def render_editor_page(repo_cfg: Dict[str, Any], ref: str, rel_path: str, mode: str, user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    s = get_repo_summary(repo_cfg)
    rid = html.escape(s["id"])
    editable = is_editable_repo(repo_cfg)
    cur_branch = s.get("branch") or "main"
    eff_ref = ref if ref and ref not in ("HEAD", "WORKING") else cur_branch
    ref_q = urllib.parse.quote(eff_ref, safe="")

    orig_path = rel_path.strip("/") if mode == "edit" else ""
    prefill_path = orig_path if mode == "edit" else (rel_path.strip("/") + "/" if rel_path.strip("/") else "")
    content = ""
    if mode == "edit":
        raw_b = read_blob(s["path"], ref or "HEAD", orig_path)
        if raw_b is None:
            return page_shell("File Not Found", "repos", user, f"{render_repo_hero(s, 'code', health)}<div class='gh-container'><div class='gh-box' style='padding:20px;'>File not found: {html.escape(orig_path)}</div></div>")
        if b"\x00" in raw_b[:4096] or len(raw_b) > MAX_EDIT_BYTES:
            return page_shell("Cannot Edit", "repos", user, f"{render_repo_hero(s, 'code', health)}<div class='gh-container'><div class='gh-box' style='padding:20px;'>Binary or oversized file (&gt;512 KB) cannot be edited in browser.</div></div>")
        content = raw_b.decode("utf-8", errors="replace")

    ro_banner = (
        '<div class="ed-ro-banner">This repository is a <strong>read-only mirror</strong> synced automatically from its source host/config. Editing is disabled here so changes are never overwritten.</div>'
        if not editable else ""
    )
    cancel_href = (
        f"/repo/{rid}/blob/{ref_q}/{urllib.parse.quote(orig_path)}"
        if mode == "edit" else f"/repo/{rid}/tree/{ref_q}/{urllib.parse.quote(rel_path.strip('/'))}"
    )
    default_msg = f"{'Create' if mode == 'new' else 'Update'} {os.path.basename(orig_path) if orig_path else 'file'}"
    title_label = "Create new file" if mode == "new" else f"Editing {os.path.basename(orig_path)}"
    user_disp = html.escape(user.get("name") or user.get("user") or "rohan")
    user_email = html.escape(user.get("email") or f"{user.get('user') or 'rohan'}@rohan.run.place")

    body = f"""
    {render_repo_hero(s, 'code', health)}
    <main class="gh-container" id="gh-editor-root"
          data-repo="{rid}" data-branch="{html.escape(cur_branch)}"
          data-mode="{html.escape(mode)}" data-orig-path="{html.escape(orig_path)}">
      {ro_banner}
      <div class="ed-header-bar">
        <div class="ed-path-wrap">
          <a href="/repo/{rid}/tree/{ref_q}">{rid}</a>
          <span style="color:var(--gh-fg-muted);">/</span>
          <input id="ed-path-input" class="ed-name-input" type="text" value="{html.escape(prefill_path)}"
                 placeholder="path/to/new-file.py" {'disabled' if not editable else ''}>
          <span style="color:var(--gh-fg-muted);font-size:12px;">in <code class="mono">{html.escape(cur_branch)}</code></span>
          <span id="ed-dirty-pill" class="ed-dirty-pill">Unsaved changes</span>
        </div>
        <div class="ed-actions">
          <a class="gh-btn gh-btn-sm" href="{cancel_href}">Cancel changes</a>
          <button id="ed-open-commit" class="gh-btn gh-btn-sm gh-btn-primary" type="button" {'disabled' if not editable else ''}>Commit changes…</button>
        </div>
      </div>

      <div class="ed-box">
        <div class="ed-tabs-bar">
          <div class="ed-tabs">
            <button id="ed-tab-edit" class="ed-tab active" type="button">Edit</button>
            <button id="ed-tab-preview" class="ed-tab" type="button">Preview</button>
          </div>
          <div class="ed-meta-hint">Tab = 4 spaces &middot; Ctrl+S to commit</div>
        </div>
        <div id="ed-editor-grid" class="ed-editor-grid">
          <div id="ed-gutter" class="ed-gutter">1</div>
          <textarea id="ed-textarea" class="ed-textarea" spellcheck="false"
                    {'readonly' if not editable else ''} placeholder="Enter file contents here…">{html.escape(content)}</textarea>
        </div>
        <div id="ed-preview-pane" class="ed-preview-pane"></div>
      </div>
    </main>

    <!-- GitHub.com-style Commit changes modal -->
    <div id="ed-commit-modal" class="ed-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="ed-modal-title">
      <div class="ed-modal">
        <div class="ed-modal-head">
          <h3 id="ed-modal-title">Commit changes</h3>
          <button type="button" class="ed-modal-close" data-ed-close aria-label="Close">&times;</button>
        </div>
        <div class="ed-modal-body">
          <div class="ed-field">
            <label for="ed-commit-msg">Commit message</label>
            <input id="ed-commit-msg" class="ed-input" type="text" placeholder="{html.escape(default_msg)}">
          </div>
          <div class="ed-field">
            <label for="ed-commit-desc">Extended description <span style="font-weight:400;color:var(--gh-fg-muted);">(optional)</span></label>
            <textarea id="ed-commit-desc" class="ed-desc" placeholder="Add an optional extended description…"></textarea>
          </div>
          <div class="ed-field">
            <label class="ed-radio-opt">
              <input type="radio" name="ed_target" value="direct" checked style="margin-top:3px;">
              <span>Commit directly to the <code>{html.escape(cur_branch)}</code> branch</span>
            </label>
            <label class="ed-radio-opt" style="margin-top:6px;">
              <input type="radio" name="ed_target" value="new_branch" style="margin-top:3px;">
              <span style="flex:1;">
                Create a <strong>new branch</strong> for this commit
                <div id="ed-new-branch-wrap" class="ed-branch-wrap">
                  <input id="ed-new-branch-name" class="ed-input mono" type="text" placeholder="patch-branch-name">
                </div>
              </span>
            </label>
          </div>
          <div style="font-size:11.5px;color:var(--gh-fg-muted);">
            Author: <strong>{user_disp}</strong> &lt;{user_email}&gt;
          </div>
          <div id="ed-modal-err" class="ed-modal-err"></div>
        </div>
        <div class="ed-modal-foot">
          <button type="button" class="gh-btn gh-btn-sm" data-ed-close>Cancel</button>
          <button id="ed-commit-submit" type="button" class="gh-btn gh-btn-sm gh-btn-primary">Commit changes</button>
        </div>
      </div>
    </div>"""
    return page_shell(title_label, "repos", user, body, len(REPOS_REGISTRY))


def preview_edit(repo_cfg: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    s = get_repo_summary(repo_cfg)
    orig_path = str(payload.get("orig_path") or "").strip("/")
    new_path = str(payload.get("path") or orig_path).strip("/")
    new_content = str(payload.get("content") or "")
    ref = str(payload.get("ref") or "HEAD")

    orig_text = ""
    if orig_path:
        raw_b = read_blob(s["path"], ref, orig_path)
        if raw_b is not None:
            orig_text = raw_b.decode("utf-8", errors="replace")

    if orig_text == new_content and orig_path == new_path:
        return {"ok": True, "html": '<div style="color:var(--gh-fg-muted);font-size:13px;">No changes detected.</div>'}

    diff_lines = list(difflib.unified_diff(
        orig_text.splitlines(),
        new_content.splitlines(),
        fromfile=f"a/{orig_path or new_path}",
        tofile=f"b/{new_path}",
        lineterm="",
        n=3,
    ))
    rows = []
    for ln in diff_lines:
        if ln.startswith("+++") or ln.startswith("---"):
            continue
        esc = html.escape(ln)
        if ln.startswith("@@"):
            rows.append(f'<tr class="ed-diff-hunk"><td class="ed-diff-sign"></td><td>{esc}</td></tr>')
        elif ln.startswith("+"):
            rows.append(f'<tr class="ed-diff-add"><td class="ed-diff-sign">+</td><td>{esc[1:]}</td></tr>')
        elif ln.startswith("-"):
            rows.append(f'<tr class="ed-diff-del"><td class="ed-diff-sign">&minus;</td><td>{esc[1:]}</td></tr>')
        else:
            rows.append(f'<tr><td class="ed-diff-sign"></td><td>{esc[1:] if ln.startswith(" ") else esc}</td></tr>')
    return {"ok": True, "html": f'<table class="ed-diff-table">{"".join(rows)}</table>'}


def commit_edit(repo_cfg: Dict[str, Any], payload: Dict[str, Any], user: Dict[str, str]) -> Tuple[int, Dict[str, Any]]:
    if not is_editable_repo(repo_cfg):
        return 403, {"ok": False, "error": "This repository is a read-only mirror and cannot be edited here."}

    repo_path = str(repo_cfg["path"])
    rid = str(repo_cfg["id"])
    orig_path = str(payload.get("orig_path") or "").strip("/")
    mode = str(payload.get("mode") or "edit")
    content = str(payload.get("content") or "")
    message = str(payload.get("message") or "").strip()
    description = str(payload.get("description") or "").strip()
    branch_mode = str(payload.get("branch_mode") or "direct")
    base_branch = str(payload.get("base_branch") or "main").strip()
    target_branch = str(payload.get("branch") or base_branch).strip()

    if len(content.encode("utf-8")) > MAX_EDIT_BYTES:
        return 400, {"ok": False, "error": "File exceeds 512 KB browser edit limit."}
    if not message:
        return 400, {"ok": False, "error": "Commit message is required."}

    try:
        clean_path, full_path = _safe_rel_path(repo_path, str(payload.get("path") or ""))
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}

    for rule_name, rx in SECRET_RULES:
        if rx.search(content):
            return 400, {"ok": False, "error": f"Commit blocked by secret guard (matched {rule_name}). Remove secrets or use env vars."}

    if branch_mode == "new_branch":
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,60}$", target_branch) or ".." in target_branch:
            return 400, {"ok": False, "error": "Invalid branch name."}
        cb = _git(repo_path, "checkout", "-b", target_branch)
        if cb.returncode != 0:
            return 400, {"ok": False, "error": f"Could not create branch: {cb.stderr.strip()[:160]}"}
    else:
        target_branch = _git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or base_branch

    full_path.parent.mkdir(parents=True, exist_ok=True)
    to_add = [clean_path]

    # Handle rename if path changed during edit
    if mode == "edit" and orig_path and orig_path != clean_path:
        try:
            old_clean, old_full = _safe_rel_path(repo_path, orig_path)
            if old_full.is_file():
                old_full.unlink()
                to_add.append(old_clean)
        except ValueError:
            pass

    full_path.write_text(content, encoding="utf-8")
    # Ensure ubuntu:ubuntu ownership on Workspace repos if running as root
    try:
        parent_st = full_path.parent.parent.stat() if not full_path.parent.exists() else full_path.parent.stat()
        os.chown(str(full_path), parent_st.st_uid, parent_st.st_gid)
    except Exception:
        pass

    add_r = _git(repo_path, "add", "--", *to_add)
    if add_r.returncode != 0:
        return 500, {"ok": False, "error": f"git add failed: {add_r.stderr.strip()[:160]}"}

    st_r = _git(repo_path, "diff", "--cached", "--name-only")
    if not st_r.stdout.strip():
        return 400, {"ok": False, "error": "No changes to commit."}

    full_msg = message if not description else f"{message}\n\n{description}"
    cm_r = _git(repo_path, "commit", "-m", full_msg, user=user)
    if cm_r.returncode != 0:
        return 500, {"ok": False, "error": f"git commit failed: {cm_r.stderr.strip()[:180]}"}

    sha = _git(repo_path, "rev-parse", "--short", "HEAD").stdout.strip()
    _clear_repo_caches(repo_path)

    return 200, {
        "ok": True,
        "sha": sha,
        "branch": target_branch,
        "path": clean_path,
        "redirect_url": f"/repo/{urllib.parse.quote(rid)}/blob/{urllib.parse.quote(target_branch, safe='')}/{urllib.parse.quote(clean_path)}?committed={sha}",
    }
