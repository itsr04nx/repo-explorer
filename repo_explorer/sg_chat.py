"""Sourcegraph Deep Search / Cody-style agentic code chat backend for repo-explorer."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .code_intel import ENGINE, is_secret_or_binary
from .config import REPO_MAP

AI_GATEWAY_URL = os.getenv("AI_GATEWAY_URL", "http://100.100.224.19:4000").rstrip("/")
GRAPHIFY_URL = os.getenv("FIRM_GRAPHIFY_URL", "http://127.0.0.1:17179").rstrip("/")

_GW_LOCK = threading.Lock()
_GW_CACHE: Dict[str, Any] = {"ts": 0.0, "by_owner": {}, "shared": ""}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "code_search",
            "description": "Sourcegraph-style code search across all 15 firm repos. Supports repo:, -repo:, file:, lang:, type:code|symbol|file|diff, case:yes, /regex/.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 30}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_symbols",
            "description": "Search AST/parsed symbol definitions (functions, classes, methods, nginx routes, constants, headings) across repos.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "repo": {"type": "string", "default": ""}, "kind": {"type": "string", "default": ""}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_references",
            "description": "Find definition(s) and all cross-repo references for a symbol, endpoint, domain, or env var name grouped by repo.",
            "parameters": {
                "type": "object",
                "properties": {"symbol": {"type": "string"}, "repo": {"type": "string", "default": ""}, "limit": {"type": "integer", "default": 50}},
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "correlate_entity",
            "description": "One-shot cross-repo correlation for any repo ID, symbol, endpoint, port, service, or env var name (defs, refs, coupled repos, endpoints, a1-brain docs, recent commits).",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string"}},
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file_slice",
            "description": "Read a line slice from any non-secret tracked file inside any of the 15 firm repositories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "repo_id": {"type": "string"},
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "default": 1},
                    "end_line": {"type": "integer", "default": 120},
                },
                "required": ["repo_id", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "graphify_query",
            "description": "BFS/DFS traversal of the unified Graphify Tree-sitter AST knowledge graph across all 15 repos.",
            "parameters": {
                "type": "object",
                "properties": {"question": {"type": "string"}, "mode": {"type": "string", "default": "bfs"}, "depth": {"type": "integer", "default": 2}},
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "graphify_shortest_path",
            "description": "Shortest dependency/call/cross-repo path between two nodes, files, symbols, or repos in Graphify.",
            "parameters": {
                "type": "object",
                "properties": {"source": {"type": "string"}, "target": {"type": "string"}},
                "required": ["source", "target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "graphify_affected",
            "description": "Compute blast radius (affected nodes grouped by repo) if a node, file, endpoint, or repo changes.",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string"}, "depth": {"type": "integer", "default": 2}},
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "graphify_god_nodes",
            "description": "Highest-degree architectural hub nodes ('god nodes') across the unified firm graph.",
            "parameters": {"type": "object", "properties": {"limit": {"type": "integer", "default": 15}}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "graphify_communities",
            "description": "List Graphify subsystem communities (clusters) or inspect members of a specific community_id.",
            "parameters": {"type": "object", "properties": {"community_id": {"type": "string", "default": ""}, "limit": {"type": "integer", "default": 20}}},
        },
    },
]


def _resolve_gw_key(user_id: str) -> str:
    now = time.time()
    with _GW_LOCK:
        if now - _GW_CACHE["ts"] < 300 and (_GW_CACHE["by_owner"] or _GW_CACHE["shared"]):
            return _GW_CACHE["by_owner"].get((user_id or "").lower().strip()) or _GW_CACHE["shared"]
    try:
        py = (
            "import json, sqlite3; "
            "c=sqlite3.connect('file:/home/ubuntu/ai-gateway/data/gateway.db?mode=ro', uri=True); "
            "print(json.dumps(c.execute('SELECT id, owner, token FROM api_keys WHERE enabled=1').fetchall()))"
        )
        raw = subprocess.check_output(
            ["sudo", "-u", "ubuntu", "ssh", "-F", "/home/ubuntu/.ssh/config", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "micro-1", "python3", "-"],
            input=py, text=True, timeout=10,
        )
        rows = json.loads(raw)
        by_owner: Dict[str, str] = {}
        shared = ""
        for kid, owner, tok in rows:
            if owner:
                by_owner[owner.lower().strip()] = tok
            if kid.startswith("user-"):
                by_owner[kid[5:].lower().strip()] = tok
            if kid == "firm-shared":
                shared = tok
            if not shared:
                shared = tok
        with _GW_LOCK:
            _GW_CACHE["by_owner"] = by_owner
            _GW_CACHE["shared"] = shared
            _GW_CACHE["ts"] = now
    except Exception:
        pass
    with _GW_LOCK:
        return _GW_CACHE["by_owner"].get((user_id or "").lower().strip()) or _GW_CACHE["shared"]


def _gw_chat(user_id: str, payload: Dict[str, Any], timeout: int = 40) -> Dict[str, Any]:
    tok = _resolve_gw_key(user_id)
    if not tok:
        raise RuntimeError("No enabled AI Gateway key available")
    req = urllib.request.Request(
        f"{AI_GATEWAY_URL}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
            "X-Caller-User": user_id or "rohan",
        },
        method="POST",
    )
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as he:
            body = he.read().decode("utf-8", errors="ignore")[:240]
            last_err = RuntimeError(f"AI Gateway HTTP {he.code}: {body}")
            if 400 <= he.code < 500:
                raise last_err
        except Exception as exc:
            last_err = exc
        if attempt == 0:
            time.sleep(0.6)
    raise last_err or RuntimeError("AI Gateway unavailable")


def _gf_get(path: str, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
    url = GRAPHIFY_URL + path
    if params:
        qs = urllib.parse.urlencode({k: v for k, v in params.items() if v not in ("", None)})
        if qs:
            url += "?" + qs
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _read_slice(repo_id: str, rel_path: str, start: int, end: int) -> Dict[str, Any]:
    rcfg = REPO_MAP.get(repo_id)
    if not rcfg:
        return {"error": f"Unknown repo: {repo_id}"}
    clean = (rel_path or "").replace("\\", "/").lstrip("/")
    if is_secret_or_binary(clean) or ".." in clean.split("/"):
        return {"error": f"Blocked or unsafe path: {clean}"}
    base = Path(rcfg["path"]).resolve()
    fp = (base / clean).resolve()
    if base not in fp.parents or not fp.is_file():
        return {"error": f"File not found: {repo_id}/{clean}"}
    lines = fp.read_text(encoding="utf-8", errors="ignore").splitlines()
    s = max(1, int(start or 1))
    e = min(len(lines), max(s, min(s + 160, int(end or s + 100))))
    numbered = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1))
    return {"repo_id": repo_id, "path": clean, "start_line": s, "end_line": e, "total_lines": len(lines), "content": numbered[:7000]}


def _exec_tool(name: str, args: Dict[str, Any], citations: Dict[Tuple[str, str, int], Dict[str, Any]]) -> Any:
    def _cite(rid: str, path: str, line: int = 1) -> None:
        if rid and path and rid in REPO_MAP and "/" not in rid:
            key = (rid, path, int(line or 1))
            if len(citations) < 20 and key not in citations:
                citations[key] = {"repo_id": rid, "path": path, "line": int(line or 1)}

    if name == "code_search":
        res = ENGINE.search(str(args.get("query") or ""), limit=int(args.get("limit") or 30))
        for m in (res.get("matches") or [])[:8]:
            _cite(m.get("repo_id", ""), m.get("path", ""), m.get("line", 1))
        for s in (res.get("symbols") or [])[:5]:
            _cite(s.get("repo_id", ""), s.get("path", ""), s.get("line", 1))
        return res
    if name == "find_symbols":
        res = ENGINE.find_symbols(q=str(args.get("query") or ""), repo=str(args.get("repo") or ""), kind=str(args.get("kind") or ""), limit=35)
        for s in (res.get("symbols") or [])[:8]:
            _cite(s.get("repo_id", ""), s.get("path", ""), s.get("line", 1))
        return res
    if name == "find_references":
        res = ENGINE.find_references(symbol=str(args.get("symbol") or ""), repo=str(args.get("repo") or ""), limit=int(args.get("limit") or 50))
        for r in (res.get("references") or [])[:10]:
            _cite(r.get("repo_id", ""), r.get("path", ""), r.get("line", 1))
        return res
    if name == "correlate_entity":
        res = ENGINE.correlate(target=str(args.get("target") or ""))
        for d in (res.get("definitions") or [])[:6]:
            _cite(d.get("repo_id", ""), d.get("path", ""), d.get("line", 1))
        for r in (res.get("references") or [])[:6]:
            _cite(r.get("repo_id", ""), r.get("path", ""), r.get("line", 1))
        return res
    if name == "read_file_slice":
        res = _read_slice(str(args.get("repo_id") or ""), str(args.get("path") or ""), int(args.get("start_line") or 1), int(args.get("end_line") or 120))
        if not res.get("error"):
            _cite(res["repo_id"], res["path"], res["start_line"])
        return res
    if name == "graphify_query":
        return _gf_get("/query", {"q": args.get("question", ""), "mode": args.get("mode", "bfs"), "depth": int(args.get("depth") or 2), "limit": 25})
    if name == "graphify_shortest_path":
        return _gf_get("/path", {"a": args.get("source", ""), "b": args.get("target", "")})
    if name == "graphify_affected":
        return _gf_get("/affected", {"target": args.get("target", ""), "depth": int(args.get("depth") or 2)})
    if name == "graphify_god_nodes":
        return _gf_get("/god_nodes", {"limit": int(args.get("limit") or 15)})
    if name == "graphify_communities":
        return _gf_get("/communities", {"id": args.get("community_id", ""), "limit": int(args.get("limit") or 20)})
    return {"error": f"Unknown tool: {name}"}


def run_sg_chat(payload: Dict[str, Any], user: Dict[str, str]) -> Tuple[int, Dict[str, Any]]:
    question = str(payload.get("message") or "").strip()
    if not question:
        return 400, {"ok": False, "error": "Message is required"}
    model = str(payload.get("model") or "firm/auto").strip() or "firm/auto"
    pinned = [r for r in (payload.get("repos") or []) if r in REPO_MAP]
    history = payload.get("history") or []
    user_id = user.get("user") or "rohan"

    scope_hint = (
        f"Pinned context repos: {', '.join('@' + r for r in pinned)}. Prioritize these repos first, while still tracing cross-repo callers/dependencies when relevant."
        if pinned else
        "Scope: ALL 15 firm repositories."
    )
    sys_prompt = (
        "You are Sourcegraph Deep Search for rohan-homelab, an agentic cross-repository code assistant powered by "
        "Sourcegraph code intelligence and the open-source Graphify (graphifyy) Tree-sitter AST knowledge graph.\n"
        f"{scope_hint}\n"
        "Instructions:\n"
        "- Always verify facts using tools (`sg` code search/refs/correlate, `read_file_slice`, and `graphify_*`) — never guess file paths, symbols, or endpoints.\n"
        "- Prefer `find_references`, `correlate_entity`, `graphify_shortest_path`, `graphify_affected`, and `graphify_god_nodes` for cross-repo questions.\n"
        "- Read the exact line slice with `read_file_slice` before explaining function internals.\n"
        "- Cite exact `repo_id/path:line` references in your Markdown answer.\n"
        "- Do not repeat identical tool calls. Write a crisp, well-structured engineering answer."
    )

    msgs: List[Dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    for h in history[-12:]:
        if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])[:4000]})
    msgs.append({"role": "user", "content": question})

    t0 = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    citations: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
    seen_calls: Set[str] = set()
    tok_in = tok_out = 0
    tool_ms = 0.0
    actual_model = model
    final_answer = ""
    wall_max = 180.0

    for step in range(100):
        if (time.perf_counter() - t0) > wall_max:
            break
        try:
            resp = _gw_chat(user_id, {
                "model": model,
                "messages": msgs,
                "tools": TOOLS,
                "tool_choice": "auto",
                "temperature": 0.15,
                "max_tokens": 1800,
            }, timeout=45)
        except Exception as exc:
            if trace:
                # Synthesize from collected evidence
                try:
                    sresp = _gw_chat(user_id, {
                        "model": "firm/fast",
                        "messages": msgs + [{"role": "user", "content": "Using ONLY the tool results above, answer the user's question concisely with exact repo/path:line citations. Do not call tools."}],
                        "temperature": 0.15,
                        "max_tokens": 1400,
                    }, timeout=30)
                    final_answer = ((sresp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                    u = sresp.get("usage") or {}
                    tok_in += int(u.get("prompt_tokens") or 0)
                    tok_out += int(u.get("completion_tokens") or 0)
                except Exception:
                    return 502, {"ok": False, "error": str(exc), "trace": trace, "citations": list(citations.values())}
                break
            return 502, {"ok": False, "error": str(exc)}

        u = resp.get("usage") or {}
        tok_in += int(u.get("prompt_tokens") or 0)
        tok_out += int(u.get("completion_tokens") or 0)
        xgw = resp.get("x_firm_gateway") or {}
        if xgw.get("model"):
            actual_model = xgw["model"]
        elif resp.get("model"):
            actual_model = resp["model"]

        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        tcs = msg.get("tool_calls") or []
        msgs.append(msg)
        if not tcs:
            final_answer = msg.get("content") or ""
            break

        for tc in tcs:
            fn = (tc.get("function") or {}).get("name") or ""
            raw_a = (tc.get("function") or {}).get("arguments") or "{}"
            try:
                args = json.loads(raw_a) if isinstance(raw_a, str) else (raw_a or {})
            except Exception:
                args = {}
            sig = f"{fn}:{json.dumps(args, sort_keys=True)}"
            if sig in seen_calls:
                res_txt = json.dumps({"note": "Duplicate call skipped — reuse previous result."})
                trace.append({"tool": fn, "args": args, "ms": 0.0})
            else:
                seen_calls.add(sig)
                tt0 = time.perf_counter()
                try:
                    ro = _exec_tool(fn, args, citations)
                    res_txt = json.dumps(ro, default=str)
                    if len(res_txt) > 8500:
                        res_txt = res_txt[:8500] + "...[truncated]"
                except Exception as exc:
                    res_txt = json.dumps({"error": str(exc)[:180]})
                dt = round((time.perf_counter() - tt0) * 1000.0, 1)
                tool_ms += dt
                trace.append({"tool": fn, "args": args, "ms": dt})
            msgs.append({"role": "tool", "tool_call_id": tc.get("id") or f"tc-{step}-{fn}", "name": fn, "content": res_txt})

    return 200, {
        "ok": True,
        "answer": final_answer or "No response generated.",
        "model": actual_model,
        "trace": trace,
        "citations": list(citations.values()),
        "tokens_in": tok_in,
        "tokens_out": tok_out,
        "tool_ms": round(tool_ms, 1),
        "total_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
