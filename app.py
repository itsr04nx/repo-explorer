#!/usr/bin/env python3
"""homelab-repo-explorer: Lightweight GitHub-style code, history, and live service portal.

Runs on a1 at 0.0.0.0:17178 behind Authelia SSO (repo.rohan.run.place).
"""

from __future__ import annotations

import base64
import copy
import datetime
import functools
import html
import json
import logging
import mimetypes
import os
import re
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name, get_lexer_for_filename, guess_lexer
from pygments.util import ClassNotFound

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("homelab-repo-explorer")

HOST = os.getenv("REPO_EXPLORER_BIND", "0.0.0.0")
PORT = int(os.getenv("REPO_EXPLORER_PORT", "17178"))
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ICONS_DIRS = [
    STATIC_DIR,
    Path("/home/ubuntu/Workspace/authelia/nginx/portal/icons"),
    Path("/home/ubuntu/Workspace/run-ui"),
    Path("/home/ubuntu/Workspace/incident-viewer/static"),
    Path("/home/ubuntu/Workspace/myai/static"),
]
AVATARS_DIR = Path("/home/ubuntu/Workspace/authelia/nginx/avatars")
LLDAP_DB_PATH = Path("/home/ubuntu/Workspace/authelia/data/lldap/users.db")
GH_CONFIG_DIR = os.getenv("GH_CONFIG_DIR", "/home/ubuntu/.config/gh")

LANG_COLORS: Dict[str, str] = {
    "Python": "#3572A5",
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "SCSS": "#c6538c",
    "Shell": "#89e051",
    "Markdown": "#083fa1",
    "YAML": "#cb171e",
    "Dockerfile": "#384d54",
    "Nginx": "#009639",
    "JSON": "#292929",
    "SQL": "#e38c00",
    "SVG": "#ff9900",
    "Other": "#8b949e",
}

EXT_LANG: Dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sh": "Shell",
    ".bash": "Shell",
    ".md": "Markdown",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".conf": "Nginx",
    ".json": "JSON",
    ".sql": "SQL",
    ".svg": "SVG",
}

