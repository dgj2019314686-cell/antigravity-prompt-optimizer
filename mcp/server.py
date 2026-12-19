#!/usr/bin/env python3
"""Zero-dependency MCP App stdio server for prompt-optimizer.

Implements JSON-RPC 2.0 over newline-delimited stdio (MCP + SEP-1865 MCP Apps)
using only the Python 3.9+ standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "skills" / "prompt-optimizer" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import prompt_optimizer as po  # noqa: E402

SERVER_NAME = "prompt-optimizer"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

APP_URI = "ui://prompt-optimizer/app.html"
APP_MIME = "text/html;profile=mcp-app"
APP_META = {"ui": {"prefersBorder": False}}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "open_prompt_optimizer",
        "title": "Prompt Optimizer",
        "description": (
            "Open the interactive Prompt Optimizer sidebar panel to refine a "
            "draft prompt with Antigravity's built-in model (Fast mode: current "
            "files + draft; Deep mode: historical conversations + current files "
            "+ draft) so the user can review, edit, and send."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft": {"type": "string", "description": "Optional initial draft prompt."},
                "mode": {"type": "string", "enum": ["fast", "deep"]},
                "style": {"type": "string", "enum": ["dev", "debug", "concise", "general"]},
                "model": {"type": "string", "enum": ["flash_lite", "flash", "pro"]},
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional initial reference file paths.",
                },
                "workspace_dir": {"type": "string", "description": "Optional workspace folder path."},
                "project_id": {"type": "string", "description": "Optional project ID for Deep mode."},
                "conversation_id": {"type": "string", "description": "Optional single conversation ID for Deep mode."},
                "all_projects": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {
                        "type": "aux_pane",
                        "title": "Prompt Optimizer",
                        "hideFloatingComposer": True,
                    },
                    {
                        "type": "global",
                        "title": "Prompt Optimizer",
                    },
                ]
            },
        },
    },
    {
        "name": "po_optimize",
        "title": "Optimize prompt (app)",
        "description": "Run Fast or Deep prompt optimization using Antigravity's built-in model.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft": {"type": "string"},
                "mode": {"type": "string", "enum": ["fast", "deep"]},
                "model": {"type": "string", "enum": ["flash_lite", "flash", "pro"]},
                "profile_id": {"type": "string"},
                "style": {"type": "string", "enum": ["dev", "debug", "concise", "general"]},
                "files": {"type": "array", "items": {"type": "string"}},
                "workspace_dir": {"type": "string"},
                "project_id": {"type": "string"},
                "all_projects": {"type": "boolean"},
                "conversation_id": {"type": "string"},
            },
            "required": ["draft"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_save_profile",
        "title": "Save custom model profile (app)",
        "description": "Add or update a custom OpenAI-compatible or Gemini model profile.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "name": {"type": "string"},
                "provider": {"type": "string", "enum": ["openai_compatible", "gemini"]},
                "base_url": {"type": "string"},
                "model": {"type": "string"},
                "api_key": {"type": "string"},
                "clear_api_key": {"type": "boolean"},
            },
            "required": ["model"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_delete_profile",
        "title": "Delete custom model profile (app)",
        "description": "Remove a saved custom model profile.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_set_mode_profiles",
        "title": "Bind Fast/Deep default model profiles (app)",
        "description": "Set default model profile IDs for Fast and Deep modes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "fast_profile": {"type": "string"},
                "deep_profile": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_test_profile",
        "title": "Test custom model connectivity (app)",
        "description": "Send a tiny ping to verify a custom model profile works.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_prepare_prompt",
        "title": "Prepare optimization prompt (app)",
        "description": "Assemble Fast or Deep meta-prompt from files and local disk history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft": {"type": "string"},
                "mode": {"type": "string", "enum": ["fast", "deep"]},
                "style": {"type": "string", "enum": ["dev", "debug", "concise", "general"]},
                "files": {"type": "array", "items": {"type": "string"}},
                "workspace_dir": {"type": "string"},
                "project_id": {"type": "string"},
                "all_projects": {"type": "boolean"},
                "conversation_id": {"type": "string"},
            },
            "required": ["draft"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_poll_result",
        "title": "Poll background optimization result (app)",
        "description": "Read the finished optimization reply from a background conversation transcript.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
            },
            "required": ["conversation_id"],
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_list_files",
        "title": "Search workspace files (app)",
        "description": "List text files under a workspace directory for the file picker.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace_dir": {"type": "string"},
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_refresh_context",
        "title": "Refresh projects and conversations (app)",
        "description": "Fetch projects and conversations for Deep mode history scope.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "all_projects": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "po_preview_history",
        "title": "Preview deep history turns (app)",
        "description": "Preview which historical turns Deep mode will reference.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "project_id": {"type": "string"},
                "all_projects": {"type": "boolean"},
                "conversation_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]


def _group_projects(conversations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in conversations:
        pid = c.get("project_id") or ""
        by_proj[pid].append(c)
    out: list[dict[str, Any]] = []
    for pid, items in by_proj.items():
        items_sorted = sorted(items, key=lambda x: x.get("update_time") or "", reverse=True)
        latest = items_sorted[0]
        out.append(
            {
                "project_id": pid,
                "conversation_count": len(items_sorted),
                "latest_title": latest.get("title") or pid[:8],
                "latest_update_time": latest.get("update_time") or "",
            }
        )
    out.sort(key=lambda x: x["latest_update_time"], reverse=True)
    return out


def _detect_default_workspace(explicit: str = "") -> str:
    if explicit and Path(explicit).expanduser().is_dir():
        return str(Path(explicit).expanduser().resolve())
    for env_key in ("ANTIGRAVITY_WORKSPACE_DIR", "PWD"):
        val = os.environ.get(env_key, "").strip()
        if val and Path(val).is_dir():
            return str(Path(val).resolve())
    cwd = Path.cwd().resolve()
    # Avoid listing giant system folders if the MCP server was spawned in home/system32.
    bad = {Path.home().resolve(), Path(os.environ.get("SystemRoot", "C:/Windows")).resolve()}
    if cwd not in bad and "system32" not in str(cwd).lower():
        return str(cwd)
    return ""


class PromptOptimizerMcpApp:
    """MCP JSON-RPC handler for Prompt Optimizer."""

    def __init__(
        self,
        brain_dir: Path,
        ui_html_path: Path,
        client: Optional[po.ConversationServiceClient] = None,
        config_path: Optional[Path] = None,
    ) -> None:
        self.brain_dir = brain_dir
        self.ui_html_path = ui_html_path
        self.client = client or po.ConversationServiceClient()
        self.config_path = config_path or po.default_config_path()

    def _read_ui_html(self) -> str:
        override = os.environ.get("AGY_PROMPT_OPTIMIZER_UI_HTML", "").strip()
        target = Path(override).expanduser() if override else self.ui_html_path
        if not target.is_file():
            raise FileNotFoundError(
                f"UI bundle not found at {target}. Run `npm run build` in ui/."
            )
        return target.read_text(encoding="utf-8")

    def _load_conversations_and_projects(
        self,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        warnings: list[str] = []
        convs: list[dict[str, Any]] = []
        if self.client.is_configured:
            try:
                convs = self.client.list_conversations(project_id=None, include_archived=True)
            except po.ConversationServiceError as exc:
                warnings.append(str(exc))
                convs = po.discover_local_conversations(
                    self.brain_dir, project_id=None, include_archived=True
                )
        else:
            convs = po.discover_local_conversations(
                self.brain_dir, project_id=None, include_archived=True
            )
        projects = _group_projects(convs)
        return convs, projects, warnings

    def _tool_open_prompt_optimizer(self, args: dict[str, Any]) -> dict[str, Any]:
        mode = str(args.get("mode") or "fast").strip().lower()
        if mode not in po.VALID_MODES:
            mode = "fast"
        style = str(args.get("style") or "dev").strip().lower()
        if style not in po.VALID_STYLES:
            style = "dev"
        model = str(args.get("model") or "").strip().lower()
        if model not in po.VALID_MODELS:
            model = po.DEFAULT_DEEP_MODEL if mode == "deep" else po.DEFAULT_FAST_MODEL

        draft = str(args.get("draft") or "")
        files = [str(f) for f in (args.get("files") or []) if str(f).strip()]
        ws_dir = _detect_default_workspace(str(args.get("workspace_dir") or ""))
        ws_files = po.list_workspace_files(Path(ws_dir), limit=35) if ws_dir else []

        all_convs, projects, warnings = self._load_conversations_and_projects()
        req_pid = str(args.get("project_id") or "").strip()
        env_pid = po.default_project_id()
        req_cid = str(args.get("conversation_id") or "").strip()
        req_all = args.get("all_projects")

        named_projects = [p for p in projects if p["project_id"]]
        if req_all is True:
            active_pid, all_projects = "", True
        elif req_pid:
            active_pid, all_projects = req_pid, False
        elif env_pid:
            active_pid, all_projects = env_pid, False
        elif named_projects:
            active_pid, all_projects = named_projects[0]["project_id"], False
        else:
            active_pid, all_projects = "", True

        scoped_convs = (
            all_convs
            if all_projects or not active_pid
            else [c for c in all_convs if c.get("project_id") == active_pid]
        )

        cfg = po.sanitize_config_for_ui(po.load_optimizer_config(self.config_path))
        structured = {
            "draft": draft,
            "mode": mode,
            "style": style,
            "model": model,
            "files": files,
            "workspaceDir": ws_dir,
            "workspaceFiles": ws_files,
            "activeProjectId": active_pid,
            "activeConversationId": req_cid,
            "allProjects": all_projects,
            "projects": projects,
            "conversations": scoped_convs[:50],
            "serviceReady": self.client.is_configured,
            "modelConfig": cfg,
            "warnings": warnings,
        }
        return {
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Opened Prompt Optimizer ({mode} mode, model={model}, "
                        f"{len(projects)} project(s), {len(all_convs)} conversation(s))."
                    ),
                }
            ],
            "structuredContent": structured,
        }

    def _tool_po_optimize(self, args: dict[str, Any]) -> dict[str, Any]:
        draft = str(args.get("draft") or "")
        mode = str(args.get("mode") or "fast").strip().lower()
        model = str(args.get("model") or "").strip().lower() or None
        profile_id = str(args.get("profile_id") or "").strip() or None
        style = str(args.get("style") or "dev").strip().lower()
        files = [str(f) for f in (args.get("files") or []) if str(f).strip()]
        ws_str = str(args.get("workspace_dir") or "").strip()
        ws = Path(ws_str).expanduser() if ws_str else None
        project_id = str(args.get("project_id") or "").strip() or None
        all_projects = bool(args.get("all_projects", False))
        conversation_id = str(args.get("conversation_id") or "").strip() or None

        res = po.optimize_prompt(
            draft=draft,
            mode=mode,
            model=model,
            style=style,
            file_paths=files,
            workspace_dir=ws,
            project_id=project_id,
            all_projects=all_projects,
            conversation_id=conversation_id,
            brain_dir=self.brain_dir,
            client=self.client,
            profile_id=profile_id,
            config_path=self.config_path,
        )
        structured = {
            "optimizedPrompt": res.optimized_prompt,
            "changeNotes": res.change_notes,
            "mode": res.mode,
            "model": res.model,
            "style": res.style,
            "elapsedSec": res.elapsed_sec,
            "usedFiles": res.used_files,
            "usedHistory": res.used_history,
            "warnings": res.warnings,
        }
        return {
            "content": [
                {
                    "type": "text",
                    "text": f"Optimized prompt in {res.elapsed_sec}s ({res.mode}, {res.model}).",
                }
            ],
            "structuredContent": structured,
        }

    def _tool_po_save_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        cfg = po.upsert_model_profile(
            args,
            config_path=self.config_path,
            clear_api_key=bool(args.get("clear_api_key", False)),
        )
        safe = po.sanitize_config_for_ui(cfg)
        return {
            "content": [{"type": "text", "text": f"Saved profile ({len(safe['profiles'])} total)."}],
            "structuredContent": {"modelConfig": safe},
        }

    def _tool_po_delete_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = str(args.get("id") or "").strip()
        cfg = po.delete_model_profile(pid, config_path=self.config_path)
        safe = po.sanitize_config_for_ui(cfg)
        return {
            "content": [{"type": "text", "text": f"Deleted profile '{pid}'."}],
            "structuredContent": {"modelConfig": safe},
        }

    def _tool_po_set_mode_profiles(self, args: dict[str, Any]) -> dict[str, Any]:
        cfg = po.set_mode_profiles(
            fast_profile=args.get("fast_profile"),
            deep_profile=args.get("deep_profile"),
            config_path=self.config_path,
        )
        safe = po.sanitize_config_for_ui(cfg)
        return {
            "content": [{"type": "text", "text": "Updated Fast/Deep default profiles."}],
            "structuredContent": {"modelConfig": safe},
        }

    def _tool_po_test_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        pid = str(args.get("id") or "").strip()
        cfg = po.load_optimizer_config(self.config_path)
        prof = next((p for p in cfg["profiles"] if p["id"] == pid), None)
        if prof is None:
            raise LookupError(f"未找到模型配置: {pid}")
        t0 = _time.perf_counter()
        reply = po.call_custom_model(prof, "请只回复 OK", timeout=20.0)
        sec = round(_time.perf_counter() - t0, 2)
        return {
            "content": [{"type": "text", "text": f"Connected in {sec}s: {reply[:40]}"}],
            "structuredContent": {"ok": True, "elapsedSec": sec, "preview": reply[:60]},
        }

    def _tool_po_prepare_prompt(self, args: dict[str, Any]) -> dict[str, Any]:
        draft = str(args.get("draft") or "")
        mode = str(args.get("mode") or "fast").strip().lower()
        style = str(args.get("style") or "dev").strip().lower()
        files = [str(f) for f in (args.get("files") or []) if str(f).strip()]
        ws_str = str(args.get("workspace_dir") or "").strip()
        ws = Path(ws_str).expanduser() if ws_str else None
        project_id = str(args.get("project_id") or "").strip() or None
        all_projects = bool(args.get("all_projects", False))
        conversation_id = str(args.get("conversation_id") or "").strip() or None

        prepared = po.prepare_optimization_prompt(
            draft=draft,
            mode=mode,
            style=style,
            file_paths=files,
            workspace_dir=ws,
            project_id=project_id,
            all_projects=all_projects,
            conversation_id=conversation_id,
            brain_dir=self.brain_dir,
            client=self.client if self.client.is_configured else None,
        )
        prepared["canServerOptimize"] = self.client.is_configured
        return {
            "content": [
                {
                    "type": "text",
                    "text": f"Prepared {mode} optimization prompt ({len(prepared['usedFiles'])} files, {len(prepared['usedHistory'])} history turns).",
                }
            ],
            "structuredContent": prepared,
        }

    def _tool_po_poll_result(self, args: dict[str, Any]) -> dict[str, Any]:
        cid = str(args.get("conversation_id") or "").strip()
        if not cid:
            raise ValueError("conversation_id is required.")
        result = po.poll_conversation_result(self.brain_dir, cid)
        return {
            "content": [{"type": "text", "text": f"Poll {cid[:8]}: {result['status']}"}],
            "structuredContent": result,
        }

    def _tool_po_list_files(self, args: dict[str, Any]) -> dict[str, Any]:
        ws_str = str(args.get("workspace_dir") or "").strip()
        ws = _detect_default_workspace(ws_str)
        query = str(args.get("query") or "")
        limit = max(1, min(100, int(args.get("limit") or 40)))
        items = po.list_workspace_files(Path(ws), query=query, limit=limit) if ws else []
        return {
            "content": [{"type": "text", "text": f"Found {len(items)} file(s)."}],
            "structuredContent": {"workspaceDir": ws, "files": items},
        }

    def _tool_po_refresh_context(self, args: dict[str, Any]) -> dict[str, Any]:
        project_id = str(args.get("project_id") or "").strip()
        all_projects = bool(args.get("all_projects", False)) or not project_id
        all_convs, projects, warnings = self._load_conversations_and_projects()
        scoped_convs = (
            all_convs
            if all_projects
            else [c for c in all_convs if c.get("project_id") == project_id]
        )
        return {
            "content": [{"type": "text", "text": f"Loaded {len(scoped_convs)} conversation(s)."}],
            "structuredContent": {
                "projects": projects,
                "conversations": scoped_convs[:50],
                "warnings": warnings,
            },
        }

    def _tool_po_preview_history(self, args: dict[str, Any]) -> dict[str, Any]:
        draft = str(args.get("draft") or "").strip()
        files = [str(f) for f in (args.get("files") or []) if str(f).strip()]
        project_id = str(args.get("project_id") or "").strip() or None
        all_projects = bool(args.get("all_projects", False)) or (project_id is None)
        conversation_id = str(args.get("conversation_id") or "").strip() or None
        turns, warnings = po.gather_history_context(
            draft=draft or "最近任务",
            brain_dir=self.brain_dir,
            client=self.client,
            project_id=project_id,
            all_projects=all_projects,
            conversation_id=conversation_id,
            file_hints=[Path(f).name for f in files],
        )
        items = [
            {
                "conversation_id": h.conversation_id,
                "title": h.title,
                "step_index": h.step_index,
                "short_time": po.format_short_time(h.created_at),
                "reason": h.reason,
                "preview": po.normalize_single_line(h.user_prompt)[:120],
            }
            for h in turns
        ]
        return {
            "content": [{"type": "text", "text": f"Previewed {len(items)} history turn(s)."}],
            "structuredContent": {"history": items, "warnings": warnings},
        }

    def handle_request(self, msg: dict[str, Any]) -> Optional[dict[str, Any]]:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if req_id is None:
            return None

        try:
            if method == "initialize":
                proto = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": proto,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                        },
                        "serverInfo": {
                            "name": SERVER_NAME,
                            "version": SERVER_VERSION,
                        },
                    },
                )

            if method == "ping":
                return self._ok(req_id, {})

            if method == "tools/list":
                return self._ok(req_id, {"tools": TOOLS})

            if method == "tools/call":
                name = str(params.get("name") or "")
                arguments = params.get("arguments") or {}
                if not isinstance(arguments, dict):
                    arguments = {}
                try:
                    result = self._dispatch_tool(name, arguments)
                except Exception as exc:
                    result = {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    }
                return self._ok(req_id, result)

            if method == "resources/list":
                return self._ok(
                    req_id,
                    {
                        "resources": [
                            {
                                "uri": APP_URI,
                                "name": "Prompt Optimizer UI",
                                "description": "Interactive sidebar UI to optimize prompts (Fast / Deep mode).",
                                "mimeType": APP_MIME,
                                "_meta": APP_META,
                            }
                        ]
                    },
                )

            if method == "resources/templates/list":
                return self._ok(req_id, {"resourceTemplates": []})

            if method == "resources/read":
                uri = str(params.get("uri") or "")
                if uri != APP_URI:
                    return self._err(req_id, -32002, f"Unknown resource URI: {uri}")
                html = self._read_ui_html()
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {
                                "uri": APP_URI,
                                "mimeType": APP_MIME,
                                "text": html,
                                "_meta": APP_META,
                            }
                        ]
                    },
                )

            return self._err(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            return self._err(req_id, -32603, f"Internal error: {exc}")

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "open_prompt_optimizer": self._tool_open_prompt_optimizer,
            "po_optimize": self._tool_po_optimize,
            "po_save_profile": self._tool_po_save_profile,
            "po_delete_profile": self._tool_po_delete_profile,
            "po_set_mode_profiles": self._tool_po_set_mode_profiles,
            "po_test_profile": self._tool_po_test_profile,
            "po_prepare_prompt": self._tool_po_prepare_prompt,
            "po_poll_result": self._tool_po_poll_result,
            "po_list_files": self._tool_po_list_files,
            "po_refresh_context": self._tool_po_refresh_context,
            "po_preview_history": self._tool_po_preview_history,
        }
        handler = handlers.get(name)
        if handler is None:
            raise LookupError(f"Unknown tool: {name}")
        return handler(args)

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }


def run_stdio_server(app: PromptOptimizerMcpApp) -> int:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    for raw_line in stdin:
        line = raw_line.decode("utf-8", errors="replace").lstrip("\ufeff").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err = app._err(None, -32700, f"Parse error: {exc}")
            stdout.write((json.dumps(err, ensure_ascii=False) + "\n").encode("utf-8"))
            stdout.flush()
            continue
        if not isinstance(msg, dict):
            continue
        resp = app.handle_request(msg)
        if resp is not None:
            payload = json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n"
            stdout.write(payload.encode("utf-8"))
            stdout.flush()
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Prompt Optimizer MCP App server.")
    parser.add_argument("--data-dir", default="", help="Optional plugin data directory.")
    parser.add_argument(
        "--brain-dir",
        default=str(po.default_brain_dir()),
        help="Path to Antigravity brain directory.",
    )
    parser.add_argument(
        "--ui-html",
        default=str(PLUGIN_ROOT / "ui" / "dist" / "app.html"),
        help="Path to self-contained MCP App HTML bundle.",
    )
    args = parser.parse_args(argv)
    server = PromptOptimizerMcpApp(
        brain_dir=Path(args.brain_dir),
        ui_html_path=Path(args.ui_html),
    )
    return run_stdio_server(server)


if __name__ == "__main__":
    raise SystemExit(main())
