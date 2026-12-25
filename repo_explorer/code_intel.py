"""Firm Code Intelligence: lightweight Sourcegraph-style cross-repo search, symbols, refs & correlation."""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .config import EXT_LANG, REPOS_REGISTRY, REPO_MAP, log

INDEX_DIR = Path(os.getenv("CODE_INTEL_DIR", "/var/lib/firm-code-intel"))
INDEX_DB = INDEX_DIR / "index.db"
MAX_FILE_BYTES = 512 * 1024
REINDEX_INTERVAL_SEC = int(os.getenv("CODE_INTEL_INTERVAL", "60"))

SECRET_NAME_PATTERNS = (
    ".env",
    ".env.*",
    "*.key",
    "*.pem",
    "*.crt",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "*secret*",
    "*credential*",
    "*password*",
    "*oauth*token*",
    "*.db",
    "*.db-*",
    "*.sqlite*",
    "*.pyc",
    "*.pyo",
    "*.png",
    "*.jpg",
    "*.jpeg",
    "*.webp",
    "*.gif",
    "*.ico",
    "*.woff*",
    "*.ttf",
    "*.otf",
    "*.zip",
    "*.tar*",
    "*.gz",
    "*.pdf",
    "*.min.js",
    "*.min.css",
)

SKIP_DIR_PARTS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}

# Cross-repo correlation entity extractors (NEVER extract secret values!)
RE_DOMAIN = re.compile(r"\b([a-z0-9-]+(?:\.[a-z0-9-]+)*\.rohan\.run\.place)\b", re.I)
RE_ENDPOINT = re.compile(r"(?<![A-Za-z0-9_])(/(?:api|repo|docs|brand|actions|internal|v1|mcp)(?:/[A-Za-z0-9_{}:.<>-]+)*)")
RE_PORT = re.compile(r"(?:127\.0\.0\.1|localhost|0\.0\.0\.0|100\.\d+\.\d+\.\d+|172\.\d+\.\d+\.\d+):(\d{2,5})\b")
RE_SERVICE = re.compile(r"\b([a-z0-9][a-z0-9_.-]*\.(?:service|timer))\b", re.I)
RE_ENV = re.compile(r"(?:os\.getenv|os\.environ\.get|process\.env\.|Environment=)\(?['\"]?([A-Z][A-Z0-9_]{3,50})\b")
RE_CONTAINER = re.compile(
    r"\b(ai-gateway|browser-gateway|authelia-nginx|authelia-redis|authelia|lldap|paperclip|uptime-kuma|adguard|ff-rohan|opencode-paperclip-serve|mailpit|koel)\b"
)

# Multi-language symbol extractors
RE_JS_FUNC = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]{0,120})\)")
RE_JS_CLASS = re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)")
RE_JS_ARROW = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]{0,100}\)\s*=>")
RE_SH_FUNC = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\s*\)\s*\{")
RE_NGINX_SERVER = re.compile(r"^\s*server_name\s+([^;]+);")
RE_NGINX_LOC = re.compile(r"^\s*location\s+(?:=\s+|~\*?\s+)?([^\s{]+)\s*\{")
RE_NGINX_UPSTREAM = re.compile(r"^\s*upstream\s+([A-Za-z0-9_.-]+)\s*\{")
RE_MD_HEAD = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
RE_CSS_VAR = re.compile(r"^\s*(--[a-zA-Z0-9_-]{2,50})\s*:")
RE_IDENT = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]{2,60})\b")


def is_secret_or_binary(rel_path: str) -> bool:
    p = rel_path.replace("\\", "/")
    parts = p.split("/")
    if any(part in SKIP_DIR_PARTS for part in parts[:-1]):
        return True
    name = parts[-1].lower()
    for pat in SECRET_NAME_PATTERNS:
        if fnmatch.fnmatch(name, pat):
            return True
    if name in ("auth.json", "secrets.json", "service.json", "token", "cookies.txt"):
        return True
    return False


def _detect_lang(rel_path: str) -> str:
    lower = rel_path.lower()
    if lower.endswith("dockerfile") or os.path.basename(lower) == "dockerfile":
        return "Dockerfile"
    ext = os.path.splitext(lower)[1]
    return EXT_LANG.get(ext, "Other")


