"""Sourcegraph Deep Search / Cody-style agentic code chat backend for repo-explorer.

Supports:
- Persistent SQLite chat storage with full tool inputs/outputs per user (sg_chat_store)
- Real-time SSE streaming (tool_start, tool_end, status, meta, answer, error)
- Automatic healthy-tier fallback chain when a requested model/pool hits quota or 502
- Non-streaming JSON compatibility for POST /api/intel/chat
"""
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
from typing import Any, Callable, Dict, Generator, List, Optional, Set, Tuple

from .code_intel import ENGINE, is_secret_or_binary
from .config import REPO_MAP
from . import sg_chat_store as store

AI_GATEWAY_URL = os.getenv("AI_GATEWAY_URL", "http://100.100.224.19:4000").rstrip("/")
GRAPHIFY_URL = os.getenv("FIRM_GRAPHIFY_URL", "http://127.0.0.1:17179").rstrip("/")

_GW_LOCK = threading.Lock()
_GW_CACHE: Dict[str, Any] = {"ts": 0.0, "by_owner": {}, "shared": ""}
_TIER_HEALTH: Dict[str, float] = {}  # tier -> timestamp when it failed (skip temporarily for 5 min)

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


def _model_candidates(requested: str) -> List[str]:
    req = (requested or "firm/auto").strip() or "firm/auto"
    base_fallbacks = ["firm/fast", "firm/coding", "firm/reasoning", "firm/auto"]
    ordered = [req]
    for m in base_fallbacks:
        if m not in ordered:
            ordered.append(m)
    # Deprioritize tiers that recently failed with 502/429/timeout (5 min TTL) so new chats don't stall for 60s+
    now = time.time()
    healthy = [m for m in ordered if (now - _TIER_HEALTH.get(m, 0.0)) > 300.0]
    cooling = [m for m in ordered if m not in healthy]
    return healthy + cooling


def _gw_chat_once(user_id: str, payload: Dict[str, Any], timeout: int = 35) -> Dict[str, Any]:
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
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as he:
        body = he.read().decode("utf-8", errors="ignore")[:320]
        raise RuntimeError(f"AI Gateway HTTP {he.code}: {body}")


def _gw_chat_with_fallback(
    user_id: str,
    model: str,
    payload: Dict[str, Any],
    timeout: int = 22,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[Dict[str, Any], str]:
    cands = _model_candidates(model)
    errors: List[str] = []
    for idx, cand in enumerate(cands):
        p = dict(payload)
        p["model"] = cand
        if idx > 0 and on_status:
            on_status(f"Switching to {cand}…")
        elif cand != model and on_status:
            on_status(f"{model} cooling down — using {cand}…")
        try:
            resp = _gw_chat_once(user_id, p, timeout=timeout)
            _TIER_HEALTH.pop(cand, None)
            return resp, cand
        except Exception as exc:
            err_s = str(exc)
            _TIER_HEALTH[cand] = time.time()
            errors.append(f"{cand}: {err_s[:140]}")
            if "HTTP 401" in err_s or "HTTP 403" in err_s:
                raise
            time.sleep(0.15)
    raise RuntimeError("All AI Gateway tiers failed — " + " | ".join(errors[-3:]))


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
    req_end = int(end or s + 100)
    if req_end < s:
        req_end = s + 80
    e = min(len(lines), max(s, min(s + 120, req_end)))
    numbered = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1))
    return {"repo_id": repo_id, "path": clean, "start_line": s, "end_line": e, "total_lines": len(lines), "content": numbered[:5000]}


def _tool_summary(name: str, args: Dict[str, Any]) -> str:
    if name == "code_search":
        return str(args.get("query") or "")
    if name == "find_symbols":
        r = args.get("repo")
        return (f"@{r} " if r else "") + str(args.get("query") or "")
    if name == "find_references":
        r = args.get("repo")
        return (f"@{r} " if r else "") + str(args.get("symbol") or "")
    if name == "correlate_entity":
        return str(args.get("target") or "")
    if name == "read_file_slice":
        return f"{args.get('repo_id','')}/{args.get('path','')}:{args.get('start_line',1)}-{args.get('end_line',120)}"
    if name == "graphify_query":
        return str(args.get("question") or "")
    if name == "graphify_shortest_path":
        return f"{args.get('source','')} -> {args.get('target','')}"
    if name == "graphify_affected":
        return f"{args.get('target','')} (depth {args.get('depth',2)})"
    if name == "graphify_god_nodes":
        return f"top {args.get('limit',15)} hubs"
    if name == "graphify_communities":
        cid = args.get("community_id")
        return f"community {cid}" if cid else f"list (limit {args.get('limit',20)})"
    return json.dumps(args or {}, default=str)[:80]


