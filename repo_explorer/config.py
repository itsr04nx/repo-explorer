"""Configuration, repository registry, and shared caches for repo-explorer."""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, List

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("homelab-repo-explorer")

HOST = os.getenv("REPO_EXPLORER_BIND", "0.0.0.0")
PORT = int(os.getenv("REPO_EXPLORER_PORT", "17178"))
BASE_DIR = Path(__file__).resolve().parent.parent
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
        "health_url": "https://internal.rohan.run.place/docs",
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
        "health_url": "http://172.30.0.4:8080/health",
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
        "health_url": "https://ui.rohan.run.place/run-ui-loader.css",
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
        "health_url": "https://auth.rohan.run.place/api/health",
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
        "health_url": "http://172.30.0.4:8080/health",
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
        "health_url": "http://172.30.0.4:8080/health",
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