REPOS_REGISTRY: List[Dict[str, Any]] = [
    {
        "id": "a1-brain",
        "name": "a1-brain (Firm Memory & Docs)",
        "category": "Docs & Memory",
        "node": "a1 + GitHub",
        "path": "/home/ubuntu/Memory",
        "icon": "internal.svg",
        "live_url": "https://goto.rohan.run.place/docs",
        "live_label": "Firm Docs Portal",
        "health_url": "http://172.30.0.4:8080/api/health",
        "runtime": "Git + browser-gateway /docs (117+ modular docs)",
        "github_uplink": "itsr04nx/a1-brain",
        "description": "Central infrastructure knowledge base, incident RCAs, AI agent domain runbooks, and DR playbooks synced with GitHub uplink.",
    },
    {
        "id": "browser-gateway",
        "name": "browser-gateway (MyApps / Gotos / Docs)",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/browser/gateway",
        "icon": "browser.svg",
        "live_url": "https://myapps.rohan.run.place/",
        "live_label": "MyApps & Browser",
        "health_url": "http://172.30.0.4:8080/api/health",
        "runtime": "Docker (browser-gateway :8080) · FastAPI",
        "extra_urls": [
            ("Cloud Browser", "https://browser.rohan.run.place/"),
            ("DNS & Gotos", "https://goto.rohan.run.place/gotos"),
            ("Internal Hub", "https://internal.rohan.run.place/"),
        ],
        "description": "Core SSO session orchestrator, Selkies workspace manager, dynamic Gotos DNS resolver, /whoami inspector, offboarding console, and Firm Docs viewer.",
    },
    {
        "id": "ai-gateway",
        "name": "firm-ai-gateway",
        "category": "AI & Agents",
        "node": "micro-1 (mirrored)",
        "path": "/var/lib/firm-repo-mirrors/ai-gateway",
        "icon": "ai-gateway.svg",
        "live_url": "https://ai.rohan.run.place/",
        "live_label": "Firm AI Gateway",
        "health_url": "http://100.100.224.19:4000/health",
        "runtime": "Docker (micro-1:4000) · FastAPI · OpenAI /v1 + MCP",
        "description": "Unified OpenAI-compatible AI router, multi-provider free-tier failover, Parallel Search MCP + DeepSeek web_search rollover, and virtual API key telemetry.",
    },
    {
        "id": "myai",
        "name": "firm-myai (Copilot)",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/myai",
        "icon": "myai.svg",
        "live_url": "https://myai.rohan.run.place/",
        "live_label": "MyAI Copilot",
        "health_url": "http://127.0.0.1:17177/api/health",
        "runtime": "systemd (homelab-myai :17177) · Python",
        "description": "SSO/LDAP-scoped firm AI Copilot integrating Inbox, Workspace files, Paperclip tasks, Scheduled Jobs, and AI Gateway streaming chat.",
    },
    {
        "id": "db-explorer",
        "name": "firm-db-explorer",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/db-explorer",
        "icon": "db.svg",
        "live_url": "https://db.rohan.run.place/",
        "live_label": "Firm DB Explorer",
        "health_url": "http://127.0.0.1:17174/api/health",
        "runtime": "systemd (homelab-db-explorer :17174) · Python",
        "description": "Multi-node autodiscovered SQLite/Postgres/Redis schema inspector, query console, backup browser, and DBA control plane.",
    },
    {
        "id": "incident-viewer",
        "name": "firm-incident-viewer",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/incident-viewer",
        "icon": "incidents.svg",
        "live_url": "https://incidents.rohan.run.place/",
        "live_label": "Incident Viewer",
        "health_url": "http://127.0.0.1:17176/api/health",
        "runtime": "systemd (homelab-incident-viewer :17176) · Python",
        "description": "Structured incident archive, LLDAP responder directory, Paperclip correlation, and homelab-alert-ingest explorer.",
    },
    {
        "id": "jobs",
        "name": "firm-jobs (Scheduler & Audit)",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/jobs",
        "icon": "jobs.svg",
        "live_url": "https://jobs.rohan.run.place/",
        "live_label": "Scheduled Jobs",
        "health_url": "http://127.0.0.1:17172/api/health",
        "runtime": "systemd (homelab-jobs :17172) · Python",
        "description": "Unified control plane, live audit timeline, and manual trigger runner for host systemd timers, cron jobs, and container loops.",
    },
    {
        "id": "run-ui",
        "name": "run-ui (Design System)",
        "category": "Dynamic Pages & UI",
        "node": "a1 + GitHub",
        "path": "/home/ubuntu/Workspace/run-ui",
        "icon": "favicon.svg",
        "live_url": "https://ui.rohan.run.place/",
        "live_label": "RunUI Component Gallery",
        "health_url": "http://172.30.0.2/favicon.svg",
        "runtime": "Nginx Static CDN (ui.rohan.run.place)",
        "github_uplink": "r04nx/run-ui",
        "description": "Enterprise design tokens, CSS components, JS utilities, and canonical agent UI specification powering all *.rohan.run.place webapps.",
    },
    {
        "id": "authelia-sso-portal",
        "name": "authelia-sso-portal & nginx",
        "category": "Dynamic Pages & UI",
        "node": "a1 (mirrored)",
        "path": "/var/lib/firm-repo-mirrors/authelia-sso-portal",
        "icon": "lldap.svg",
        "live_url": "https://auth.rohan.run.place/",
        "live_label": "SSO App Portal",
        "health_url": "http://172.30.0.5:9091/api/health",
        "runtime": "Nginx + Authelia + LLDAP Bridge (:17171)",
        "description": "Dynamic Authelia launcher portal (portal.js/portal.css), RBAC-filtered app grid, custom error pages, and Nginx forward-auth reverse proxy config.",
    },
    {
        "id": "agent-driver",
        "name": "browser-agent-driver",
        "category": "AI & Agents",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/browser/agent-driver",
        "icon": "myapps.svg",
        "live_url": "https://browser.rohan.run.place/",
        "live_label": "Browser Driver",
        "health_url": "http://172.30.0.4:8080/api/health",
        "runtime": "Python Playwright + Selkies Sidecar Tools",
        "description": "Browser automation CLI tools, Playwright controllers, and runbooks deployed into isolated user/agent browser sessions.",
    },
    {
        "id": "homelab-dns-utils",
        "name": "homelab-dns-and-tls-utils",
        "category": "Infra & Automation",
        "node": "a1 (mirrored)",
        "path": "/var/lib/firm-repo-mirrors/homelab-dns-utils",
        "icon": "goto.svg",
        "live_url": "https://goto.rohan.run.place/gotos",
        "live_label": "DNS & TLS Hooks",
        "health_url": "http://172.30.0.4:8080/api/health",
        "runtime": "Python CLI + Certbot DNSExit Hooks",
        "description": "DNSExit dynamic record updater and Let's Encrypt wildcard certificate (*.rohan.run.place) renewal/deployment scripts.",
    },
    {
        "id": "firm-config-history",
        "name": "firm-config-history (Host Audit)",
        "category": "Infra & Automation",
        "node": "a1",
        "path": "/var/lib/firm-config-history",
        "icon": "cockpit.svg",
        "live_url": "https://jobs.rohan.run.place/",
        "live_label": "Snapshot Audit",
        "health_url": "http://127.0.0.1:17172/api/health",
        "runtime": "systemd timer (10m) · Secret-redacted mirror",
        "description": "Automated 10-minute git audit of Nginx, Authelia RBAC, Docker Compose files, systemd units, and /usr/local/bin/firm-* CLI scripts.",
    },
    {
        "id": "repo-explorer",
        "name": "homelab-repo-explorer",
        "category": "Dynamic Pages & UI",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/repo-explorer",
        "icon": "repo.svg",
        "live_url": "https://repo.rohan.run.place/",
        "live_label": "Repo Explorer (Live)",
        "health_url": f"http://127.0.0.1:{PORT}/api/health",
        "runtime": f"systemd (homelab-repo-explorer :{PORT}) · Python + Pygments",
        "description": "Lightweight GitHub-style code browser, commit history & blame viewer, GitHub uplink tracker, and live production dashboard.",
    },
]

REPO_MAP = {r["id"]: r for r in REPOS_REGISTRY}