def _result_brief(name: str, obj: Any) -> str:
    if isinstance(obj, dict):
        if obj.get("error"):
            return f"error: {str(obj['error'])[:90]}"
        if name == "code_search":
            return f"{len(obj.get('matches') or [])} match(es), {len(obj.get('symbols') or [])} symbol(s)"
        if name == "find_symbols":
            return f"{len(obj.get('symbols') or [])} symbol(s)"
        if name == "find_references":
            return f"{len(obj.get('definitions') or [])} def(s), {len(obj.get('references') or [])} ref(s)"
        if name == "correlate_entity":
            return f"{len(obj.get('definitions') or [])} def(s), {len(obj.get('references') or [])} ref(s), {len(obj.get('coupled_repos') or [])} coupled"
        if name == "read_file_slice":
            return f"lines {obj.get('start_line')}-{obj.get('end_line')} of {obj.get('total_lines')}"
        if name == "graphify_query":
            return f"{len(obj.get('nodes') or [])} node(s), {len(obj.get('edges') or [])} edge(s)"
        if name == "graphify_shortest_path":
            hops = obj.get("hops")
            return f"{hops} hop(s)" if hops is not None else f"{len(obj.get('path') or [])} node(s)"
        if name == "graphify_affected":
            return f"{obj.get('total_affected', len(obj.get('affected') or []))} affected node(s)"
        if name == "graphify_god_nodes":
            return f"{len(obj.get('god_nodes') or obj.get('nodes') or [])} hub(s)"
        if name == "graphify_communities":
            return f"{len(obj.get('communities') or obj.get('members') or [])} item(s)"
    return "ok"


def _compact_result(obj: Any, limit: int = 4200) -> str:
    txt = json.dumps(obj, indent=2, default=str) if not isinstance(obj, str) else obj
    if len(txt) > limit:
        return txt[:limit] + f"\n... [truncated {len(txt) - limit} chars]"
    return txt


def _exec_tool(name: str, args: Dict[str, Any], citations: Dict[Tuple[str, str, int], Dict[str, Any]]) -> Any:
    def _cite(rid: str, path: str, line: int = 1) -> None:
        if rid and path and rid in REPO_MAP and "/" not in rid:
            key = (rid, path, int(line or 1))
            if len(citations) < 25 and key not in citations:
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


def _compact_for_llm(obj: Any, limit: int = 2800) -> str:
    txt = json.dumps(obj, default=str)
    if len(txt) > limit:
        return txt[:limit] + "...[truncated]"
    return txt


def _prune_msgs(msgs: List[Dict[str, Any]], keep_recent_tools: int = 5) -> List[Dict[str, Any]]:
    """Keep system + user + recent tool payloads intact while compacting older tool outputs to stay fast & avoid 429s."""
    tool_idxs = [i for i, m in enumerate(msgs) if m.get("role") == "tool"]
    if len(tool_idxs) <= keep_recent_tools:
        return msgs
    old_set = set(tool_idxs[:-keep_recent_tools])
    out: List[Dict[str, Any]] = []
    for i, m in enumerate(msgs):
        if i in old_set:
            c = str(m.get("content") or "")
            if len(c) > 280:
                m2 = dict(m)
                m2["content"] = c[:260] + " ...[compacted]"
                out.append(m2)
                continue
        out.append(m)
    return out


def _ultra_compact_evidence(msgs: List[Dict[str, Any]], question: str) -> List[Dict[str, Any]]:
    """Build a <4,500-token evidence digest so even small-ITPM Groq models (gpt-oss-20b) can synthesize reliably."""
    snippets: List[str] = []
    for m in msgs:
        if m.get("role") == "tool":
            name = m.get("name") or "tool"
            c = str(m.get("content") or "")[:900]
            snippets.append(f"[{name}] {c}")
    joined = "\n\n".join(snippets[-8:])[:12000]
    return [
        {"role": "system", "content": "Answer concisely using ONLY the code evidence provided. Cite exact `repo_id/path:line` references in Markdown."},
        {"role": "user", "content": f"Question: {question}\n\nEvidence:\n{joined}\n\nWrite a clear, complete Markdown answer now. Do NOT call tools."},
    ]