def _repo_head_sha(repo_path: str) -> str:
    try:
        r = subprocess.run(
            ["git", "-c", "safe.directory=*", "-C", repo_path, "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _repo_tracked_files(repo_path: str) -> List[str]:
    try:
        r = subprocess.run(
            ["git", "-c", "safe.directory=*", "-C", repo_path, "ls-files", "-z"],
            capture_output=True,
            timeout=15,
        )
        if r.returncode != 0:
            return []
        return [x.decode("utf-8", errors="ignore") for x in r.stdout.split(b"\x00") if x]
    except Exception:
        return []


def _extract_python_symbols(text: str) -> List[Tuple[str, str, int, int, str, str]]:
    """Return list of (name, kind, line, end_line, signature, doc)."""
    out: List[Tuple[str, str, int, int, str, str]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out

    def _visit(node: ast.AST, prefix: str = "") -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [a.arg for a in child.args.args][:8]
                sig = f"({', '.join(args)})"
                doc = (ast.get_docstring(child) or "").splitlines()[0][:140] if ast.get_docstring(child) else ""
                kind = "method" if prefix else "function"
                full = f"{prefix}{child.name}" if prefix else child.name
                out.append((child.name, kind, child.lineno, getattr(child, "end_lineno", child.lineno), f"{full}{sig}", doc))
            elif isinstance(child, ast.ClassDef):
                doc = (ast.get_docstring(child) or "").splitlines()[0][:140] if ast.get_docstring(child) else ""
                out.append((child.name, "class", child.lineno, getattr(child, "end_lineno", child.lineno), f"class {child.name}", doc))
                _visit(child, f"{child.name}.")
            elif isinstance(node, ast.Module) and isinstance(child, ast.Assign):
                for tgt in child.targets:
                    if isinstance(tgt, ast.Name) and tgt.id.isupper() and len(tgt.id) >= 3:
                        out.append((tgt.id, "const", child.lineno, getattr(child, "end_lineno", child.lineno), tgt.id, ""))

    _visit(tree)
    return out


def _extract_symbols(lang: str, text: str) -> List[Tuple[str, str, int, int, str, str]]:
    if lang == "Python":
        return _extract_python_symbols(text)
    out: List[Tuple[str, str, int, int, str, str]] = []
    lines = text.splitlines()
    for i, ln in enumerate(lines, 1):
        if len(ln) > 400:
            continue
        if lang in ("JavaScript", "TypeScript", "HTML"):
            m = RE_JS_FUNC.match(ln)
            if m:
                out.append((m.group(1), "function", i, i, f"{m.group(1)}({m.group(2).strip()[:60]})", ""))
                continue
            m = RE_JS_CLASS.match(ln)
            if m:
                out.append((m.group(1), "class", i, i, f"class {m.group(1)}", ""))
                continue
            m = RE_JS_ARROW.match(ln)
            if m:
                out.append((m.group(1), "function", i, i, f"const {m.group(1)} = (...) =>", ""))
                continue
        if lang == "Shell":
            m = RE_SH_FUNC.match(ln)
            if m and m.group(1) not in ("if", "for", "while", "case", "until"):
                out.append((m.group(1), "function", i, i, f"{m.group(1)}()", ""))
        elif lang == "Nginx":
            m = RE_NGINX_SERVER.match(ln)
            if m:
                for host in m.group(1).split():
                    if host != "_":
                        out.append((host, "server_name", i, i, f"server_name {host}", ""))
            m = RE_NGINX_LOC.match(ln)
            if m:
                out.append((m.group(1), "route", i, i, f"location {m.group(1)}", ""))
            m = RE_NGINX_UPSTREAM.match(ln)
            if m:
                out.append((m.group(1), "upstream", i, i, f"upstream {m.group(1)}", ""))
        elif lang == "Markdown":
            m = RE_MD_HEAD.match(ln)
            if m:
                out.append((m.group(2).strip()[:80], f"h{len(m.group(1))}", i, i, m.group(2).strip()[:100], ""))
        elif lang in ("CSS", "SCSS"):
            m = RE_CSS_VAR.match(ln)
            if m:
                out.append((m.group(1), "css_var", i, i, m.group(1), ""))
    return out


def _extract_entities(text: str, repo_id: str, known_repo_ids: Set[str]) -> Set[Tuple[str, str]]:
    """Return unique (kind, value) cross-repo correlation entities."""
    ents: Set[Tuple[str, str]] = set()
    for d in RE_DOMAIN.findall(text):
        ents.add(("domain", d.lower()))
    for ep in RE_ENDPOINT.findall(text):
        ep_c = ep.rstrip(".,;:'\")`]>")
        if len(ep_c) >= 4 and len(ep_c) <= 80:
            ents.add(("endpoint", ep_c))
    for port in RE_PORT.findall(text):
        p_int = int(port)
        if 20 <= p_int <= 65535:
            ents.add(("port", f":{p_int}"))
    for svc in RE_SERVICE.findall(text):
        ents.add(("service", svc.lower()))
    for ev in RE_ENV.findall(text):
        ents.add(("env", ev))
    for ct in RE_CONTAINER.findall(text):
        ents.add(("container", ct))
    # Direct repo name mentions (skip trivial short words)
    low = text.lower()
    for rid in known_repo_ids:
        if rid != repo_id and len(rid) >= 6 and rid in low:
            ents.add(("repo_ref", rid))
    return ents


def _parse_query(raw_q: str) -> Dict[str, Any]:
    """Parse Sourcegraph-style query filters."""
    tokens = re.findall(r'[^\s"]*(?:"[^"]*")[^\s]*|\S+', raw_q.strip())
    parsed: Dict[str, Any] = {
        "repos_inc": [],
        "repos_exc": [],
        "files_inc": [],
        "files_exc": [],
        "langs": [],
        "types": set(),
        "case_sensitive": False,
        "regexes": [],
        "terms": [],
    }
    for tok in tokens:
        neg = tok.startswith("-")
        t = tok[1:] if neg else tok
        if t.lower().startswith("repo:"):
            val = t[5:].strip('"').lower()
            if val:
                (parsed["repos_exc"] if neg else parsed["repos_inc"]).append(val)
        elif t.lower().startswith("file:") or t.lower().startswith("f:"):
            val = t.split(":", 1)[1].strip('"').lower()
            if val:
                (parsed["files_exc"] if neg else parsed["files_inc"]).append(val)
        elif t.lower().startswith("lang:") or t.lower().startswith("l:"):
            val = t.split(":", 1)[1].strip('"').lower()
            if val:
                parsed["langs"].append(val)
        elif t.lower().startswith("type:"):
            parsed["types"].add(t[5:].strip('"').lower())
        elif t.lower().startswith("case:"):
            parsed["case_sensitive"] = t[5:].lower() in ("yes", "true", "1")
        elif len(t) >= 3 and t.startswith("/") and t.endswith("/"):
            parsed["regexes"].append(t[1:-1])
        else:
            parsed["terms"].append(t.strip('"'))
    return parsed


class CodeIntelEngine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._bg_started = False
        self._status: Dict[str, Any] = {
            "ready": False,
            "building": False,
            "repos": 0,
            "files": 0,
            "symbols": 0,
            "entities": 0,
            "build_ms": 0.0,
            "last_indexed": 0.0,
        }
        INDEX_DIR.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(INDEX_DB), timeout=20.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("PRAGMA synchronous=NORMAL;")
        return con

    def _init_db(self) -> None:
        with self._connect() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta_repos (
                    repo_id TEXT PRIMARY KEY,
                    head_sha TEXT,
                    file_count INTEGER,
                    indexed_at REAL
                );
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    lang TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    lines INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    UNIQUE(repo_id, path)
                );
                CREATE INDEX IF NOT EXISTS idx_files_repo ON files(repo_id);
                CREATE INDEX IF NOT EXISTS idx_files_lang ON files(lang);
                CREATE TABLE IF NOT EXISTS symbols (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    lang TEXT NOT NULL,
                    name TEXT NOT NULL,
                    name_low TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    signature TEXT,
                    doc TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_sym_name ON symbols(name_low);
                CREATE INDEX IF NOT EXISTS idx_sym_repo ON symbols(repo_id);
                CREATE INDEX IF NOT EXISTS idx_sym_kind ON symbols(kind);
                CREATE TABLE IF NOT EXISTS entities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    value TEXT NOT NULL,
                    value_low TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ent_val ON entities(value_low);
                CREATE INDEX IF NOT EXISTS idx_ent_repo ON entities(repo_id);
                CREATE INDEX IF NOT EXISTS idx_ent_kind ON entities(kind);
                """
            )
            try:
                con.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(repo_id, path, lang, content, content='files', content_rowid='id', tokenize='unicode61');"
                )
            except Exception as exc:
                log.warning("FTS5 init warning: %s", exc)
            self._refresh_stats_locked(con)

    def _refresh_stats_locked(self, con: sqlite3.Connection) -> None:
        r_cnt = con.execute("SELECT COUNT(*) FROM meta_repos").fetchone()[0]
        f_cnt = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        s_cnt = con.execute("SELECT COUNT(*) FROM symbols").fetchone()[0]
        e_cnt = con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        last_ts = con.execute("SELECT COALESCE(MAX(indexed_at), 0) FROM meta_repos").fetchone()[0]
        self._status.update(
            {
                "ready": f_cnt > 0,
                "repos": r_cnt,
                "files": f_cnt,
                "symbols": s_cnt,
                "entities": e_cnt,
                "last_indexed": last_ts,
            }
        )

    def ensure_bg_started(self) -> None:
        if self._bg_started:
            return
        self._bg_started = True

        def _loop() -> None:
            while True:
                try:
                    self.reindex(force=False)
                except Exception as exc:
                    log.warning("code_intel bg reindex failed: %s", exc)
                time.sleep(REINDEX_INTERVAL_SEC)

        threading.Thread(target=_loop, daemon=True, name="code-intel-indexer").start()

    def reindex(self, force: bool = False) -> Dict[str, Any]:
        with self._lock:
            self._status["building"] = True
            t0 = time.perf_counter()
            known_ids = {r["id"] for r in REPOS_REGISTRY}
            updated = 0
            try:
                with self._connect() as con:
                    existing = {
                        row["repo_id"]: row["head_sha"]
                        for row in con.execute("SELECT repo_id, head_sha FROM meta_repos").fetchall()
                    }
                    for rcfg in REPOS_REGISTRY:
                        rid = rcfg["id"]
                        rpath = rcfg.get("path", "")
                        if not rpath or not os.path.isdir(os.path.join(rpath, ".git")):
                            continue
                        head = _repo_head_sha(rpath)
                        if not force and head and existing.get(rid) == head:
                            continue
                        self._index_single_repo(con, rid, rpath, head, known_ids)
                        updated += 1
                    if updated > 0 or force:
                        try:
                            con.execute("INSERT INTO files_fts(files_fts) VALUES('rebuild');")
                        except Exception as exc:
                            log.warning("FTS5 rebuild warning: %s", exc)
                    con.commit()
                    self._refresh_stats_locked(con)
            finally:
                self._status["build_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
                self._status["building"] = False
            st = dict(self._status)
            st["updated_repos"] = updated
            if updated:
                log.info("code_intel indexed %d updated repos (%d files, %d symbols, %d entities) in %.1fms",
                         updated, st["files"], st["symbols"], st["entities"], st["build_ms"])
            return st

    def _index_single_repo(
        self, con: sqlite3.Connection, rid: str, rpath: str, head: str, known_ids: Set[str]
    ) -> None:
        con.execute("DELETE FROM files WHERE repo_id = ?", (rid,))
        con.execute("DELETE FROM symbols WHERE repo_id = ?", (rid,))
        con.execute("DELETE FROM entities WHERE repo_id = ?", (rid,))

        tracked = _repo_tracked_files(rpath)
        file_rows = []
        sym_rows = []
        ent_rows = []
        for rel in tracked:
            if is_secret_or_binary(rel):
                continue
            fp = os.path.join(rpath, rel)
            if not os.path.isfile(fp):
                continue
            try:
                sz = os.path.getsize(fp)
                if sz == 0 or sz > MAX_FILE_BYTES:
                    continue
                raw = Path(fp).read_bytes()
                if b"\x00" in raw[:4096]:
                    continue
                text = raw.decode("utf-8", errors="ignore")
            except Exception:
                continue
            lang = _detect_lang(rel)
            nlines = text.count("\n") + 1
            file_rows.append((rid, rel, lang, sz, nlines, text))
            for name, kind, ln, eln, sig, doc in _extract_symbols(lang, text):
                sym_rows.append((rid, rel, lang, name, name.lower(), kind, ln, eln, sig, doc))
            for ekind, eval_ in _extract_entities(text, rid, known_ids):
                ent_rows.append((rid, rel, ekind, eval_, eval_.lower()))

        con.executemany(
            "INSERT OR REPLACE INTO files(repo_id, path, lang, size, lines, content) VALUES (?, ?, ?, ?, ?, ?)",
            file_rows,
        )
        con.executemany(
            "INSERT INTO symbols(repo_id, path, lang, name, name_low, kind, line, end_line, signature, doc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            sym_rows,
        )
        con.executemany(
            "INSERT INTO entities(repo_id, path, kind, value, value_low) VALUES (?, ?, ?, ?, ?)",
            ent_rows,
        )
        con.execute(
            "INSERT OR REPLACE INTO meta_repos(repo_id, head_sha, file_count, indexed_at) VALUES (?, ?, ?, ?)",
            (rid, head, len(file_rows), time.time()),
        )

    def status(self) -> Dict[str, Any]:
        return dict(self._status)

    def _file_matches(self, repo_id: str, path: str, lang: str, pq: Dict[str, Any]) -> bool:
        rl = repo_id.lower()
        pl = path.lower()
        ll = lang.lower()
        if pq["repos_inc"] and not any(x in rl for x in pq["repos_inc"]):
            return False
        if any(x in rl for x in pq["repos_exc"]):
            return False
        if pq["files_inc"] and not any(x in pl for x in pq["files_inc"]):
            return False
        if any(x in pl for x in pq["files_exc"]):
            return False
        if pq["langs"] and not any(x == ll or x in ll for x in pq["langs"]):
            return False
        return True

    def search(self, raw_q: str, limit: int = 60) -> Dict[str, Any]:
        t0 = time.perf_counter()
        raw_q = (raw_q or "").strip()
        if not raw_q:
            return {"query": "", "matches": [], "symbols": [], "commits": [], "files": [], "total": 0, "took_ms": 0.0, "parsed": {}}
        limit = max(1, min(200, int(limit or 60)))
        pq = _parse_query(raw_q)
        types = pq["types"]
        want_code = not types or "code" in types
        want_sym = "symbol" in types or (not types and len(pq["terms"]) == 1)
        want_file = "file" in types
        want_diff = "diff" in types or "commit" in types

        res_code: List[Dict[str, Any]] = []
        res_syms: List[Dict[str, Any]] = []
        res_files: List[Dict[str, Any]] = []
        res_commits: List[Dict[str, Any]] = []

        flags = 0 if pq["case_sensitive"] else re.I
        compiled_rx = []
        for rx in pq["regexes"]:
            try:
                compiled_rx.append(re.compile(rx, flags))
            except re.error:
                pass
        term_rx = [re.compile(re.escape(t), flags) for t in pq["terms"] if t]

        with self._connect() as con:
            if want_sym and (pq["terms"] or compiled_rx):
                q_tok = (pq["terms"][0] if pq["terms"] else "").lower()
                if q_tok:
                    srows = con.execute(
                        "SELECT repo_id, path, lang, name, kind, line, end_line, signature, doc FROM symbols WHERE name_low LIKE ? ORDER BY (name_low = ?) DESC, length(name) ASC LIMIT ?",
                        (f"%{q_tok}%", q_tok, min(40, limit)),
                    ).fetchall()
                    for r in srows:
                        if self._file_matches(r["repo_id"], r["path"], r["lang"], pq):
                            res_syms.append(dict(r))

            if want_file:
                frows = con.execute("SELECT repo_id, path, lang, size, lines FROM files ORDER BY repo_id, path").fetchall()
                for r in frows:
                    if not self._file_matches(r["repo_id"], r["path"], r["lang"], pq):
                        continue
                    ok = True
                    for tx in term_rx:
                        if not tx.search(r["path"]):
                            ok = False
                            break
                    for rx in compiled_rx:
                        if not rx.search(r["path"]):
                            ok = False
                            break
                    if ok:
                        res_files.append(dict(r))
                        if len(res_files) >= limit:
                            break

            if want_code and (term_rx or compiled_rx):
                # Use FTS5 candidate narrowing when plain alphanumeric terms exist
                candidate_ids: Optional[List[int]] = None
                fts_terms = [re.sub(r'[^A-Za-z0-9_]+', ' ', t).strip() for t in pq["terms"]]
                fts_terms = [f'"{x}"' for x in fts_terms if len(x) >= 3]
                if fts_terms and not compiled_rx:
                    try:
                        crows = con.execute(
                            "SELECT rowid FROM files_fts WHERE files_fts MATCH ? LIMIT 400",
                            (" AND ".join(fts_terms),),
                        ).fetchall()
                        if crows:
                            candidate_ids = [r[0] for r in crows]
                    except Exception:
                        candidate_ids = None

                if candidate_ids is not None:
                    ph = ",".join("?" for _ in candidate_ids)
                    rows = con.execute(
                        f"SELECT id, repo_id, path, lang, content FROM files WHERE id IN ({ph})",
                        candidate_ids,
                    ).fetchall()
                else:
                    rows = con.execute("SELECT id, repo_id, path, lang, content FROM files").fetchall()

                # Fallback: if FTS5 missed a substring (e.g. partial identifier), scan all files
                if candidate_ids is not None and not rows:
                    rows = con.execute("SELECT id, repo_id, path, lang, content FROM files").fetchall()

                for r in rows:
                    if not self._file_matches(r["repo_id"], r["path"], r["lang"], pq):
                        continue
                    txt = r["content"]
                    if not all(tx.search(txt) for tx in term_rx):
                        continue
                    if not all(rx.search(txt) for rx in compiled_rx):
                        continue
                    match_rx = compiled_rx[0] if compiled_rx else term_rx[0]
                    per_file = 0
                    for li, ln in enumerate(txt.splitlines(), 1):
                        if match_rx.search(ln):
                            rcfg = REPO_MAP.get(r["repo_id"], {})
                            res_code.append(
                                {
                                    "repo_id": r["repo_id"],
                                    "path": r["path"],
                                    "lang": r["lang"],
                                    "line": li,
                                    "text": ln.strip()[:260],
                                    "icon": rcfg.get("icon", "https://ui.rohan.run.place/brand/assets/repo/icon-128.png"),
                                }
                            )
                            per_file += 1
                            if per_file >= 4 or len(res_code) >= limit:
                                break
                    if len(res_code) >= limit:
                        break

        if want_diff and pq["terms"]:
            needle = " ".join(pq["terms"])
            for rcfg in REPOS_REGISTRY:
                rid = rcfg["id"]
                if not self._file_matches(rid, "", "", pq):
                    continue
                rpath = rcfg.get("path", "")
                if not rpath or not os.path.isdir(os.path.join(rpath, ".git")):
                    continue
                try:
                    gr = subprocess.run(
                        [
                            "git", "-c", "safe.directory=*", "-C", rpath,
                            "log", "-n", "12", "--grep", needle, "-i",
                            "--pretty=format:%H%x1f%h%x1f%an%x1f%ad%x1f%s", "--date=short",
                        ],
                        capture_output=True, text=True, timeout=6,
                    )
                    for ln in gr.stdout.splitlines():
                        parts = ln.split("\x1f")
                        if len(parts) == 5:
                            res_commits.append(
                                {"repo_id": rid, "sha": parts[0], "short": parts[1], "author": parts[2], "date": parts[3], "subject": parts[4]}
                            )
                except Exception:
                    pass
                if len(res_commits) >= 40:
                    break

        total = len(res_code) + len(res_syms) + len(res_files) + len(res_commits)
        return {
            "query": raw_q,
            "matches": res_code,
            "symbols": res_syms,
            "files": res_files,
            "commits": res_commits[:40],
            "total": total,
            "took_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "parsed": {
                "repos": pq["repos_inc"],
                "excluded_repos": pq["repos_exc"],
                "files": pq["files_inc"],
                "langs": pq["langs"],
                "types": sorted(types),
                "terms": pq["terms"],
                "regexes": pq["regexes"],
            },
        }

    def find_symbols(self, q: str = "", repo: str = "", kind: str = "", limit: int = 50) -> Dict[str, Any]:
        t0 = time.perf_counter()
        limit = max(1, min(150, int(limit or 50)))
        sql = "SELECT repo_id, path, lang, name, kind, line, end_line, signature, doc FROM symbols WHERE 1=1"
        args: List[Any] = []
        if q:
            sql += " AND (name_low LIKE ? OR lower(signature) LIKE ?)"
            args.extend([f"%{q.lower()}%", f"%{q.lower()}%"])
        if repo:
            sql += " AND repo_id = ?"
            args.append(repo)
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        if q:
            sql += " ORDER BY (name_low = ?) DESC, length(name) ASC LIMIT ?"
            args.extend([q.lower(), limit])
        else:
            sql += " ORDER BY repo_id, path, line LIMIT ?"
            args.append(limit)
        with self._connect() as con:
            rows = [dict(r) for r in con.execute(sql, args).fetchall()]
        return {"query": q, "symbols": rows, "count": len(rows), "took_ms": round((time.perf_counter() - t0) * 1000.0, 1)}

    def find_references(self, symbol: str, repo: str = "", limit: int = 80) -> Dict[str, Any]:
        t0 = time.perf_counter()
        sym = (symbol or "").strip()
        if not sym:
            return {"symbol": "", "definitions": [], "references": [], "by_repo": {}, "took_ms": 0.0}
        limit = max(1, min(200, int(limit or 80)))
        rx = re.compile(r"\b" + re.escape(sym) + r"\b") if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", sym) else re.compile(re.escape(sym), re.I)

        defs: List[Dict[str, Any]] = []
        refs: List[Dict[str, Any]] = []
        def_locs: Set[Tuple[str, str, int]] = set()
        by_repo: Dict[str, int] = defaultdict(int)

        with self._connect() as con:
            drows = con.execute(
                "SELECT repo_id, path, lang, name, kind, line, end_line, signature, doc FROM symbols WHERE name_low = ? OR lower(name) = ?"
                + (" AND repo_id = ?" if repo else "") + " LIMIT 30",
                ((sym.lower(), sym.lower(), repo) if repo else (sym.lower(), sym.lower())),
            ).fetchall()
            for r in drows:
                defs.append(dict(r))
                def_locs.add((r["repo_id"], r["path"], r["line"]))

            sql = "SELECT repo_id, path, lang, content FROM files" + (" WHERE repo_id = ?" if repo else "")
            frows = con.execute(sql, ((repo,) if repo else ())).fetchall()
            for r in frows:
                if not rx.search(r["content"]):
                    continue
                per_file = 0
                for li, ln in enumerate(r["content"].splitlines(), 1):
                    if rx.search(ln):
                        is_def = (r["repo_id"], r["path"], li) in def_locs
                        refs.append(
                            {
                                "repo_id": r["repo_id"],
                                "path": r["path"],
                                "lang": r["lang"],
                                "line": li,
                                "is_def": is_def,
                                "text": ln.strip()[:240],
                            }
                        )
                        by_repo[r["repo_id"]] += 1
                        per_file += 1
                        if per_file >= 5 or len(refs) >= limit:
                            break
                if len(refs) >= limit:
                    break

        return {
            "symbol": sym,
            "definitions": defs,
            "references": refs,
            "by_repo": dict(sorted(by_repo.items(), key=lambda x: -x[1])),
            "total_refs": len(refs),
            "took_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    def correlate(self, target: str) -> Dict[str, Any]:
        """Cross-correlate any repo, symbol, endpoint, domain, port, systemd service, or env var across ALL repos + docs + commits."""
        t0 = time.perf_counter()
        tgt = (target or "").strip()
        if not tgt:
            return {"target": "", "took_ms": 0.0}
        tl = tgt.lower()

        refs_info = self.find_references(tgt, limit=60)
        linked_entities: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        entity_hits: List[Dict[str, Any]] = []
        related_docs: List[Dict[str, Any]] = []
        coupled_repos: Dict[str, Set[str]] = defaultdict(set)

        with self._connect() as con:
            # 1. Exact/substring matches in entities table
            erows = con.execute(
                "SELECT DISTINCT repo_id, path, kind, value FROM entities WHERE value_low LIKE ? LIMIT 80",
                (f"%{tl}%",),
            ).fetchall()
            matched_files: Set[Tuple[str, str]] = {(r["repo_id"], r["path"]) for r in erows}
            for r in erows:
                entity_hits.append(dict(r))

            # If target is a repo ID, inspect all entities declared/used by that repo
            if tgt in REPO_MAP:
                rrows = con.execute(
                    "SELECT kind, value, COUNT(DISTINCT path) AS files FROM entities WHERE repo_id = ? GROUP BY kind, value ORDER BY files DESC LIMIT 60",
                    (tgt,),
                ).fetchall()
                for r in rrows:
                    ev = r["value"]
                    ek = r["kind"]
                    others = [
                        x["repo_id"]
                        for x in con.execute(
                            "SELECT DISTINCT repo_id FROM entities WHERE kind = ? AND value_low = ? AND repo_id != ?",
                            (ek, ev.lower(), tgt),
                        ).fetchall()
                    ]
                    if others:
                        for o in others:
                            coupled_repos[o].add(f"{ek}:{ev}")
                    linked_entities[ek].append({"value": ev, "files": r["files"], "also_in": others})
            else:
                # Pivot from matched files + definition/reference files to surface co-occurring entities
                for rf in refs_info["references"][:30]:
                    matched_files.add((rf["repo_id"], rf["path"]))
                seen_kv: Set[Tuple[str, str]] = set()
                for rid, fpath in list(matched_files)[:25]:
                    co = con.execute(
                        "SELECT kind, value FROM entities WHERE repo_id = ? AND path = ? LIMIT 30",
                        (rid, fpath),
                    ).fetchall()
                    for r in co:
                        kv = (r["kind"], r["value"])
                        if kv in seen_kv:
                            continue
                        seen_kv.add(kv)
                        also = [
                            x["repo_id"]
                            for x in con.execute(
                                "SELECT DISTINCT repo_id FROM entities WHERE kind = ? AND value_low = ? AND repo_id != ?",
                                (r["kind"], r["value"].lower(), rid),
                            ).fetchall()
                        ]
                        linked_entities[r["kind"]].append({"value": r["value"], "in_repo": rid, "also_in": also})
                        if also:
                            coupled_repos[rid].add(f"{r['kind']}:{r['value']}")
                            for o in also:
                                coupled_repos[o].add(f"{r['kind']}:{r['value']}")

            # 2. Related docs inside a1-brain
            drows = con.execute(
                "SELECT path, lines FROM files WHERE repo_id = 'a1-brain' AND (lower(path) LIKE ? OR lower(content) LIKE ?) ORDER BY (lower(path) LIKE ?) DESC LIMIT 12",
                (f"%{tl}%", f"%{tl}%", f"%{tl}%"),
            ).fetchall()
            for r in drows:
                related_docs.append({"repo_id": "a1-brain", "path": r["path"], "lines": r["lines"]})

        # 3. Recent commits mentioning target across repos
        commits = []
        for rid in ([tgt] if tgt in REPO_MAP else list(refs_info["by_repo"].keys())[:6] or ["a1-brain", "myai", "repo-explorer", "browser-gateway"]):
            rcfg = REPO_MAP.get(rid)
            if not rcfg:
                continue
            rpath = rcfg.get("path", "")
            if not rpath or not os.path.isdir(os.path.join(rpath, ".git")):
                continue
            try:
                cmd = ["git", "-c", "safe.directory=*", "-C", rpath, "log", "-n", "6", "--pretty=format:%H%x1f%h%x1f%an%x1f%ad%x1f%s", "--date=short"]
                if rid != tgt:
                    cmd.extend(["-S", tgt])
                gr = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                for ln in gr.stdout.splitlines():
                    parts = ln.split("\x1f")
                    if len(parts) == 5:
                        commits.append({"repo_id": rid, "sha": parts[0], "short": parts[1], "author": parts[2], "date": parts[3], "subject": parts[4]})
            except Exception:
                pass

        return {
            "target": tgt,
            "is_repo": tgt in REPO_MAP,
            "definitions": refs_info["definitions"],
            "references_by_repo": refs_info["by_repo"],
            "references": refs_info["references"][:35],
            "entity_hits": entity_hits[:30],
            "linked_entities": {k: v[:18] for k, v in linked_entities.items()},
            "coupled_repos": {k: sorted(v)[:10] for k, v in sorted(coupled_repos.items(), key=lambda x: -len(x[1]))},
            "related_docs": related_docs,
            "recent_commits": commits[:18],
            "took_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    def dependency_graph(self) -> Dict[str, Any]:
        """Build firm-wide repo-to-repo coupling graph via shared domains, ports, containers, services & endpoints."""
        t0 = time.perf_counter()
        edge_reasons: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
        node_stats: Dict[str, Dict[str, Any]] = {}
        with self._connect() as con:
            for r in con.execute("SELECT repo_id, file_count FROM meta_repos ORDER BY repo_id").fetchall():
                node_stats[r["repo_id"]] = {"repo_id": r["repo_id"], "files": r["file_count"], "symbols": 0}
            for r in con.execute("SELECT repo_id, COUNT(*) AS c FROM symbols GROUP BY repo_id").fetchall():
                if r["repo_id"] in node_stats:
                    node_stats[r["repo_id"]]["symbols"] = r["c"]

            # Shared strong entities (skip noisy generic values)
            noisy = {"/api/health", "/api/me", "/api/chats", ":80", ":443", ":22", ":53"}
            groups = con.execute(
                "SELECT kind, value, GROUP_CONCAT(DISTINCT repo_id) AS repos FROM entities WHERE kind IN ('domain','port','service','container','endpoint') GROUP BY kind, value HAVING COUNT(DISTINCT repo_id) >= 2 AND COUNT(DISTINCT repo_id) <= 8"
            ).fetchall()
            for g in groups:
                val = g["value"]
                if val in noisy:
                    continue
                repos = sorted(set((g["repos"] or "").split(",")))
                label = f"{g['kind']}:{val}"
                for i in range(len(repos)):
                    for j in range(i + 1, len(repos)):
                        edge_reasons[(repos[i], repos[j])].add(label)

        edges = [
            {"source": a, "target": b, "weight": len(reasons), "shared": sorted(reasons)[:10]}
            for (a, b), reasons in sorted(edge_reasons.items(), key=lambda x: -len(x[1]))
        ]
        return {
            "nodes": list(node_stats.values()),
            "edges": edges[:80],
            "total_nodes": len(node_stats),
            "total_edges": len(edges),
            "took_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }


ENGINE = CodeIntelEngine()