# Caches
_HEALTH_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}
_GH_CACHE: Dict[str, Any] = {}
_TREE_CACHE: Dict[str, Any] = {}
_SUMMARY_CACHE: Dict[str, Any] = {}
_SUMMARY_TTL = float(os.environ.get("REPO_EXPLORER_SUMMARY_TTL", "20"))
_USER_CACHE: Dict[str, Any] = {"ts": 0.0, "by_key": {}}
_CACHE_LOCK = threading.Lock()


def _run(cmd: List[str], cwd: Optional[str] = None, timeout: int = 12, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=merged_env)


def git(repo_path: str, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    cmd = ["git", "-c", f"safe.directory={repo_path}", "-C", repo_path, *args]
    res = _run(cmd, timeout=15)
    if check and res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"git {' '.join(args)} failed")
    return res


def rel_time(ts_epoch: Optional[int]) -> str:
    if not ts_epoch:
        return "unknown"
    diff = max(0, int(time.time()) - int(ts_epoch))
    if diff < 60:
        return "just now"
    if diff < 3600:
        return f"{diff // 60}m ago"
    if diff < 86400:
        return f"{diff // 3600}h ago"
    if diff < 86400 * 30:
        return f"{diff // 86400}d ago"
    dt = datetime.datetime.fromtimestamp(int(ts_epoch), datetime.timezone.utc)
    return dt.strftime("%b %d, %Y")