def _extract_content(resp: Dict[str, Any]) -> str:
    msg = (resp.get("choices") or [{}])[0].get("message") or {}
    txt = str(msg.get("content") or "").strip()
    if txt:
        return txt
    rc = str(msg.get("reasoning_content") or "").strip()
    return rc


def _synthesize_final(
    user_id: str,
    msgs: List[Dict[str, Any]],
    preferred: str = "firm/fast",
    question: str = "",
) -> Tuple[str, str, int, int]:
    """Guarantee a non-empty final answer from collected tool evidence across fallback tiers."""
    synth_msgs = _prune_msgs(msgs, keep_recent_tools=6) + [{
        "role": "user",
        "content": (
            "Now write a clear, complete, well-structured Markdown answer to the original question "
            "using ONLY the tool results collected above. Cite exact `repo_id/path:line` references. "
            "Do NOT call any tools."
        ),
    }]
    last_err = ""
    # First try normal pruned context, then ultra-compact Groq-sized digest
    attempts = [synth_msgs]
    if question:
        attempts.append(_ultra_compact_evidence(msgs, question))
    for msg_set in attempts:
        for tier in _model_candidates(preferred):
            try:
                resp = _gw_chat_once(user_id, {
                    "model": tier,
                    "messages": msg_set,
                    "temperature": 0.15,
                    "max_tokens": 1600,
                }, timeout=32)
                txt = _extract_content(resp)
                if txt:
                    u = resp.get("usage") or {}
                    xgw = resp.get("x_firm_gateway") or {}
                    m_used = xgw.get("model") or resp.get("model") or tier
                    return txt, m_used, int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
            except Exception as exc:
                last_err = str(exc)[:180]
                time.sleep(0.15)
    raise RuntimeError(f"Synthesis returned empty across all tiers. {last_err}")


def _sse_event(ev: str, data: Dict[str, Any]) -> bytes:
    return f"event: {ev}\ndata: {json.dumps(data, default=str)}\n\n".encode("utf-8")


