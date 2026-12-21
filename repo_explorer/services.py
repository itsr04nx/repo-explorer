"""External integrations: LLDAP user/avatar lookup, health probes, GitHub API cache."""
from __future__ import annotations

import html
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from .config import (
    AVATARS_DIR,
    GH_CONFIG_DIR,
    LLDAP_DB_PATH,
    REPOS_REGISTRY,
    _CACHE_LOCK,
    _GH_CACHE,
    _HEALTH_CACHE,
    _USER_CACHE,
    log,
)
from .git_ops import _run

def load_lldap_users() -> Dict[str, Dict[str, str]]:
    now = time.time()
    with _CACHE_LOCK:
        if _USER_CACHE["by_key"] and now - _USER_CACHE["ts"] < 120:
            return _USER_CACHE["by_key"]
    by_key: Dict[str, Dict[str, str]] = {}
    if LLDAP_DB_PATH.is_file():
        try:
            conn = sqlite3.connect(f"file:{LLDAP_DB_PATH}?mode=ro", uri=True, timeout=2.0)
            for uid, email, disp in conn.execute("SELECT user_id, email, display_name FROM users"):
                info = {"user_id": uid, "email": email or "", "display_name": (disp or uid).strip()}
                by_key[uid.lower()] = info
                if email:
                    by_key[email.lower()] = info
            conn.close()
        except Exception as e:
            log.warning("LLDAP lookup error: %s", e)
    with _CACHE_LOCK:
        _USER_CACHE["ts"] = now
        _USER_CACHE["by_key"] = by_key
    return by_key


def resolve_avatar_file(ident: str) -> Optional[Path]:
    if not ident or not AVATARS_DIR.is_dir():
        return None
    clean = ident.strip().lower()
    for c in (clean, clean.split("@")[0]):
        for ext in ("", ".jpg", ".jpeg", ".png", ".webp"):
            p = AVATARS_DIR / f"{c}{ext}"
            if p.is_file():
                return p
    return None


def render_avatar(name: str, email: str = "", size: int = 20) -> str:
    users = load_lldap_users()
    match = users.get((email or "").lower()) or users.get((name or "").lower())
    uid = match["user_id"] if match else name.strip().lower()
    disp = match["display_name"] if match else (name or "?")
    if resolve_avatar_file(uid) or resolve_avatar_file(email):
        q = urllib.parse.quote(uid or email)
        return f'<img class="gh-avatar" style="width:{size}px;height:{size}px;" src="/avatars/{q}" alt="{html.escape(disp)}">'
    initials = "".join(p[0].upper() for p in disp.split()[:2]) or "?"
    return f'<span class="gh-avatar" style="width:{size}px;height:{size}px;font-size:{max(9, size//2)}px;">{html.escape(initials[:2])}</span>'


def probe_service_health(force: bool = False) -> Dict[str, Dict[str, Any]]:
    now = time.time()
    with _CACHE_LOCK:
        if not force and _HEALTH_CACHE["data"] and now - _HEALTH_CACHE["ts"] < 25:
            return _HEALTH_CACHE["data"]

    seen_urls: Dict[str, Dict[str, Any]] = {}

    def check_url(u: str) -> Dict[str, Any]:
        if u in seen_urls:
            return seen_urls[u]
        t0 = time.monotonic()
        try:
            req = urllib.request.Request(u, method="GET")
            with urllib.request.urlopen(req, timeout=5.5) as resp:
                code = resp.getcode()
                ms = int((time.monotonic() - t0) * 1000)
                out = {"ok": 200 <= code < 400, "code": code, "ms": ms}
        except urllib.error.HTTPError as he:
            ms = int((time.monotonic() - t0) * 1000)
            out = {"ok": he.code in (200, 301, 302, 401, 403), "code": he.code, "ms": ms}
        except Exception as e:
            ms = int((time.monotonic() - t0) * 1000)
            out = {"ok": False, "code": 0, "ms": ms, "error": str(e)}
        seen_urls[u] = out
        return out

    threads = []
    for u in sorted({r["health_url"] for r in REPOS_REGISTRY if r.get("health_url")}):
        t = threading.Thread(target=check_url, args=(u,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join(timeout=6.5)

    results = {r["id"]: seen_urls.get(r.get("health_url", ""), {"ok": False, "code": 0, "ms": 0}) for r in REPOS_REGISTRY}
    with _CACHE_LOCK:
        _HEALTH_CACHE["ts"] = time.time()
        _HEALTH_CACHE["data"] = results
    return results


def gh_api_cached(endpoint: str, ttl: int = 300, force: bool = False) -> Any:
    now = time.time()
    with _CACHE_LOCK:
        entry = _GH_CACHE.get(endpoint)
        if not force and entry and now - entry["ts"] < ttl:
            return entry["data"]
    res = _run(["gh", "api", endpoint], timeout=12, env={"GH_CONFIG_DIR": GH_CONFIG_DIR})
    if res.returncode != 0:
        log.warning("gh api %s failed: %s", endpoint, res.stderr.strip())
        return entry["data"] if entry else None
    try:
        data = json.loads(res.stdout)
    except Exception:
        return None
    with _CACHE_LOCK:
        _GH_CACHE[endpoint] = {"ts": now, "data": data}
    return data


