"""External integrations: LLDAP user/avatar lookup, health probes, GitHub API cache."""
from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    AVATARS_DIR,
    GH_CONFIG_DIR,
    KUMA_DB_PATH,
    LLDAP_DB_PATH,
    REPOS_REGISTRY,
    _CACHE_LOCK,
    _GH_CACHE,
    _HEALTH_CACHE,
    _KUMA_CACHE,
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


def load_kuma_monitors(force: bool = False) -> Dict[int, Dict[str, Any]]:
    """Load Uptime Kuma monitor URLs + latest heartbeat status directly from kuma.db (read-only)."""
    now = time.time()
    with _CACHE_LOCK:
        if not force and _KUMA_CACHE["by_id"] and now - _KUMA_CACHE["ts"] < 15:
            return _KUMA_CACHE["by_id"]

    by_id: Dict[int, Dict[str, Any]] = {}
    if KUMA_DB_PATH.is_file():
        try:
            conn = sqlite3.connect(f"file:{KUMA_DB_PATH}?mode=ro", uri=True, timeout=2.0)
            cur = conn.cursor()
            rows = cur.execute("SELECT id, name, type, url, hostname, port, active FROM monitor").fetchall()
            for mid, name, mtype, url, host, port, active in rows:
                hb = cur.execute(
                    "SELECT status, ping, time, msg FROM heartbeat WHERE monitor_id=? ORDER BY id DESC LIMIT 1",
                    (mid,),
                ).fetchone()
                hb_status = int(hb[0]) if hb and hb[0] is not None else None
                hb_ping = int(hb[1]) if hb and hb[1] is not None else 0
                hb_time = str(hb[2] or "") if hb else ""
                hb_msg = str(hb[3] or "") if hb else ""
                m_code = re.search(r"\b([1-5]\d{2})\b", hb_msg)
                code = int(m_code.group(1)) if m_code else (200 if hb_status == 1 else 0)
                clean_url = (url or "").strip()
                if clean_url == "https://":
                    clean_url = ""
                by_id[int(mid)] = {
                    "id": int(mid),
                    "name": name or f"Monitor #{mid}",
                    "type": mtype or "http",
                    "url": clean_url,
                    "hostname": host or "",
                    "port": port,
                    "active": bool(active),
                    "hb_status": hb_status,
                    "hb_ok": hb_status == 1,
                    "hb_code": code,
                    "hb_ms": hb_ping,
                    "hb_time": hb_time,
                    "hb_msg": hb_msg,
                }
            conn.close()
        except Exception as e:
            log.warning("Uptime Kuma DB lookup error: %s", e)

    with _CACHE_LOCK:
        _KUMA_CACHE["ts"] = now
        _KUMA_CACHE["by_id"] = by_id
    return by_id


def derive_live_url(kuma_url: str) -> str:
    """Derive user-facing app URL from an Uptime Kuma monitor URL."""
    if not kuma_url:
        return ""
    u = kuma_url.strip()
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return u
    path = parsed.path or "/"
    if path.rstrip("/") in ("/api/health", "/health"):
        return f"{parsed.scheme}://{parsed.netloc}/"
    return u


