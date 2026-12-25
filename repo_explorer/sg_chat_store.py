"""Persistent SQLite storage for Repo Explorer Deep Search chats & full tool traces."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(os.getenv("FIRM_SG_CHAT_DB", "/var/lib/firm-repo-explorer/chats.db"))
_LOCK = threading.Lock()


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH), timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db() -> None:
    with _LOCK:
        con = _conn()
        try:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT 'firm/auto',
                    pinned_repos_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chats_user_updated ON chats(user_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    trace_json TEXT NOT NULL DEFAULT '[]',
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    repos_json TEXT NOT NULL DEFAULT '[]',
                    tokens_in INTEGER NOT NULL DEFAULT 0,
                    tokens_out INTEGER NOT NULL DEFAULT 0,
                    tool_ms REAL NOT NULL DEFAULT 0.0,
                    total_ms REAL NOT NULL DEFAULT 0.0,
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    FOREIGN KEY (chat_id) REFERENCES chats(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_messages_chat_created ON messages(chat_id, created_at ASC);
                """
            )
            con.commit()
        finally:
            con.close()


def _auto_title(question: str) -> str:
    s = " ".join((question or "").strip().split())
    if not s:
        return "New chat"
    return s if len(s) <= 72 else (s[:69].rstrip() + "...")


def create_chat(user_id: str, title: str, model: str = "firm/auto", pinned_repos: Optional[List[str]] = None) -> Dict[str, Any]:
    init_db()
    now = time.time()
    cid = "dsc-" + uuid.uuid4().hex[:12]
    clean_title = _auto_title(title)
    repos = list(pinned_repos or [])
    with _LOCK:
        con = _conn()
        try:
            con.execute(
                "INSERT INTO chats (id, user_id, title, model, pinned_repos_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (cid, user_id or "rohan", clean_title, model or "firm/auto", json.dumps(repos), now, now),
            )
            con.commit()
        finally:
            con.close()
    return {
        "id": cid,
        "user_id": user_id or "rohan",
        "title": clean_title,
        "model": model or "firm/auto",
        "pinned_repos": repos,
        "created_at": now,
        "updated_at": now,
        "messages": [],
    }


def list_chats(user_id: str, limit: int = 80) -> List[Dict[str, Any]]:
    init_db()
    uid = user_id or "rohan"
    with _LOCK:
        con = _conn()
        try:
            rows = con.execute(
                """
                SELECT c.id, c.title, c.model, c.pinned_repos_json, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM messages m WHERE m.chat_id = c.id) AS msg_count,
                       (SELECT COUNT(*) FROM messages m WHERE m.chat_id = c.id AND m.role = 'assistant' AND m.trace_json != '[]') AS tool_turns
                FROM chats c
                WHERE c.user_id = ?
                ORDER BY c.updated_at DESC
                LIMIT ?
                """,
                (uid, max(1, min(200, int(limit or 80)))),
            ).fetchall()
        finally:
            con.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            repos = json.loads(r["pinned_repos_json"] or "[]")
        except Exception:
            repos = []
        out.append({
            "id": r["id"],
            "title": r["title"],
            "model": r["model"],
            "pinned_repos": repos,
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "msg_count": int(r["msg_count"] or 0),
            "tool_turns": int(r["tool_turns"] or 0),
        })
    return out


def get_chat(chat_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    init_db()
    cid = (chat_id or "").strip()
    if not cid:
        return None
    with _LOCK:
        con = _conn()
        try:
            c = con.execute("SELECT * FROM chats WHERE id = ? AND user_id = ?", (cid, user_id or "rohan")).fetchone()
            if not c:
                return None
            mrows = con.execute(
                "SELECT * FROM messages WHERE chat_id = ? ORDER BY created_at ASC, rowid ASC",
                (cid,),
            ).fetchall()
        finally:
            con.close()
    msgs: List[Dict[str, Any]] = []
    for m in mrows:
        def _jload(val: str) -> Any:
            try:
                return json.loads(val or "[]")
            except Exception:
                return []
        msgs.append({
            "id": m["id"],
            "role": m["role"],
            "content": m["content"],
            "model": m["model"],
            "trace": _jload(m["trace_json"]),
            "citations": _jload(m["citations_json"]),
            "repos": _jload(m["repos_json"]),
            "tokens_in": int(m["tokens_in"] or 0),
            "tokens_out": int(m["tokens_out"] or 0),
            "tool_ms": float(m["tool_ms"] or 0.0),
            "total_ms": float(m["total_ms"] or 0.0),
            "error": m["error"] or "",
            "created_at": m["created_at"],
        })
    try:
        repos = json.loads(c["pinned_repos_json"] or "[]")
    except Exception:
        repos = []
    return {
        "id": c["id"],
        "user_id": c["user_id"],
        "title": c["title"],
        "model": c["model"],
        "pinned_repos": repos,
        "created_at": c["created_at"],
        "updated_at": c["updated_at"],
        "messages": msgs,
    }


def append_message(
    chat_id: str,
    role: str,
    content: str = "",
    *,
    model: str = "",
    trace: Optional[List[Dict[str, Any]]] = None,
    citations: Optional[List[Dict[str, Any]]] = None,
    repos: Optional[List[str]] = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    tool_ms: float = 0.0,
    total_ms: float = 0.0,
    error: str = "",
    pinned_repos: Optional[List[str]] = None,
) -> Dict[str, Any]:
    init_db()
    now = time.time()
    mid = "dsm-" + uuid.uuid4().hex[:12]
    tr_s = json.dumps(trace or [], default=str)
    ci_s = json.dumps(citations or [], default=str)
    rp_s = json.dumps(repos or [], default=str)
    with _LOCK:
        con = _conn()
        try:
            exists = con.execute("SELECT 1 FROM chats WHERE id = ?", (chat_id,)).fetchone()
            if not exists:
                return {"id": mid, "created_at": now, "dropped": True}
            con.execute(
                """
                INSERT INTO messages
                (id, chat_id, role, content, model, trace_json, citations_json, repos_json,
                 tokens_in, tokens_out, tool_ms, total_ms, error, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    mid, chat_id, role, content or "", model or "",
                    tr_s, ci_s, rp_s,
                    int(tokens_in or 0), int(tokens_out or 0),
                    float(tool_ms or 0.0), float(total_ms or 0.0),
                    error or "", now,
                ),
            )
            if pinned_repos is not None:
                con.execute(
                    "UPDATE chats SET updated_at = ?, model = COALESCE(NULLIF(?, ''), model), pinned_repos_json = ? WHERE id = ?",
                    (now, model or "", json.dumps(pinned_repos), chat_id),
                )
            else:
                con.execute(
                    "UPDATE chats SET updated_at = ?, model = COALESCE(NULLIF(?, ''), model) WHERE id = ?",
                    (now, model or "", chat_id),
                )
            con.commit()
        finally:
            con.close()
    return {"id": mid, "created_at": now}


def rename_chat(chat_id: str, user_id: str, title: str) -> bool:
    init_db()
    clean = _auto_title(title)
    with _LOCK:
        con = _conn()
        try:
            cur = con.execute(
                "UPDATE chats SET title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (clean, time.time(), chat_id, user_id or "rohan"),
            )
            con.commit()
            return cur.rowcount > 0
        finally:
            con.close()


def delete_chat(chat_id: str, user_id: str) -> bool:
    init_db()
    with _LOCK:
        con = _conn()
        try:
            cur = con.execute("DELETE FROM chats WHERE id = ? AND user_id = ?", (chat_id, user_id or "rohan"))
            con.commit()
            return cur.rowcount > 0
        finally:
            con.close()