def parse_iso_rel(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return rel_time(int(dt.timestamp()))
    except Exception:
        return iso_str[:10]


def format_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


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
            with urllib.request.urlopen(req, timeout=2.5) as resp:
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
        t.join(timeout=3.5)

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


def get_repo_summary(repo_cfg: Dict[str, Any], force: bool = False) -> Dict[str, Any]:
    """Cached repo summary.

    A summary runs 5-8 git subprocesses. The home page builds one per repo,
    so a short TTL cache removes most of the first-load cost.
    """
    key = f"{repo_cfg.get('id')}:{repo_cfg.get('path')}"
    now = time.time()
    if not force:
        with _CACHE_LOCK:
            entry = _SUMMARY_CACHE.get(key)
        if entry and now - entry["ts"] < _SUMMARY_TTL:
            return copy.deepcopy(entry["data"])
    data = _build_repo_summary(repo_cfg)
    with _CACHE_LOCK:
        _SUMMARY_CACHE[key] = {"ts": now, "data": copy.deepcopy(data)}
    return data


def _build_repo_summary(repo_cfg: Dict[str, Any]) -> Dict[str, Any]:
    path = repo_cfg["path"]
    exists = os.path.isdir(os.path.join(path, ".git"))
    info: Dict[str, Any] = {
        **repo_cfg,
        "exists": exists,
        "branch": "main",
        "head_sha": "",
        "short_sha": "—",
        "commit_count": 0,
        "last_msg": "No commits yet",
        "last_author": "—",
        "last_email": "",
        "last_ts": 0,
        "dirty_count": 0,
        "languages": [],
        "file_count": 0,
        "version_str": "uninitialized",
        "uplink_meta": None,
        "ahead_behind": None,
    }
    if not exists:
        return info

    br = git(path, "rev-parse", "--abbrev-ref", "HEAD")
    info["branch"] = br.stdout.strip() or "main"

    lg = git(path, "log", "-n", "1", "--format=%H%x1f%h%x1f%an%x1f%ae%x1f%at%x1f%s")
    if lg.returncode == 0 and lg.stdout.strip():
        parts = lg.stdout.strip().split("\x1f")
        if len(parts) >= 6:
            info["head_sha"], info["short_sha"], info["last_author"], info["last_email"], ts_s, info["last_msg"] = parts[:6]
            info["last_ts"] = int(ts_s or 0)

    cnt = git(path, "rev-list", "--count", "HEAD")
    if cnt.returncode == 0 and cnt.stdout.strip().isdigit():
        info["commit_count"] = int(cnt.stdout.strip())

    tag = git(path, "describe", "--tags", "--exact-match", "HEAD")
    tag_str = tag.stdout.strip() if tag.returncode == 0 else ""
    info["version_str"] = f"{tag_str} · {info['short_sha']}" if tag_str else f"rev {info['commit_count']} · {info['short_sha']}"

    st = git(path, "status", "--porcelain")
    if st.returncode == 0:
        info["dirty_count"] = len([ln for ln in st.stdout.splitlines() if ln.strip()])

    cache_key = f"langs:{repo_cfg['id']}:{info['head_sha']}"
    with _CACHE_LOCK:
        cached_langs = _TREE_CACHE.get(cache_key)
    if cached_langs:
        info["languages"], info["file_count"] = cached_langs
    else:
        files_res = git(path, "ls-files")
        counts: Dict[str, int] = {}
        f_list = [f for f in files_res.stdout.splitlines() if f.strip()]
        for fn in f_list:
            base = os.path.basename(fn)
            if base == "Dockerfile" or base.startswith("Dockerfile."):
                lang = "Dockerfile"
            else:
                _, ext = os.path.splitext(base.lower())
                lang = EXT_LANG.get(ext, "Other")
            counts[lang] = counts.get(lang, 0) + 1
        total = max(sum(counts.values()), 1)
        langs = sorted(
            [{"name": k, "count": v, "pct": round(v * 100.0 / total, 1), "color": LANG_COLORS.get(k, "#8b949e")} for k, v in counts.items()],
            key=lambda x: (-x["count"], x["name"]),
        )
        with _CACHE_LOCK:
            _TREE_CACHE[cache_key] = (langs, len(f_list))
        info["languages"] = langs
        info["file_count"] = len(f_list)

    if repo_cfg.get("github_uplink"):
        slug = repo_cfg["github_uplink"]
        meta = gh_api_cached(f"repos/{slug}", ttl=300)
        if isinstance(meta, dict):
            info["uplink_meta"] = meta
        ab = git(path, "rev-list", "--left-right", "--count", f"HEAD...origin/{info['branch']}")
        if ab.returncode != 0:
            ab = git(path, "rev-list", "--left-right", "--count", "HEAD...origin/main")
        if ab.returncode == 0 and ab.stdout.strip():
            cols = ab.stdout.strip().split()
            if len(cols) == 2:
                info["ahead_behind"] = (int(cols[0]), int(cols[1]))

    return info


def get_refs(path: str) -> List[str]:
    refs = ["WORKING"]
    br = git(path, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/tags")
    if br.returncode == 0:
        for line in br.stdout.splitlines():
            s = line.strip()
            if s and s not in refs:
                refs.append(s)
    return refs


def get_tree_entries(repo_path: str, ref: str, rel_path: str) -> List[Dict[str, Any]]:
    rel_clean = rel_path.strip("/")
    entries: List[Dict[str, Any]] = []

    if ref == "WORKING":
        target = Path(repo_path) / rel_clean if rel_clean else Path(repo_path)
        if not target.is_dir():
            return []
        tracked = set(git(repo_path, "ls-files").stdout.splitlines())
        untracked = set(git(repo_path, "ls-files", "--others", "--exclude-standard").stdout.splitlines())
        allowed = tracked | untracked
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.name == ".git":
                continue
            item_rel = str(item.relative_to(repo_path))
            if item.is_dir():
                if not any(f == item_rel or f.startswith(item_rel + "/") for f in allowed):
                    continue
                entries.append({"type": "tree", "name": item.name, "path": item_rel, "size": 0})
            else:
                if item_rel not in allowed:
                    continue
                entries.append({"type": "blob", "name": item.name, "path": item_rel, "size": item.stat().st_size})
        hist_ref = "HEAD"
    else:
        spec = f"{ref}:{rel_clean}" if rel_clean else ref
        res = git(repo_path, "ls-tree", "-l", spec)
        if res.returncode != 0:
            return []
        for line in res.stdout.splitlines():
            meta, _, name = line.partition("\t")
            parts = meta.split()
            if len(parts) < 4:
                continue
            typ = parts[1]
            size = int(parts[3]) if parts[3].isdigit() else 0
            item_rel = f"{rel_clean}/{name}" if rel_clean else name
            entries.append({"type": typ, "name": name, "path": item_rel, "size": size})
        entries.sort(key=lambda e: (e["type"] != "tree", e["name"].lower()))
        hist_ref = ref

    head_sha = git(repo_path, "rev-parse", hist_ref).stdout.strip()
    ck = f"treehist:{repo_path}:{head_sha}:{rel_clean}"
    with _CACHE_LOCK:
        last_map = _TREE_CACHE.get(ck)
    if last_map is None:
        last_map = {}
        wanted = {e["name"] for e in entries}
        prefix = (rel_clean + "/") if rel_clean else ""
        cmd = ["log", "--format=__CMT__%H%x1f%h%x1f%an%x1f%ae%x1f%at%x1f%s", "--name-only", "-n", "200", hist_ref]
        if rel_clean:
            cmd.extend(["--", rel_clean])
        lg = git(repo_path, *cmd)
        cur = None
        if lg.returncode == 0:
            for line in lg.stdout.splitlines():
                if line.startswith("__CMT__"):
                    parts = line[7:].split("\x1f")
                    if len(parts) >= 6:
                        cur = {
                            "sha": parts[0],
                            "short": parts[1],
                            "author": parts[2],
                            "email": parts[3],
                            "ts": int(parts[4] or 0),
                            "msg": parts[5],
                        }
                elif line.strip() and cur is not None:
                    fp = line.strip()
                    if prefix and not fp.startswith(prefix):
                        continue
                    sub = fp[len(prefix):]
                    child = sub.split("/", 1)[0]
                    if child in wanted and child not in last_map:
                        last_map[child] = cur
                        if len(last_map) == len(wanted):
                            break
        with _CACHE_LOCK:
            _TREE_CACHE[ck] = last_map

    for e in entries:
        e["commit"] = last_map.get(e["name"])
    return entries


def read_blob(repo_path: str, ref: str, rel_path: str) -> Optional[bytes]:
    rel_clean = rel_path.strip("/")
    if ref == "WORKING":
        p = (Path(repo_path) / rel_clean).resolve()
        root = Path(repo_path).resolve()
        if not str(p).startswith(str(root)) or not p.is_file():
            return None
        return p.read_bytes()
    res = subprocess.run(
        ["git", "-c", f"safe.directory={repo_path}", "-C", repo_path, "show", f"{ref}:{rel_clean}"],
        capture_output=True, timeout=12,
    )
    if res.returncode != 0:
        return None
    return res.stdout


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


def page_shell(title: str, active_tab: str, user: Dict[str, str], body_html: str, core_count: int = 0, gh_count: int = 0) -> bytes:
    avatar = render_avatar(user.get("name") or user.get("user") or "rohan", user.get("email", ""), size=26)
    disp = html.escape(user.get("name") or user.get("user") or "User")
    html_doc = f"""<!doctype html>
<html lang="en" data-theme="light">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} — rohan-homelab</title>
  <link rel="icon" href="/icons/repo.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/static/style.css">
  <link rel="stylesheet" href="/static/pygments.css">
  <link rel="stylesheet" href="https://ui.rohan.run.place/run-ui-loader.css?v=20261219">
  <script src="https://ui.rohan.run.place/run-ui-loader.js?v=20261219" defer></script>
  <script src="/static/app.js"></script>
</head>
<body>
<header class="gh-header">
  <div class="gh-header-top">
    <a class="gh-logo-link" href="/">
      <img src="/icons/repo.svg" alt="Repo Explorer">
      <span>rohan-homelab</span>
      <span class="gh-org-pill">repo.rohan.run.place</span>
    </a>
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
    <a class="gh-tab {'active' if active_tab=='services' else ''}" href="/services">Live Production Apps</a>
    <a class="gh-tab {'active' if active_tab=='uplink' else ''}" href="/uplink">GitHub Uplink {f'<span class=\"gh-counter\">{gh_count}</span>' if gh_count else ''}</a>
    <a class="gh-tab {'active' if active_tab=='activity' else ''}" href="/activity">Audit &amp; History</a>
    <a class="gh-tab {'active' if active_tab=='search' else ''}" href="/search">Code Search</a>
  </nav>
</header>
{body_html}
</body>
</html>"""
    return html_doc.encode("utf-8")


def icon_file_svg() -> str:
    return '<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" style="color:var(--gh-fg-muted);flex-shrink:0"><path d="M2 1.75C2 .784 2.784 0 3.75 0h6.586c.464 0 .909.184 1.237.513l2.914 2.914c.329.328.513.773.513 1.237v9.586A1.75 1.75 0 0 1 13.25 16h-9.5A1.75 1.75 0 0 1 2 14.25Zm1.75-.25a.25.25 0 0 0-.25.25v12.5c0 .138.112.25.25.25h9.5a.25.25 0 0 0 .25-.25V6h-2.75A1.75 1.75 0 0 1 9 4.25V1.5Zm6.75.062V4.25c0 .138.112.25.25.25h2.688l-.011-.013-2.914-2.914-.013-.011Z"/></svg>'


def icon_dir_svg() -> str:
    return '<svg width="16" height="16" viewBox="0 0 16 16" fill="#54aeff" style="flex-shrink:0"><path d="M1.75 1A1.75 1.75 0 0 0 0 2.75v10.5C0 14.216.784 15 1.75 15h12.5A1.75 1.75 0 0 0 16 13.25v-8.5A1.75 1.75 0 0 0 14.25 3H7.5a.25.25 0 0 1-.2-.1l-.9-1.2C6.07 1.26 5.55 1 5 1H1.75Z"/></svg>'


def render_home(user: Dict[str, str]) -> bytes:
    health = probe_service_health()
    summaries = [get_repo_summary(r) for r in REPOS_REGISTRY]
    total_commits = sum(s["commit_count"] for s in summaries)
    total_files = sum(s["file_count"] for s in summaries)
    online_urls = {r["live_url"] for r in REPOS_REGISTRY if health.get(r["id"], {}).get("ok")}
    all_urls = {r["live_url"] for r in REPOS_REGISTRY}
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
              <img class="repo-icon-img" src="/icons/{html.escape(s['icon'])}" alt="">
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
            <img src="/icons/{html.escape(s['icon'])}" alt="" style="width:32px;height:32px;object-fit:contain;border-radius:6px;">
            <h1><a href="/">rohan-homelab</a> / <a href="/repo/{rid}">{html.escape(s['id'])}</a></h1>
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
          <a class="gh-tab {'active' if subtab=='contributors' else ''}" href="/repo/{rid}/contributors">Who Modified</a>
          <a class="gh-tab {'active' if subtab=='live' else ''}" href="/repo/{rid}/live">Live Production &amp; Uplink</a>
        </div>
      </div>
    </div>"""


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
        cmt_cell = f'<a class="file-msg" href="/repo/{rid}/commit/{cmt["sha"]}" style="color:var(--gh-fg-muted);">{html.escape(cmt["msg"])}</a>' if cmt else '<span class="file-msg">—</span>'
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
            <input id="file-filter-input" class="gh-search-input" style="max-width:220px;padding:4px 10px;" type="search" placeholder="Go to file...">
          </div>

          <div class="gh-box">
            <div class="gh-box-header">
              <div style="display:flex;align-items:center;gap:8px;min-width:0;flex:1;">
                {head_avatar}
                <strong>{html.escape(s['last_author'])}</strong>
                <a href="/repo/{rid}/commit/{s['head_sha']}" style="color:var(--gh-fg-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{html.escape(s['last_msg'])}</a>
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
                <a href="/repo/{rid}/commit/{c['sha']}" style="font-weight:600;color:var(--gh-fg);">{html.escape(c['msg'])}</a>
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
    <main class="gh-container">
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
    <style>
      .cf-tabs {{
        display:flex; align-items:center; gap:8px; border-bottom:1px solid var(--gh-border);
        margin:14px 0 16px; flex-wrap:wrap;
      }}
      .cf-tab {{
        border:0; background:transparent; padding:8px 12px; font:inherit; font-size:14px; font-weight:400;
        color:var(--gh-fg-muted); cursor:pointer; border-bottom:2px solid transparent;
        display:inline-flex; align-items:center; gap:6px; margin-bottom:-1px; line-height:20px;
        transition:color 120ms ease, border-color 120ms ease;
      }}
      .cf-tab:hover {{ color:var(--gh-fg); border-bottom-color:var(--gh-border-muted); }}
      .cf-tab.active {{ color:var(--gh-fg); font-weight:600; border-bottom-color:#fd8c73; }}
      .cf-count {{
        display:inline-block; min-width:20px; padding:0 6px; font-size:12px; font-weight:500;
        line-height:18px; text-align:center; border-radius:999px;
        background:var(--gh-bg-hover); color:var(--gh-fg); border:1px solid transparent;
      }}
      .cf-meta-bar {{
        margin-left:auto; display:flex; align-items:center; gap:8px; font-size:12.5px;
        color:var(--gh-fg-muted); padding-bottom:6px; flex-wrap:wrap;
      }}
      .cf-add {{ color:var(--gh-success); font-weight:600; }}
      .cf-del {{ color:var(--gh-danger); font-weight:600; }}
      .cf-stat-blocks {{ display:inline-flex; gap:1px; vertical-align:middle; margin-left:4px; }}
      .cf-blk {{ width:8px; height:8px; border-radius:1px; background:var(--gh-bg-hover); border:1px solid var(--gh-border-muted); display:inline-block; }}
      .cf-blk.add {{ background:var(--gh-success); border-color:var(--gh-success); }}
      .cf-blk.del {{ background:var(--gh-danger); border-color:var(--gh-danger); }}

      .cf-layout {{ display:grid; grid-template-columns:280px minmax(0,1fr); gap:16px; align-items:start; }}
      @media (max-width: 960px) {{
        .cf-layout {{ grid-template-columns:1fr; }}
        .cf-sidebar {{ position:static !important; max-height:260px !important; }}
      }}
      .cf-sidebar {{
        position:sticky; top:68px; max-height:calc(100vh - 90px); overflow-y:auto;
        background:var(--gh-bg); border:1px solid var(--gh-border); border-radius:6px;
      }}
      .cf-side-hdr {{
        padding:8px; border-bottom:1px solid var(--gh-border-muted);
        position:sticky; top:0; background:var(--gh-bg-subtle); z-index:2;
      }}
      .cf-filter {{
        width:100%; box-sizing:border-box; padding:5px 10px; border:1px solid var(--gh-border);
        border-radius:6px; font-size:12px; color:var(--gh-fg); background:var(--gh-bg); outline:none;
        box-shadow:inset 0 1px 0 rgba(0,0,0,0.03);
      }}
      .cf-filter::placeholder {{ color:var(--gh-fg-subtle); }}
      .cf-filter:focus {{ border-color:var(--gh-accent); box-shadow:0 0 0 3px var(--gh-accent-subtle); }}
      .cf-item {{
        display:flex; align-items:center; gap:7px; padding:6px 10px; text-decoration:none !important;
        color:var(--gh-fg); font-size:12px; border-bottom:1px solid var(--gh-border-muted);
        border-left:2px solid transparent; transition:background 100ms ease;
      }}
      .cf-item:last-child {{ border-bottom:0; }}
      .cf-item:hover {{ background:var(--gh-bg-hover); }}
      .cf-item.active {{ background:var(--gh-accent-subtle); border-left-color:var(--gh-accent); }}
      .cf-name {{ flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
      .cf-st {{
        width:16px; height:16px; border-radius:3px; font-size:10px; font-weight:700;
        border:1px solid transparent; display:inline-flex; align-items:center; justify-content:center; flex-shrink:0;
      }}
      .cf-pill {{
        font-size:11.5px; font-weight:600; padding:1px 8px; border-radius:999px; display:inline-block;
      }}
      .cf-delta {{ font-size:11px; white-space:nowrap; flex-shrink:0; }}

      .cf-diff-hdr {{ cursor:pointer; user-select:none; background:var(--gh-bg-subtle); }}
      .cf-diff-hdr:hover {{ background:var(--gh-bg-hover); }}
      .cf-hdr-path {{ color:var(--gh-fg); font-weight:600; font-size:12.5px; word-break:break-all; }}
      .cf-hdr-path:hover {{ color:var(--gh-accent); }}
      .cf-hdr-stat {{ display:inline-flex; align-items:center; gap:5px; font-size:12px; }}
      .cf-chev {{ display:inline-flex; align-items:center; color:var(--gh-fg-muted); transition:transform 120ms ease; }}
      .cf-diff-box.collapsed .cf-diff-body {{ display:none; }}
      .cf-diff-box.collapsed .cf-chev {{ transform:rotate(-90deg); }}
      .cf-row-link {{ color:var(--gh-fg); font-weight:500; word-break:break-all; }}
      .cf-row-link:hover {{ color:var(--gh-accent); }}

      .cf-summary-tbl {{ width:100%; border-collapse:collapse; font-size:12.5px; color:var(--gh-fg); }}
      .cf-summary-tbl thead th {{
        padding:8px 12px; background:var(--gh-bg-subtle); color:var(--gh-fg-muted); font-weight:600;
        font-size:12px; border-bottom:1px solid var(--gh-border); text-align:left;
      }}
      .cf-summary-tbl tbody td {{ padding:8px 12px; border-bottom:1px solid var(--gh-border-muted); text-align:left; }}
      .cf-summary-tbl tbody tr:last-child td {{ border-bottom:0; }}
      .cf-summary-tbl tbody tr:hover td {{ background:var(--gh-bg-hover); }}
    </style>
    <main class="gh-container">
      <div class="gh-box">
        <div class="gh-box-header">
          <div>
            <h2 style="margin:0;font-size:17px;">{html.escape(subj)}</h2>
            {f'<pre style="margin:8px 0 0;font-size:12.5px;color:var(--gh-fg-muted);white-space:pre-wrap;">{html.escape(body_txt)}</pre>' if body_txt else ''}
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
    <script>
      function cfSwitchTab(t) {{
        document.getElementById('cfTab-diff').classList.toggle('active', t === 'diff');
        document.getElementById('cfTab-files').classList.toggle('active', t === 'files');
        document.getElementById('cfPane-diff').style.display = t === 'diff' ? '' : 'none';
        document.getElementById('cfPane-files').style.display = t === 'files' ? '' : 'none';
      }}
      function cfJumpTo(anchor) {{
        cfSwitchTab('diff');
        const box = document.getElementById(anchor);
        if (!box) return false;
        box.classList.remove('collapsed');
        box.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
        document.querySelectorAll('.cf-item').forEach(el => el.classList.toggle('active', el.getAttribute('href') === '#' + anchor));
        return false;
      }}
      function cfToggleBox(hdr) {{
        const box = hdr.closest('.cf-diff-box');
        if (box) box.classList.toggle('collapsed');
      }}
      function cfToggleAll(collapse) {{
        document.querySelectorAll('.cf-diff-box').forEach(b => b.classList.toggle('collapsed', Boolean(collapse)));
      }}
      function cfFilterFiles(q) {{
        const qq = String(q || '').trim().toLowerCase();
        document.querySelectorAll('.cf-item, .cf-diff-box, #cfSummaryBody tr').forEach(el => {{
          const fn = el.getAttribute('data-fname') || '';
          el.style.display = (!qq || fn.includes(qq)) ? '' : 'none';
        }});
      }}
    </script>"""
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
                cmt_rows += f'<div class="commit-row"><div><a href="{html.escape(c.get("html_url", "#"))}" target="_blank" rel="noopener">{html.escape(msg)}</a><div style="font-size:12px;color:var(--gh-fg-muted);">{html.escape(auth)} · {dt}</div></div><span class="mono gh-badge">{sha[:7]}</span></div>'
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
            <tr><th>Probe Status</th><td><span class="gh-badge {'gh-badge-green' if is_up else 'gh-badge-red'}"><span class="{'live-dot' if is_up else 'live-dot down'}"></span> HTTP {h.get('code', 0)} · {h.get('ms', 0)}ms</span></td></tr>
            <tr><th>Deployed Version</th><td class="mono">{html.escape(s['version_str'])}</td></tr>
            <tr><th>Runtime Stack</th><td>{html.escape(s['runtime'])}</td></tr>
            <tr><th>Local Path / Node</th><td class="mono">{html.escape(s['node'])} : {html.escape(s['path'])}</td></tr>
            <tr><th>Health Probe Endpoint</th><td class="mono">{html.escape(s.get('health_url', '—'))}</td></tr>
          </tbody>
        </table>
      </div>
      {uplink_block}
    </main>"""
    return page_shell(f"Live · {s['id']}", "repos", user, body, len(REPOS_REGISTRY))


def render_services_matrix(user: Dict[str, str]) -> bytes:
    health = probe_service_health(force=True)
    summaries = [get_repo_summary(r) for r in REPOS_REGISTRY]
    rows = []
    for s in summaries:
        h = health.get(s["id"], {})
        is_up = bool(h.get("ok"))
        rows.append(f"""
        <tr>
          <td><div style="display:flex;align-items:center;gap:10px;"><img src="/icons/{html.escape(s['icon'])}" style="width:28px;height:28px;object-fit:contain;border-radius:6px;"><div><a href="/repo/{html.escape(s['id'])}" style="font-weight:600;">{html.escape(s['name'])}</a><div style="font-size:12px;color:var(--gh-fg-muted);">{html.escape(s['category'])}</div></div></div></td>
          <td><span class="gh-badge {'gh-badge-green' if is_up else 'gh-badge-red'}"><span class="{'live-dot' if is_up else 'live-dot down'}"></span> {h.get('code', 0)} · {h.get('ms', 0)}ms</span></td>
          <td class="mono" style="font-size:12px;">{html.escape(s['version_str'])}</td>
          <td style="font-size:12px;">{html.escape(s['runtime'])}</td>
          <td>{html.escape(s['last_author'])} · {rel_time(s['last_ts'])}</td>
          <td><a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(s['live_url'])}" target="_blank" rel="noopener">Open ↗</a></td>
        </tr>""")
    body = f"""
    <main class="gh-container">
      <div class="gh-box">
        <div class="gh-box-header"><strong>Live Production Webapps, Dynamic Pages &amp; Services</strong><span class="gh-badge">{len(summaries)} services mapped to source repos</span></div>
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
        local_btn = f'<a class="gh-badge gh-badge-green" href="/repo/{html.escape(local["id"])}">Linked Local: {html.escape(local["id"])}</a>' if local else ""
        live_btn = f'<a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(local["live_url"])}" target="_blank" rel="noopener">Live ↗</a>' if local else ""
        cards.append(f"""
        <div class="repo-card" data-repo-card data-category="all" data-search="{html.escape(full + ' ' + (repo.get('description') or '') + ' ' + lang)}">
          <div class="repo-card-top">
            <img class="repo-icon-img" src="/icons/{html.escape(local['icon']) if local else 'repo.svg'}" alt="">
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

    header = f"""
    <div class="repo-hero">
      <div class="repo-hero-inner">
        <div class="repo-hero-row">
          <div class="repo-hero-title">
            <img src="/icons/{html.escape(linked['icon']) if linked else 'repo.svg'}" style="width:30px;height:30px;object-fit:contain;border-radius:6px;">
            <h1><a href="/uplink">GitHub Uplink</a> / <a href="/uplink/{html.escape(slug)}">{html.escape(slug)}</a></h1>
            <span class="gh-badge gh-badge-blue">GitHub Source of Truth · {html.escape(branch)}</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            {f'<a class="gh-btn gh-btn-sm" href="/repo/{html.escape(linked["id"])}">Local Clone ({html.escape(linked["id"])})</a>' if linked else ''}
            {f'<a class="gh-btn gh-btn-sm gh-btn-live" href="{html.escape(linked["live_url"])}" target="_blank" rel="noopener">Open Live ↗</a>' if linked else ''}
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
            cmt_list += f'<div class="commit-row"><div><a href="{html.escape(c.get("html_url", "#"))}" target="_blank" rel="noopener">{html.escape(msg)}</a><div style="font-size:12px;color:var(--gh-fg-muted);">{html.escape(auth)} · {dt}</div></div><span class="mono gh-badge">{c.get("sha", "")[:7]}</span></div>'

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
            <img src="/icons/{html.escape(e['icon'])}" style="width:24px;height:24px;object-fit:contain;border-radius:4px;">
            <div style="min-width:0;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <a class="gh-badge gh-badge-blue" href="/repo/{html.escape(e['repo_id'])}">{html.escape(e['repo_id'])}</a>
                <a href="/repo/{html.escape(e['repo_id'])}/commit/{e['sha']}" style="font-weight:600;color:var(--gh-fg);">{html.escape(e['msg'])}</a>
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
        f'<div class="commit-row"><div style="min-width:0;flex:1;"><div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;"><img src="/icons/{html.escape(m["icon"])}" style="width:18px;height:18px;"><a class="gh-badge gh-badge-blue" href="/repo/{html.escape(m["repo_id"])}">{html.escape(m["repo_id"])}</a><a class="mono" href="/repo/{html.escape(m["repo_id"])}/blob/HEAD/{urllib.parse.quote(m["file"])}#L{m["line"]}">{html.escape(m["file"])}:{m["line"]}</a></div><pre class="mono" style="margin:0;font-size:12px;color:var(--gh-fg-muted);overflow-x:auto;">{html.escape(m["text"])}</pre></div></div>'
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


@functools.lru_cache(maxsize=1)
def build_pygments_css() -> bytes:
    light = HtmlFormatter(style="default").get_style_defs('html[data-theme="light"] .highlight')
    dark = HtmlFormatter(style="github-dark").get_style_defs('html[data-theme="dark"] .highlight')
    extra = 'html[data-theme="light"] .highlight, html[data-theme="dark"] .highlight { background: transparent !important; }\n'
    return (light + "\n" + dark + "\n" + extra).encode("utf-8")


class RepoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        log.info("%s - %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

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

        if path == "/static/pygments.css":
            return self._send(200, build_pygments_css(), "text/css; charset=utf-8", cache="public, max-age=3600")

        if path.startswith("/static/"):
            fn = os.path.basename(path)
            fp = STATIC_DIR / fn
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

        if path == "/activity":
            return self._send(200, render_global_activity(user))

        if path == "/search":
            return self._send(200, render_search((qs.get("q") or [""])[0], user))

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
            if action == "live":
                return self._send(200, render_repo_live(rcfg, user))

        return self._send(404, page_shell("404", "repos", user, "<div class='gh-container'><div class='gh-box' style='padding:20px;'>Page not found.</div></div>"))


def main() -> None:
    srv = ThreadingHTTPServer((HOST, PORT), RepoHandler)
    log.info("homelab-repo-explorer listening on %s:%s", HOST, PORT)
    srv.serve_forever()


if __name__ == "__main__":
    main()

