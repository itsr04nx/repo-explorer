#!/usr/bin/env python3
"""homelab-repo-explorer: Slim HTTP entrypoint & router (repo.rohan.run.place)."""

from __future__ import annotations

import gzip
import json
import threading
import mimetypes
import os
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict

from repo_explorer.config import (
    DIST_DIR,
    HOST,
    ICONS_DIRS,
    PORT,
    REPOS_REGISTRY,
    REPO_MAP,
    STATIC_DIR,
    _CACHE_LOCK,
    _GH_CACHE,
    _HEALTH_CACHE,
    _SUMMARY_CACHE,
    _TREE_CACHE,
    log,
)
from repo_explorer.git_ops import _run, read_blob
from repo_explorer.render import build_pygments_css, page_shell
from repo_explorer.services import resolve_avatar_file
from repo_explorer.views_editor import commit_edit, preview_edit, render_editor_page, render_repo_settings_page, update_repo_settings
from repo_explorer.views_actions import (
    render_action_run_detail,
    render_actions_page,
    run_hook_dispatch,
    run_hook_requeue,
    run_hook_skip,
)
from repo_explorer.views_portal import (
    render_global_activity,
    render_search,
    render_services_matrix,
    render_uplink_list,
    render_uplink_repo,
)
from repo_explorer.views_repo import (
    render_commit_diff,
    render_commits_list,
    render_contributors,
    render_home,
    render_repo_blob,
    render_repo_live,
    render_repo_tree,
)

class RepoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("%s - %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", cache: str = "no-store") -> None:
        enc = self.headers.get("Accept-Encoding", "")
        compressible = any(t in ctype for t in ("text/", "application/json", "application/javascript", "image/svg+xml"))
        use_gzip = compressible and len(body) > 1024 and "gzip" in enc.lower()
        payload = gzip.compress(body, compresslevel=5) if use_gzip else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(payload)

    def _current_user(self) -> Dict[str, str]:
        return {
            "user": self.headers.get("Remote-User", "rohan"),
            "name": self.headers.get("Remote-Name", "") or self.headers.get("Remote-User", "Rohan"),
            "email": self.headers.get("Remote-Email", ""),
            "groups": self.headers.get("Remote-Groups", ""),
        }

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)
        user = self._current_user()

        if path == "/api/health":
            payload = json.dumps({"ok": True, "service": "homelab-repo-explorer", "repos": len(REPOS_REGISTRY)}).encode()
            return self._send(200, payload, "application/json")

        if path == "/search/graphify-html":
            try:
                with urllib.request.urlopen("http://127.0.0.1:17179/html", timeout=10) as r:
                    return self._send(200, r.read(), "text/html; charset=utf-8")
            except Exception as exc:
                return self._send(503, f"Graphify HTML unavailable: {exc}".encode(), "text/plain")

        if path.startswith("/api/intel/graphify/"):
            sub_gf = path[len("/api/intel/graphify/"):].strip("/")
            qs_raw = parsed.query
            url_gf = f"http://127.0.0.1:17179/{sub_gf}" + (f"?{qs_raw}" if qs_raw else "")
            try:
                with urllib.request.urlopen(url_gf, timeout=15) as r:
                    return self._send(r.status, r.read(), r.headers.get("Content-Type", "application/json"))
            except Exception as exc:
                return self._send(502, json.dumps({"error": f"Graphify backend error: {exc}"}).encode(), "application/json")

        if path == "/api/intel/chats":
            from repo_explorer import sg_chat_store
            uid = user.get("user") or "rohan"
            return self._send(200, json.dumps({"ok": True, "chats": sg_chat_store.list_chats(uid)}, default=str).encode(), "application/json")

        if path.startswith("/api/intel/chats/"):
            from repo_explorer import sg_chat_store
            cid = path[len("/api/intel/chats/"):].strip("/")
            uid = user.get("user") or "rohan"
            ch = sg_chat_store.get_chat(cid, uid)
            if not ch:
                return self._send(404, json.dumps({"ok": False, "error": "Chat not found"}).encode(), "application/json")
            return self._send(200, json.dumps(ch, default=str).encode(), "application/json")

        if path.startswith("/api/intel/"):
            from repo_explorer.code_intel import ENGINE
            sub = path[len("/api/intel/"):].strip("/")
            if sub == "status":
                return self._send(200, json.dumps(ENGINE.status()).encode(), "application/json")
            if sub == "search":
                q_p = (qs.get("q") or [""])[0]
                lim = int((qs.get("limit") or ["60"])[0] or 60)
                return self._send(200, json.dumps(ENGINE.search(q_p, limit=lim), default=str).encode(), "application/json")
            if sub == "symbols":
                return self._send(200, json.dumps(ENGINE.find_symbols(
                    q=(qs.get("q") or [""])[0],
                    repo=(qs.get("repo") or [""])[0],
                    kind=(qs.get("kind") or [""])[0],
                    limit=int((qs.get("limit") or ["50"])[0] or 50),
                ), default=str).encode(), "application/json")
            if sub == "refs":
                return self._send(200, json.dumps(ENGINE.find_references(
                    symbol=(qs.get("symbol") or qs.get("q") or [""])[0],
                    repo=(qs.get("repo") or [""])[0],
                    limit=int((qs.get("limit") or ["80"])[0] or 80),
                ), default=str).encode(), "application/json")
            if sub == "correlate":
                return self._send(200, json.dumps(ENGINE.correlate(
                    target=(qs.get("target") or qs.get("q") or [""])[0],
                ), default=str).encode(), "application/json")
            if sub == "graph":
                return self._send(200, json.dumps(ENGINE.dependency_graph(), default=str).encode(), "application/json")
            return self._send(404, json.dumps({"error": "Unknown intel endpoint"}).encode(), "application/json")

        if path == "/static/pygments.css":
            return self._send(200, build_pygments_css(), "text/css; charset=utf-8", cache="public, max-age=3600")

        if path.startswith("/static/"):
            fn = os.path.basename(path)
            for fp in (DIST_DIR / fn, STATIC_DIR / fn):
                if fp.is_file():
                    ct = mimetypes.guess_type(fn)[0] or "application/octet-stream"
                    return self._send(200, fp.read_bytes(), ct, cache="public, max-age=300")
            return self._send(404, b"Not found", "text/plain")

        if path in ("/favicon.svg", "/favicon.ico"):
            fp = STATIC_DIR / "repo.svg"
            return self._send(200, fp.read_bytes(), "image/svg+xml", cache="public, max-age=3600")

        if path.startswith("/icons/"):
            fn = os.path.basename(path)
            for d in ICONS_DIRS:
                fp = d / fn
                if fp.is_file():
                    ct = "image/svg+xml" if fn.endswith(".svg") else (mimetypes.guess_type(fn)[0] or "image/png")
                    return self._send(200, fp.read_bytes(), ct, cache="public, max-age=3600")
            return self._send(200, (STATIC_DIR / "repo.svg").read_bytes(), "image/svg+xml", cache="public, max-age=3600")

        if path.startswith("/avatars/"):
            ident = path[len("/avatars/"):]
            af = resolve_avatar_file(ident)
            if af:
                ct = mimetypes.guess_type(str(af))[0] or "image/jpeg"
                return self._send(200, af.read_bytes(), ct, cache="public, max-age=3600")
            return self._send(404, b"", "text/plain")

        if path == "/sync":
            _run(["/usr/local/bin/firm-repo-sync"], timeout=25)
            with _CACHE_LOCK:
                _GH_CACHE.clear()
                _HEALTH_CACHE["ts"] = 0.0
                _TREE_CACHE.clear()
                _SUMMARY_CACHE.clear()
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/":
            return self._send(200, render_home(user))

        if path == "/services":
            return self._send(200, render_services_matrix(user))

        if path == "/actions":
            return self._send(200, render_actions_page(
                user,
                repo_filter=(qs.get("repo") or [""])[0],
                status_filter=(qs.get("status") or [""])[0],
                q=(qs.get("q") or [""])[0],
                flash_msg=(qs.get("msg") or [""])[0],
            ))

        if path.startswith("/actions/"):
            raw_id = path[len("/actions/"):].strip("/").split("/")[0]
            if raw_id.isdigit():
                return self._send(200, render_action_run_detail(int(raw_id), user, flash_msg=(qs.get("msg") or [""])[0]))

        if path == "/activity":
            return self._send(200, render_global_activity(user))

        if path == "/search":
            return self._send(200, render_search((qs.get("q") or [""])[0], user, mode=(qs.get("mode") or ["search"])[0]))

        if path == "/uplink":
            return self._send(200, render_uplink_list(user))

        if path.startswith("/uplink/"):
            parts = path[len("/uplink/"):].strip("/").split("/")
            if len(parts) >= 2:
                owner, rname = parts[0], parts[1]
                if len(parts) >= 4 and parts[2] in ("tree", "blob"):
                    return self._send(200, render_uplink_repo(owner, rname, "/".join(parts[3:]), parts[2] == "blob", user))
                return self._send(200, render_uplink_repo(owner, rname, "", False, user))

        if path.startswith("/repo/"):
            parts = path[len("/repo/"):].strip("/").split("/")
            rid = parts[0] if parts else ""
            rcfg = REPO_MAP.get(rid)
            if not rcfg:
                return self._send(404, page_shell("Repo Not Found", "repos", user, "<div class='gh-container'><div class='gh-box' style='padding:20px;'>Unknown repository.</div></div>"))
            if len(parts) == 1:
                return self._send(200, render_repo_tree(rcfg, "", "", user))
            action = parts[1]
            if action == "tree":
                ref = parts[2] if len(parts) > 2 else ""
                rel_p = "/".join(parts[3:]) if len(parts) > 3 else ""
                return self._send(200, render_repo_tree(rcfg, ref, rel_p, user))
            if action in ("blob", "blame"):
                ref = parts[2] if len(parts) > 2 else "HEAD"
                rel_p = "/".join(parts[3:]) if len(parts) > 3 else ""
                return self._send(200, render_repo_blob(rcfg, ref, rel_p, action, user, qs))
            if action == "raw":
                ref = parts[2] if len(parts) > 2 else "HEAD"
                rel_p = "/".join(parts[3:]) if len(parts) > 3 else ""
                raw_b = read_blob(rcfg["path"], ref, rel_p)
                if raw_b is None:
                    return self._send(404, b"Not found", "text/plain")
                ct = "image/svg+xml" if rel_p.endswith(".svg") else (mimetypes.guess_type(rel_p)[0] or "text/plain; charset=utf-8")
                if ct.startswith("text/") or ct in ("application/javascript", "application/json"):
                    ct = f"{ct}; charset=utf-8" if "charset" not in ct else ct
                return self._send(200, raw_b, ct)
            if action == "commits":
                ref = parts[2] if len(parts) > 2 else ""
                return self._send(200, render_commits_list(rcfg, ref, (qs.get("path") or [""])[0], user))
            if action == "commit" and len(parts) > 2:
                return self._send(200, render_commit_diff(rcfg, parts[2], user))
            if action == "contributors":
                return self._send(200, render_contributors(rcfg, user))
            if action == "actions":
                return self._send(200, render_actions_page(
                    user,
                    repo_filter=rcfg["id"],
                    status_filter=(qs.get("status") or [""])[0],
                    q=(qs.get("q") or [""])[0],
                    rcfg=rcfg,
                    flash_msg=(qs.get("msg") or [""])[0],
                ))
            if action == "live":
                return self._send(200, render_repo_live(rcfg, user))
            if action == "settings":
                return self._send(200, render_repo_settings_page(rcfg, user))
            if action == "edit":
                ref = parts[2] if len(parts) > 2 else "HEAD"
                rel_p = "/".join(parts[3:]) if len(parts) > 3 else ""
                return self._send(200, render_editor_page(rcfg, ref, rel_p, "edit", user))
            if action == "new":
                ref = parts[2] if len(parts) > 2 else "HEAD"
                rel_p = "/".join(parts[3:]) if len(parts) > 3 else ""
                return self._send(200, render_editor_page(rcfg, ref, rel_p, "new", user))

        return self._send(404, page_shell("404", "repos", user, "<div class='gh-container'><div class='gh-box' style='padding:20px;'>Page not found.</div></div>"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        msg = ""
        target = "/actions"

        if path.startswith("/api/repo/") and (path.endswith("/preview") or path.endswith("/commit") or path.endswith("/settings")):
            user = self._current_user()
            rparts = path[len("/api/repo/"):].strip("/").split("/")
            if len(rparts) != 2:
                return self._send(404, json.dumps({"ok": False, "error": "Invalid route"}).encode(), "application/json")
            rcfg = REPO_MAP.get(rparts[0])
            if not rcfg:
                return self._send(404, json.dumps({"ok": False, "error": "Unknown repository"}).encode(), "application/json")
            clen = int(self.headers.get("Content-Length") or 0)
            if clen > 2 * 1024 * 1024:
                return self._send(413, json.dumps({"ok": False, "error": "Payload too large"}).encode(), "application/json")
            try:
                body_j = json.loads((self.rfile.read(clen) if clen > 0 else b"{}").decode("utf-8"))
            except Exception:
                return self._send(400, json.dumps({"ok": False, "error": "Invalid JSON"}).encode(), "application/json")
            if rparts[1] == "settings":
                st_out = update_repo_settings(rcfg, body_j)
                return self._send(200, json.dumps({"ok": True, "settings": st_out}).encode(), "application/json")
            if rparts[1] == "preview":
                return self._send(200, json.dumps(preview_edit(rcfg, body_j)).encode(), "application/json")
            code, resp_j = commit_edit(rcfg, body_j, user)
            return self._send(code, json.dumps(resp_j).encode(), "application/json")

        if path == "/api/intel/graphify/rebuild":
            req_gf = urllib.request.Request("http://127.0.0.1:17179/rebuild", method="POST", data=b"")
            try:
                with urllib.request.urlopen(req_gf, timeout=180) as r:
                    return self._send(r.status, r.read(), "application/json")
            except Exception as exc:
                return self._send(502, json.dumps({"error": str(exc)}).encode(), "application/json")

        if path == "/api/intel/chat/stream":
            user = self._current_user()
            clen = int(self.headers.get("Content-Length") or 0)
            try:
                body_j = json.loads((self.rfile.read(clen) if clen > 0 else b"{}").decode("utf-8"))
            except Exception:
                return self._send(400, json.dumps({"ok": False, "error": "Invalid JSON"}).encode(), "application/json")
            from repo_explorer.sg_chat import stream_sg_chat
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                for chunk in stream_sg_chat(body_j, user):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                try:
                    err_ev = f"event: error\ndata: {json.dumps({'ok': False, 'error': str(exc)})}\n\n".encode("utf-8")
                    self.wfile.write(err_ev)
                    self.wfile.flush()
                except Exception:
                    pass
            return

        if path == "/api/intel/chat":
            user = self._current_user()
            clen = int(self.headers.get("Content-Length") or 0)
            try:
                body_j = json.loads((self.rfile.read(clen) if clen > 0 else b"{}").decode("utf-8"))
            except Exception:
                return self._send(400, json.dumps({"ok": False, "error": "Invalid JSON"}).encode(), "application/json")
            from repo_explorer.sg_chat import run_sg_chat
            code, resp_j = run_sg_chat(body_j, user)
            return self._send(code, json.dumps(resp_j, default=str).encode(), "application/json")

        if path == "/api/intel/reindex":
            from repo_explorer.code_intel import ENGINE
            st = ENGINE.reindex(force=True)
            return self._send(200, json.dumps(st, default=str).encode(), "application/json")

        if path == "/actions/dispatch":
            msg = run_hook_dispatch()
            ref = self.headers.get("Referer", "")
            if ref and "/actions" in ref:
                rp = urllib.parse.urlparse(ref)
                target = rp.path or "/actions"
        elif path.startswith("/actions/"):
            parts = path[len("/actions/"):].strip("/").split("/")
            if len(parts) == 2 and parts[0].isdigit():
                rid = int(parts[0])
                target = f"/actions/{rid}"
                if parts[1] == "skip":
                    msg = run_hook_skip(rid)
                elif parts[1] == "requeue":
                    msg = run_hook_requeue(rid)
                else:
                    return self._send(404, b"Unknown action", "text/plain")
            else:
                return self._send(404, b"Unknown action", "text/plain")
        else:
            return self._send(404, b"Not found", "text/plain")

        loc = f"{target}?msg={urllib.parse.quote(msg[:180])}"
        self.send_response(303)
        self.send_header("Location", loc)
        self.send_header("Content-Length", "0")
        self.end_headers()


    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path.startswith("/api/intel/chats/"):
            from repo_explorer import sg_chat_store
            user = self._current_user()
            cid = path[len("/api/intel/chats/"):].strip("/")
            ok = sg_chat_store.delete_chat(cid, user.get("user") or "rohan")
            return self._send(200 if ok else 404, json.dumps({"ok": ok}).encode(), "application/json")
        return self._send(404, json.dumps({"ok": False, "error": "Not found"}).encode(), "application/json")

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path.startswith("/api/intel/chats/"):
            from repo_explorer import sg_chat_store
            user = self._current_user()
            cid = path[len("/api/intel/chats/"):].strip("/")
            clen = int(self.headers.get("Content-Length") or 0)
            try:
                body_j = json.loads((self.rfile.read(clen) if clen > 0 else b"{}").decode("utf-8"))
            except Exception:
                return self._send(400, json.dumps({"ok": False, "error": "Invalid JSON"}).encode(), "application/json")
            ok = sg_chat_store.rename_chat(cid, user.get("user") or "rohan", str(body_j.get("title") or ""))
            return self._send(200 if ok else 404, json.dumps({"ok": ok}).encode(), "application/json")
        return self._send(404, json.dumps({"ok": False, "error": "Not found"}).encode(), "application/json")


def _warm_caches() -> None:
    try:
        from repo_explorer.git_ops import get_repo_summary
        from repo_explorer.services import probe_service_health
        from repo_explorer.views_actions import _ensure_bg_refresh
        _ensure_bg_refresh()
        from repo_explorer.code_intel import ENGINE
        ENGINE.ensure_bg_started()
        probe_service_health()
        for r in REPOS_REGISTRY:
            get_repo_summary(r)
    except Exception:
        pass


def main() -> None:
    threading.Thread(target=_warm_caches, daemon=True, name="cache-warmer").start()
    srv = ThreadingHTTPServer((HOST, PORT), RepoHandler)
    log.info("homelab-repo-explorer listening on %s:%s", HOST, PORT)
    srv.serve_forever()


if __name__ == "__main__":
    main()