def resolve_repo_endpoints(repo_cfg: Dict[str, Any], monitors: Optional[Dict[int, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Resolve live_url, health_url, and extra_urls from Uptime Kuma monitors."""
    mons = monitors if monitors is not None else load_kuma_monitors()
    kid = repo_cfg.get("kuma_monitor_id")
    lkid = repo_cfg.get("live_kuma_id")
    mon = mons.get(int(kid)) if kid is not None else None
    live_mon = mons.get(int(lkid)) if lkid is not None else mon

    health_url = (mon or {}).get("url") or repo_cfg.get("health_url", "")
    live_url = repo_cfg.get("live_url") or (derive_live_url(live_mon["url"]) if live_mon and live_mon.get("url") else "")
    extra_urls: List[Tuple[str, str]] = []
    for lbl, eid in repo_cfg.get("extra_kuma_ids", []):
        emon = mons.get(int(eid))
        if emon and emon.get("url"):
            extra_urls.append((lbl, derive_live_url(emon["url"])))
    if not extra_urls and repo_cfg.get("extra_urls"):
        extra_urls = list(repo_cfg["extra_urls"])

    return {
        "kuma_monitor_id": kid,
        "kuma_monitor_name": (mon or {}).get("name", ""),
        "health_url": health_url,
        "live_url": live_url,
        "extra_urls": extra_urls,
    }


def probe_service_health(force: bool = False) -> Dict[str, Dict[str, Any]]:
    """Inherit live health status from Uptime Kuma heartbeats; fall back to HTTP probe only if missing."""
    now = time.time()
    with _CACHE_LOCK:
        if not force and _HEALTH_CACHE["data"] and now - _HEALTH_CACHE["ts"] < 15:
            return _HEALTH_CACHE["data"]

    monitors = load_kuma_monitors(force=force)
    results: Dict[str, Dict[str, Any]] = {}
    fallback_urls: List[Tuple[str, str]] = []

    for r in REPOS_REGISTRY:
        rid = r["id"]
        ep = resolve_repo_endpoints(r, monitors)
        kid = ep["kuma_monitor_id"]
        mon = monitors.get(int(kid)) if kid is not None else None
        if mon and mon.get("hb_status") is not None:
            results[rid] = {
                "ok": bool(mon["hb_ok"]),
                "code": int(mon["hb_code"]),
                "ms": int(mon["hb_ms"]),
                "source": "uptime-kuma",
                "kuma_id": mon["id"],
                "kuma_name": mon["name"],
                "health_url": ep["health_url"],
                "checked_at": mon["hb_time"],
                "msg": mon["hb_msg"],
            }
        elif ep["health_url"]:
            host = urllib.parse.urlparse(ep["health_url"]).hostname or ""
            # Only probe directly from host when hostname is routable (skip docker-only bare names).
            if "." in host or host in ("localhost", "127.0.0.1"):
                fallback_urls.append((rid, ep["health_url"]))
            else:
                results[rid] = {
                    "ok": False,
                    "code": 0,
                    "ms": 0,
                    "source": "uptime-kuma-missing",
                    "kuma_id": kid,
                    "health_url": ep["health_url"],
                }
        else:
            results[rid] = {"ok": False, "code": 0, "ms": 0, "source": "unmapped", "health_url": ""}

    if fallback_urls:
        seen_urls: Dict[str, Dict[str, Any]] = {}

        def check_url(u: str) -> Dict[str, Any]:
            if u in seen_urls:
                return seen_urls[u]
            t0 = time.monotonic()
            try:
                req = urllib.request.Request(u, method="GET")
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    code = resp.getcode()
                    ms = int((time.monotonic() - t0) * 1000)
                    out = {"ok": 200 <= code < 400, "code": code, "ms": ms, "source": "direct-probe", "health_url": u}
            except urllib.error.HTTPError as he:
                ms = int((time.monotonic() - t0) * 1000)
                out = {"ok": he.code in (200, 301, 302, 401, 403), "code": he.code, "ms": ms, "source": "direct-probe", "health_url": u}
            except Exception as e:
                ms = int((time.monotonic() - t0) * 1000)
                out = {"ok": False, "code": 0, "ms": ms, "source": "direct-probe", "health_url": u, "error": str(e)}
            seen_urls[u] = out
            return out

        threads = []
        for u in sorted({u for _, u in fallback_urls}):
            t = threading.Thread(target=check_url, args=(u,), daemon=True)
            t.start()
            threads.append(t)
        for t in threads:
            t.join(timeout=5.0)
        for rid, u in fallback_urls:
            results[rid] = seen_urls.get(u, {"ok": False, "code": 0, "ms": 0, "source": "direct-probe", "health_url": u})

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


