"""Git operations, repository summaries, tree listings, and blob readers."""
from __future__ import annotations

import copy
import datetime
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import EXT_LANG, LANG_COLORS, _CACHE_LOCK, _SUMMARY_CACHE, _SUMMARY_TTL, _TREE_CACHE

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
    from .services import resolve_repo_endpoints

    ep = resolve_repo_endpoints(repo_cfg)
    path = repo_cfg["path"]
    exists = os.path.isdir(os.path.join(path, ".git"))
    info: Dict[str, Any] = {
        **repo_cfg,
        **ep,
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
        from .services import gh_api_cached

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


