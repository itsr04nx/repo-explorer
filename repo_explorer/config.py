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
DIST_DIR = BASE_DIR / "dist"
ICONS_DIRS = [
    STATIC_DIR,
    Path("/home/ubuntu/Workspace/authelia/nginx/portal/icons"),
    Path("/home/ubuntu/Workspace/run-ui"),
    Path("/home/ubuntu/Workspace/incident-viewer/static"),
    Path("/home/ubuntu/Workspace/myai/static"),
]
AVATARS_DIR = Path("/home/ubuntu/Workspace/authelia/nginx/avatars")
LLDAP_DB_PATH = Path("/home/ubuntu/Workspace/authelia/data/lldap/users.db")
KUMA_DB_PATH = Path(os.getenv("KUMA_DB_PATH", "/home/ubuntu/Workspace/uptime-kuma/data/kuma.db"))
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
        "id": "offer-site",
        "name": "offer-site (The $0 Firm)",
        "category": "Core Webapps",
        "node": "a1 + GitHub",
        "path": "/home/ubuntu/Workspace/offer-site",
        "icon": "https://ui.rohan.run.place/brand/assets/repo/icon-128.png",
        "live_url": "https://offer.rohan.run.place/",
        "live_label": "Offer Site",
        "runtime": "Static HTML via authelia-nginx (public vhost)",
        "github_uplink": "itsr04nx/offer-site",
        "description": "Public landing page for the zero-licence internal platform offer: SSO, isolated workspaces, ML-routed AI gateway and agent workforce on free-tier infrastructure.",
    },
    {
        "id": "a1-brain",
        "name": "a1-brain (Firm Memory & Docs)",
        "category": "Docs & Memory",
        "node": "a1 + GitHub",
        "path": "/home/ubuntu/Memory",
        "icon": "https://ui.rohan.run.place/brand/assets/docs/icon-128.png",
        "live_label": "Firm Docs Portal",
        "kuma_monitor_id": 20,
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
        "icon": "https://ui.rohan.run.place/brand/assets/browser/icon-128.png",
        "live_label": "MyApps & Browser",
        "kuma_monitor_id": 18,
        "live_kuma_id": 23,
        "extra_kuma_ids": [
            ("Cloud Browser", 8),
            ("DNS & Gotos", 3),
            ("Internal Hub", 6),
        ],
        "runtime": "Docker (browser-gateway :8080) · FastAPI",
        "description": "Core SSO session orchestrator, Selkies workspace manager, dynamic Gotos DNS resolver, /whoami inspector, offboarding console, and Firm Docs viewer.",
    },
    {
        "id": "ai-gateway",
        "name": "firm-ai-gateway",
        "category": "AI & Agents",
        "node": "micro-1 (mirrored)",
        "path": "/var/lib/firm-repo-mirrors/ai-gateway",
        "icon": "https://ui.rohan.run.place/brand/assets/ai-gateway/icon-128.png",
        "live_url": "https://ai.rohan.run.place/",
        "live_label": "Firm AI Gateway",
        "kuma_monitor_id": 37,
        "runtime": "Docker (micro-1:4000) · FastAPI · OpenAI /v1 + MCP",
        "description": "Unified OpenAI-compatible AI router, multi-provider free-tier failover, Parallel Search MCP + DeepSeek web_search rollover, and virtual API key telemetry.",
    },
    {
        "id": "myai",
        "name": "firm-myai (Copilot)",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/myai",
        "icon": "https://ui.rohan.run.place/brand/assets/myai/icon-128.png",
        "live_label": "MyAI Copilot",
        "kuma_monitor_id": 41,
        "runtime": "systemd (homelab-myai :17177) · Python",
        "description": "SSO/LDAP-scoped firm AI Copilot integrating Inbox, Workspace files, Paperclip tasks, Scheduled Jobs, and AI Gateway streaming chat.",
    },
    {
        "id": "db-explorer",
        "name": "firm-db-explorer",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/db-explorer",
        "icon": "https://ui.rohan.run.place/brand/assets/db/icon-128.png",
        "live_label": "Firm DB Explorer",
        "kuma_monitor_id": 38,
        "runtime": "systemd (homelab-db-explorer :17174) · Python",
        "description": "Multi-node autodiscovered SQLite/Postgres/Redis schema inspector, query console, backup browser, and DBA control plane.",
    },
    {
        "id": "incident-viewer",
        "name": "firm-incident-viewer",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/incident-viewer",
        "icon": "https://ui.rohan.run.place/brand/assets/incidents/icon-128.png",
        "live_label": "Incident Viewer",
        "kuma_monitor_id": 40,
        "runtime": "systemd (homelab-incident-viewer :17176) · Python",
        "description": "Structured incident archive, LLDAP responder directory, Paperclip correlation, and homelab-alert-ingest explorer.",
    },
    {
        "id": "jobs",
        "name": "firm-jobs (Scheduler & Audit)",
        "category": "Core Webapps",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/jobs",
        "icon": "https://ui.rohan.run.place/brand/assets/jobs/icon-128.png",
        "live_label": "Scheduled Jobs",
        "kuma_monitor_id": 33,
        "runtime": "systemd (homelab-jobs :17172) · Python",
        "description": "Unified control plane, live audit timeline, and manual trigger runner for host systemd timers, cron jobs, and container loops.",
    },
    {
        "id": "run-ui",
        "name": "run-ui (Design System)",
        "category": "Dynamic Pages & UI",
        "node": "a1 + GitHub",
        "path": "/home/ubuntu/Workspace/run-ui",
        "icon": "https://ui.rohan.run.place/brand/assets/ui/icon-128.png",
        "live_label": "RunUI Component Gallery",
        "kuma_monitor_id": 21,
        "runtime": "Nginx Static CDN (ui.rohan.run.place)",
        "github_uplink": "r04nx/run-ui",
        "description": "Enterprise design tokens, CSS components, JS utilities, and canonical agent UI specification powering all *.rohan.run.place webapps.",
    },
    {
        "id": "firm-site",
        "name": "firm-site (rohan.run.place)",
        "category": "Dynamic Pages & UI",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/firm-site",
        "icon": "https://firm.rohan.run.place/icon-512.png",
        "live_url": "https://firm.rohan.run.place/",
        "live_label": "Firm Website",
        "kuma_monitor_id": 45,
        "runtime": "systemd (homelab-firm-site :17180) · Python + Canvas2D",
        "description": "Public lithic-engraved editorial website and interactive architecture showcase for rohan.run.place (apex 301 redirect from rohan.run.place).",
    },
    {
        "id": "authelia-sso-portal",
        "name": "authelia-sso-portal & nginx",
        "category": "Dynamic Pages & UI",
        "node": "a1 (mirrored)",
        "path": "/var/lib/firm-repo-mirrors/authelia-sso-portal",
        "icon": "https://ui.rohan.run.place/brand/assets/auth/icon-128.png",
        "live_label": "SSO App Portal",
        "kuma_monitor_id": 1,
        "runtime": "Nginx + Authelia + LLDAP Bridge (:17171)",
        "description": "Dynamic Authelia launcher portal (portal.js/portal.css), RBAC-filtered app grid, custom error pages, and Nginx forward-auth reverse proxy config.",
    },
    {
        "id": "agent-driver",
        "name": "browser-agent-driver",
        "category": "AI & Agents",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/browser/agent-driver",
        "icon": "https://ui.rohan.run.place/brand/assets/browser/icon-128.png",
        "live_label": "Browser Driver",
        "kuma_monitor_id": 8,
        "runtime": "Python Playwright + Selkies Sidecar Tools",
        "description": "Browser automation CLI tools, Playwright controllers, and runbooks deployed into isolated user/agent browser sessions.",
    },
    {
        "id": "homelab-dns-utils",
        "name": "homelab-dns-and-tls-utils",
        "category": "Infra & Automation",
        "node": "a1 (mirrored)",
        "path": "/var/lib/firm-repo-mirrors/homelab-dns-utils",
        "icon": "https://ui.rohan.run.place/brand/assets/goto/icon-128.png",
        "live_label": "DNS & TLS Hooks",
        "kuma_monitor_id": 3,
        "runtime": "Python CLI + Certbot DNSExit Hooks",
        "description": "DNSExit dynamic record updater and Let's Encrypt wildcard certificate (*.rohan.run.place) renewal/deployment scripts.",
    },
    {
        "id": "firm-config-history",
        "name": "firm-config-history (Host Audit)",
        "category": "Infra & Automation",
        "node": "a1",
        "path": "/var/lib/firm-config-history",
        "icon": "https://ui.rohan.run.place/brand/assets/cockpit/icon-128.png",
        "live_label": "Snapshot Audit",
        "kuma_monitor_id": 33,
        "runtime": "systemd timer (10m) · Secret-redacted mirror",
        "description": "Automated 10-minute git audit of Nginx, Authelia RBAC, Docker Compose files, systemd units, and /usr/local/bin/firm-* CLI scripts.",
    },
    {
        "id": "repo-explorer",
        "name": "homelab-repo-explorer",
        "category": "Dynamic Pages & UI",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/repo-explorer",
        "icon": "https://ui.rohan.run.place/brand/assets/repo/icon-128.png",
        "live_label": "Repo Explorer (Live)",
        "kuma_monitor_id": 42,
        "runtime": f"systemd (homelab-repo-explorer :{PORT}) · Python + Pygments",
        "description": "Lightweight GitHub-style code browser, commit history & blame viewer, GitHub uplink tracker, and live production dashboard.",
    },
    {
        "id": "firm-brand",
        "name": "firm-brand (Logos & Icon API)",
        "category": "Dynamic Pages & UI",
        "node": "a1",
        "path": "/home/ubuntu/Workspace/firm-brand",
        "icon": "https://ui.rohan.run.place/brand/assets/ui/icon-128.png",
        "live_label": "Brand Gallery & API",
        "live_url": "https://ui.rohan.run.place/brand/",
        "kuma_monitor_id": 21,
        "runtime": "RunUI Nginx CDN (ui.rohan.run.place/brand) · PNG/WEBP/ICO + JSON API",
        "description": "Centralized source-of-truth repository for standardized gradient-squircle logos, transparent multi-size favicons, raw source renders, and manifest.json icon API.",
    },
]

REPO_MAP = {r["id"]: r for r in REPOS_REGISTRY}

# Caches
_HEALTH_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}
_KUMA_CACHE: Dict[str, Any] = {"ts": 0.0, "by_id": {}}
_GH_CACHE: Dict[str, Any] = {}
_TREE_CACHE: Dict[str, Any] = {}
_SUMMARY_CACHE: Dict[str, Any] = {}
_SUMMARY_TTL = float(os.environ.get("REPO_EXPLORER_SUMMARY_TTL", "20"))
_USER_CACHE: Dict[str, Any] = {"ts": 0.0, "by_key": {}}
_CACHE_LOCK = threading.Lock()