def stream_sg_chat(payload: Dict[str, Any], user: Dict[str, str]) -> Generator[bytes, None, None]:
    question = str(payload.get("message") or "").strip()
    if not question:
        yield _sse_event("error", {"ok": False, "error": "Message is required"})
        return

    model = str(payload.get("model") or "firm/auto").strip() or "firm/auto"
    pinned = [r for r in (payload.get("repos") or []) if r in REPO_MAP]
    user_id = user.get("user") or "rohan"
    chat_id = str(payload.get("chat_id") or "").strip()

    # Load or create persistent chat
    chat_obj = store.get_chat(chat_id, user_id) if chat_id else None
    if not chat_obj:
        chat_obj = store.create_chat(user_id, question, model=model, pinned_repos=pinned)
        chat_id = chat_obj["id"]

    # Build conversation history from DB (authoritative) or request fallback
    history: List[Dict[str, str]] = []
    if chat_obj.get("messages"):
        for m in chat_obj["messages"][-12:]:
            if m.get("role") in ("user", "assistant") and m.get("content"):
                history.append({"role": m["role"], "content": str(m["content"])[:4000]})
    else:
        for h in (payload.get("history") or [])[-12:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                history.append({"role": h["role"], "content": str(h["content"])[:4000]})

    # Persist user turn right away so even interrupted runs are saved
    user_msg = store.append_message(
        chat_id, "user", question, model=model, repos=pinned, pinned_repos=pinned
    )
    yield _sse_event("meta", {
        "chat_id": chat_id,
        "title": chat_obj["title"],
        "user_msg_id": user_msg["id"],
        "model": model,
    })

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
        "- Always verify facts using tools (`code_search`, `find_symbols`, `find_references`, `correlate_entity`, `read_file_slice`, and `graphify_*`) — never guess file paths, symbols, or endpoints.\n"
        "- Prefer `find_references`, `correlate_entity`, `graphify_shortest_path`, `graphify_affected`, and `graphify_god_nodes` for cross-repo questions.\n"
        "- Read the exact line slice with `read_file_slice` before explaining function internals.\n"
        "- Cite exact `repo_id/path:line` references in your Markdown answer.\n"
        "- Do not repeat identical tool calls. Aim to gather evidence efficiently in 4-8 focused tool calls, then write a crisp, well-structured engineering answer."
    )

    msgs: List[Dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    msgs.extend(history)
    msgs.append({"role": "user", "content": question})

    t0 = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    citations: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
    seen_calls: Set[str] = set()
    tok_in = tok_out = 0
    tool_ms = 0.0
    actual_model = model
    active_tier = model
    final_answer = ""
    wall_max = 180.0
    status_msgs: List[str] = []
    nudged = False

    def _push_status(txt: str) -> None:
        status_msgs.append(txt)

    for step in range(100):
        if (time.perf_counter() - t0) > wall_max:
            yield _sse_event("status", {"text": "Time budget reached — synthesizing final answer…"})
            break
        if len(trace) >= 10 and not nudged:
            nudged = True
            msgs.append({
                "role": "system",
                "content": "You have already gathered substantial tool evidence. If you have enough to answer, write your final cited Markdown answer now instead of calling more search tools.",
            })
        yield _sse_event("status", {"text": f"Reasoning with {active_tier}…" if step == 0 else f"Analyzing tool output ({len(trace)} tool{'s' if len(trace) != 1 else ''} used)…"})
        status_msgs.clear()
        # Run LLM call on a worker thread so we can emit SSE keepalive pings every 8s
        _res_box: Dict[str, Any] = {}
        def _do_llm() -> None:
            try:
                _res_box["resp"], _res_box["tier"] = _gw_chat_with_fallback(
                    user_id,
                    active_tier,
                    {
                        "messages": _prune_msgs(msgs, keep_recent_tools=5),
                        "tools": TOOLS,
                        "tool_choice": "auto",
                        "temperature": 0.15,
                        "max_tokens": 1800,
                    },
                    timeout=24,
                    on_status=_push_status,
                )
            except Exception as _e:
                _res_box["err"] = _e

        _th = threading.Thread(target=_do_llm, daemon=True)
        _th.start()
        _sent_sm = 0
        while _th.is_alive():
            _th.join(timeout=2.0)
            while _sent_sm < len(status_msgs):
                yield _sse_event("status", {"text": status_msgs[_sent_sm]})
                _sent_sm += 1
            if _th.is_alive():
                yield b": keepalive\n\n"
        while _sent_sm < len(status_msgs):
            yield _sse_event("status", {"text": status_msgs[_sent_sm]})
            _sent_sm += 1

        try:
            if "err" in _res_box:
                raise _res_box["err"]
            resp, used_tier = _res_box["resp"], _res_box["tier"]
            active_tier = used_tier
        except Exception as exc:
            err_msg = str(exc)
            if trace:
                yield _sse_event("status", {"text": "Synthesizing answer from collected tool evidence…"})
                try:
                    final_answer, actual_model, si, so = _synthesize_final(user_id, msgs, preferred="firm/fast", question=question)
                    tok_in += si
                    tok_out += so
                except Exception as sexc:
                    err_msg = f"{err_msg} | {sexc}"
                    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    am = store.append_message(
                        chat_id, "assistant", "", model=actual_model, trace=trace,
                        citations=list(citations.values()), tokens_in=tok_in, tokens_out=tok_out,
                        tool_ms=round(tool_ms, 1), total_ms=total_ms, error=err_msg,
                    )
                    yield _sse_event("error", {
                        "ok": False, "chat_id": chat_id, "assistant_msg_id": am["id"],
                        "error": err_msg, "trace": trace, "citations": list(citations.values()),
                        "tool_ms": round(tool_ms, 1), "total_ms": total_ms,
                    })
                    return
                break
            total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            am = store.append_message(
                chat_id, "assistant", "", model=actual_model, trace=trace,
                citations=list(citations.values()), total_ms=total_ms, error=err_msg,
            )
            yield _sse_event("error", {
                "ok": False, "chat_id": chat_id, "assistant_msg_id": am["id"],
                "error": err_msg, "trace": trace, "citations": list(citations.values()),
                "total_ms": total_ms,
            })
            return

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
            final_answer = _extract_content(resp)
            if final_answer:
                break
            if trace:
                yield _sse_event("status", {"text": "Empty response from model — synthesizing final answer…"})
                try:
                    final_answer, actual_model, si, so = _synthesize_final(user_id, msgs, preferred="firm/fast", question=question)
                    tok_in += si
                    tok_out += so
                except Exception:
                    pass
                break
            continue

        for tc in tcs:
            fn = (tc.get("function") or {}).get("name") or ""
            raw_a = (tc.get("function") or {}).get("arguments") or "{}"
            try:
                args = json.loads(raw_a) if isinstance(raw_a, str) else (raw_a or {})
            except Exception:
                args = {}
            summary = _tool_summary(fn, args)
            idx = len(trace)
            yield _sse_event("tool_start", {
                "index": idx, "tool": fn, "args": args, "summary": summary,
            })
            sig = f"{fn}:{json.dumps({k: v for k, v in args.items() if k != 'limit'}, sort_keys=True)}"
            if sig in seen_calls:
                res_txt = json.dumps({"note": "Duplicate call skipped — reuse previous result."})
                entry = {
                    "index": idx, "tool": fn, "args": args, "summary": summary,
                    "status": "cached", "brief": "duplicate skipped", "result": "Duplicate call skipped — reused previous result.",
                    "error": "", "ms": 0.0,
                }
            else:
                seen_calls.add(sig)
                tt0 = time.perf_counter()
                err_s = ""
                status_s = "ok"
                brief_s = "ok"
                res_preview = ""
                try:
                    ro = _exec_tool(fn, args, citations)
                    res_txt = _compact_for_llm(ro, limit=1800)
                    if isinstance(ro, dict) and ro.get("error"):
                        status_s = "error"
                        err_s = str(ro.get("error"))[:240]
                    brief_s = _result_brief(fn, ro)
                    res_preview = _compact_result(ro, limit=4200)
                except Exception as exc:
                    status_s = "error"
                    err_s = str(exc)[:240]
                    brief_s = f"error: {err_s[:80]}"
                    res_txt = json.dumps({"error": err_s})
                    res_preview = res_txt
                dt = round((time.perf_counter() - tt0) * 1000.0, 1)
                tool_ms += dt
                entry = {
                    "index": idx, "tool": fn, "args": args, "summary": summary,
                    "status": status_s, "brief": brief_s, "result": res_preview,
                    "error": err_s, "ms": dt,
                }
            trace.append(entry)
            yield _sse_event("tool_end", {**entry, "citations": list(citations.values())})
            msgs.append({"role": "tool", "tool_call_id": tc.get("id") or f"tc-{step}-{fn}", "name": fn, "content": res_txt})

        # Break runaway small-model loops (e.g. repeated malformed/duplicate args) without capping real multi-step work
        err_or_dup = sum(1 for t in trace if t.get("status") in ("error", "cached"))
        if err_or_dup >= 3 and sum(1 for t in trace if t.get("status") == "ok") >= 4:
            yield _sse_event("status", {"text": "Repeated malformed/duplicate tool calls — synthesizing answer from valid evidence…"})
            break

    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    if not final_answer.strip() and trace:
        yield _sse_event("status", {"text": "Finalizing answer from tool evidence…"})
        try:
            final_answer, actual_model, si, so = _synthesize_final(user_id, msgs, preferred="firm/fast", question=question)
            tok_in += si
            tok_out += so
        except Exception:
            pass
    cites_list = list(citations.values())
    ans = final_answer.strip() or "No response generated."
    am = store.append_message(
        chat_id, "assistant", ans, model=actual_model, trace=trace,
        citations=cites_list, tokens_in=tok_in, tokens_out=tok_out,
        tool_ms=round(tool_ms, 1), total_ms=total_ms,
    )
    yield _sse_event("answer", {
        "ok": True,
        "chat_id": chat_id,
        "title": chat_obj["title"],
        "assistant_msg_id": am["id"],
        "answer": ans,
        "model": actual_model,
        "requested_model": model,
        "fallback_used": active_tier != model,
        "trace": trace,
        "citations": cites_list,
        "tokens_in": tok_in,
        "tokens_out": tok_out,
        "tool_ms": round(tool_ms, 1),
        "total_ms": total_ms,
    })


def run_sg_chat(payload: Dict[str, Any], user: Dict[str, str]) -> Tuple[int, Dict[str, Any]]:
    """Non-streaming compatibility wrapper for POST /api/intel/chat."""
    last_data: Dict[str, Any] = {"ok": False, "error": "No result produced"}
    for raw in stream_sg_chat(payload, user):
        txt = raw.decode("utf-8", errors="ignore")
        ev = ""
        data_line = ""
        for ln in txt.splitlines():
            if ln.startswith("event: "):
                ev = ln[7:].strip()
            elif ln.startswith("data: "):
                data_line = ln[6:]
        if ev in ("answer", "error") and data_line:
            try:
                last_data = json.loads(data_line)
            except Exception:
                pass
            if ev == "error":
                return 200 if last_data.get("chat_id") else 502, last_data
    return 200, last_data
