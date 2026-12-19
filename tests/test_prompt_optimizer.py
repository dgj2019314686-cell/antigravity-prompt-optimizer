import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "skills" / "prompt-optimizer" / "scripts"
MCP_DIR = REPO_ROOT / "mcp"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(MCP_DIR))

import prompt_optimizer as po  # noqa: E402
import server as mcp_server  # noqa: E402


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


class _FakeConversationClient(po.ConversationServiceClient):
    """In-memory mock of ConversationService for deterministic unit tests."""

    def __init__(self, brain_dir: Path, conversations: list[dict[str, Any]], reply_text: str) -> None:
        super().__init__(ls_address="127.0.0.1:9999", csrf_token="test-token")
        self.brain_dir = brain_dir
        self._conversations = conversations
        self._reply_text = reply_text
        self.created_payloads: list[dict[str, Any]] = []
        self.deleted_ids: list[str] = []

    def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if method == "ListConversations":
            pid = payload.get("projectId")
            items = [
                {
                    "id": c["conversation_id"],
                    "metadata": {"projectId": c.get("project_id", ""), "tags": []},
                    "annotations": {"title": c.get("title", ""), "archived": False},
                    "state": {"updateTime": c.get("update_time", "")},
                }
                for c in self._conversations
                if not pid or c.get("project_id") == pid
            ]
            return {"conversations": items}
        if method == "CreateConversation":
            self.created_payloads.append(payload)
            cid = "ephemeral-temp-001"
            tp = self.brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
            _write_jsonl(
                tp,
                [
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "content": self._reply_text,
                    }
                ],
            )
            return {"conversation": {"id": cid}}
        if method == "GetConversation":
            return {"state": {"runState": "RUN_STATE_IDLE"}}
        if method == "DeleteConversation":
            self.deleted_ids.append(payload["conversationId"])
            return {}
        raise AssertionError(f"Unexpected RPC method: {method}")


class TestCoreOptimizer(unittest.TestCase):
    def test_parse_optimizer_output(self) -> None:
        raw = (
            "<OPTIMIZED_PROMPT>\n请给登录页添加暗黑模式切换，并用 localStorage 持久化。\n</OPTIMIZED_PROMPT>\n"
            "<CHANGE_NOTES>\n- 补充了持久化要求\n- 明确了作用页面\n</CHANGE_NOTES>"
        )
        opt, notes = po.parse_optimizer_output(raw)
        self.assertEqual(opt, "请给登录页添加暗黑模式切换，并用 localStorage 持久化。")
        self.assertEqual(notes, ["补充了持久化要求", "明确了作用页面"])

    def test_read_file_contexts_skips_binary_and_truncates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            text_f = ws / "app.py"
            text_f.write_text("print('hello')\n" * 500, encoding="utf-8")
            bin_f = ws / "icon.png"
            bin_f.write_bytes(b"\x89PNG\r\n\x00\x00binary")

            snippets, warnings = po.read_file_contexts(
                ["app.py", "icon.png", "missing.txt"],
                workspace_dir=ws,
                max_file_chars=400,
            )
            self.assertEqual(len(snippets), 1)
            self.assertTrue(snippets[0].truncated)
            self.assertEqual(snippets[0].display_name, "app.py")
            self.assertEqual(len(warnings), 2)

            listed = po.list_workspace_files(ws, query="app")
            self.assertEqual([x["rel"] for x in listed], ["app.py"])

    def test_fast_vs_deep_mode_and_ephemeral_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brain = root / "brain"
            ws = root / "ws"
            ws.mkdir()
            (ws / "auth.py").write_text("def login(user, pw): pass\n", encoding="utf-8")

            # Historical conversation in proj-1
            _write_jsonl(
                brain / "conv-hist-1" / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-12-18T10:00:00Z",
                        "content": "<USER_REQUEST>\n我们之前决定登录模块统一使用 JWT 鉴权\n</USER_REQUEST>",
                    },
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "content": "好的，已按 JWT + 刷新令牌方案规划登录认证。",
                    },
                ],
            )
            convs = [
                {
                    "conversation_id": "conv-hist-1",
                    "project_id": "proj-1",
                    "title": "登录认证方案",
                    "update_time": "2026-12-18T10:05:00Z",
                }
            ]
            reply = (
                "<OPTIMIZED_PROMPT>\n基于 JWT 鉴权方案完善 auth.py 的登录校验与错误处理。\n</OPTIMIZED_PROMPT>\n"
                "<CHANGE_NOTES>\n- 延续了历史对话中的 JWT 方案\n- 明确了目标文件 auth.py\n</CHANGE_NOTES>"
            )
            fake = _FakeConversationClient(brain, convs, reply)

            # Fast mode: uses flash_lite, reads file, does NOT include history
            fast_res = po.optimize_prompt(
                draft="帮我改一下登录逻辑",
                mode="fast",
                file_paths=["auth.py"],
                workspace_dir=ws,
                project_id="proj-1",
                brain_dir=brain,
                client=fake,
            )
            self.assertEqual(fast_res.model, "flash_lite")
            self.assertEqual(len(fast_res.used_files), 1)
            self.assertEqual(len(fast_res.used_history), 0)
            self.assertEqual(fake.deleted_ids, ["ephemeral-temp-001"])
            self.assertNotIn("相关历史对话上下文", fake.created_payloads[-1]["prompt"][0]["text"])

            # Deep mode: uses flash, includes both file AND semantic history
            deep_res = po.optimize_prompt(
                draft="帮我改一下登录鉴权逻辑",
                mode="deep",
                file_paths=["auth.py"],
                workspace_dir=ws,
                project_id="proj-1",
                brain_dir=brain,
                client=fake,
            )
            self.assertEqual(deep_res.model, "flash")
            self.assertEqual(len(deep_res.used_files), 1)
            self.assertGreaterEqual(len(deep_res.used_history), 1)
            self.assertIn("JWT", fake.created_payloads[-1]["prompt"][0]["text"])
            self.assertEqual(len(fake.deleted_ids), 2)

            # Short draft rejected
            with self.assertRaises(ValueError):
                po.optimize_prompt(draft="hi", brain_dir=brain, client=fake)

    def test_custom_model_profiles_and_http_providers(self) -> None:
        class _FakeResp:
            def __init__(self, body: dict[str, Any]) -> None:
                self._raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            def read(self) -> bytes:
                return self._raw
            def __enter__(self) -> "_FakeResp":
                return self
            def __exit__(self, *args: Any) -> None:
                return None

        class _FakeOpener:
            def __init__(self, reply_body: dict[str, Any]) -> None:
                self.reply_body = reply_body
                self.last_url = ""
                self.last_headers: dict[str, str] = {}
            def open(self, req: Any, timeout: float = 30.0) -> _FakeResp:
                self.last_url = req.full_url
                self.last_headers = dict(req.header_items())
                return _FakeResp(self.reply_body)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            brain = root / "brain"

            # Save OpenAI-compatible & Gemini profiles
            po.upsert_model_profile(
                {
                    "name": "DeepSeek Chat",
                    "provider": "openai_compatible",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key": "sk-secret12345678",
                },
                config_path=cfg_path,
            )
            cfg = po.upsert_model_profile(
                {
                    "name": "Gemini Flash",
                    "provider": "gemini",
                    "model": "gemini-2.5-flash",
                    "api_key": "AIzaSyTestKey9999",
                },
                config_path=cfg_path,
            )
            self.assertEqual(len(cfg["profiles"]), 2)

            # Sanitized output hides raw API keys
            safe = po.sanitize_config_for_ui(cfg)
            self.assertNotIn("api_key", safe["profiles"][0])
            self.assertEqual(safe["profiles"][0]["api_key_preview"], "sk-s••••5678")

            # Editing without api_key preserves stored secret
            po.upsert_model_profile(
                {
                    "id": "deepseek-chat",
                    "name": "DeepSeek V3",
                    "provider": "openai_compatible",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key": "",
                },
                config_path=cfg_path,
            )
            reloaded = po.load_optimizer_config(cfg_path)
            self.assertEqual(reloaded["profiles"][0]["api_key"], "sk-secret12345678")

            # Bind Fast & Deep defaults
            po.set_mode_profiles("deepseek-chat", "gemini-flash", config_path=cfg_path)
            reloaded = po.load_optimizer_config(cfg_path)
            self.assertEqual(reloaded["fast_profile"], "deepseek-chat")
            self.assertEqual(reloaded["deep_profile"], "gemini-flash")

            # Test OpenAI-compatible optimize_prompt routing (zero ConversationService needed!)
            fake_oa = _FakeOpener(
                {
                    "choices": [
                        {
                            "message": {
                                "content": "<OPTIMIZED_PROMPT>\n精修后的 DeepSeek 提示词\n</OPTIMIZED_PROMPT>\n<CHANGE_NOTES>\n- 补充了边界条件\n</CHANGE_NOTES>"
                            }
                        }
                    ]
                }
            )
            offline_cs = po.ConversationServiceClient(ls_address="", csrf_token="")
            res_oa = po.optimize_prompt(
                draft="帮我写个登录接口",
                mode="fast",
                profile_id="deepseek-chat",
                config_path=cfg_path,
                brain_dir=brain,
                client=offline_cs,
                http_opener=fake_oa,  # type: ignore[arg-type]
            )
            self.assertEqual(res_oa.optimized_prompt, "精修后的 DeepSeek 提示词")
            self.assertEqual(res_oa.model, "DeepSeek V3")
            self.assertTrue(fake_oa.last_url.endswith("/chat/completions"))

            # Test Gemini REST provider
            fake_gem = _FakeOpener(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": "<OPTIMIZED_PROMPT>\n精修后的 Gemini 提示词\n</OPTIMIZED_PROMPT>"
                                    }
                                ]
                            }
                        }
                    ]
                }
            )
            res_gem = po.optimize_prompt(
                draft="帮我写个登录接口",
                mode="fast",
                profile_id="gemini-flash",
                config_path=cfg_path,
                brain_dir=brain,
                client=offline_cs,
                http_opener=fake_gem,  # type: ignore[arg-type]
            )
            self.assertEqual(res_gem.optimized_prompt, "精修后的 Gemini 提示词")
            self.assertIn("models/gemini-2.5-flash:generateContent", fake_gem.last_url)

            # Deleting bound profile resets default back to builtin
            po.delete_model_profile("deepseek-chat", config_path=cfg_path)
            after_del = po.load_optimizer_config(cfg_path)
            self.assertEqual(after_del["fast_profile"], "builtin")


class TestMcpServerAndManifest(unittest.TestCase):
    ALLOWED_KEYS = {
        "name", "description", "logo", "suggestedPrompts", "displayName",
        "version", "author", "homepage", "repository", "disabled",
    }
    RESTRICTED_PREFIXES = ("antigravity-", "gemini-", "claude-", "cursor-")

    def test_mcp_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brain = root / "brain"
            ui_html = root / "app.html"
            ui_html.write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
            fake = _FakeConversationClient(
                brain,
                [],
                "<OPTIMIZED_PROMPT>\n优化后的提示词\n</OPTIMIZED_PROMPT>\n<CHANGE_NOTES>\n- 更清晰\n</CHANGE_NOTES>",
            )
            srv = mcp_server.PromptOptimizerMcpApp(brain, ui_html, client=fake)

            init = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            assert init is not None
            self.assertIn("resources", init["result"]["capabilities"])
            self.assertIsNone(srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}))

            tlist = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            assert tlist is not None
            by_name = {t["name"]: t for t in tlist["result"]["tools"]}
            open_meta = by_name["open_prompt_optimizer"]["_meta"]
            self.assertEqual(open_meta["ui"]["resourceUri"], mcp_server.APP_URI)
            self.assertEqual(
                {e["type"] for e in open_meta["com.google.antigravity/ui"]["entrypoints"]},
                {"aux_pane", "global"},
            )
            self.assertEqual(by_name["po_optimize"]["_meta"]["ui"]["visibility"], ["app"])

            rread = srv.handle_request(
                {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": mcp_server.APP_URI}}
            )
            assert rread is not None
            self.assertEqual(rread["result"]["contents"][0]["mimeType"], "text/html;profile=mcp-app")

            opt_call = srv.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "po_optimize",
                        "arguments": {"draft": "帮我重构一下这里的代码", "mode": "fast"},
                    },
                }
            )
            assert opt_call is not None
            sc = opt_call["result"]["structuredContent"]
            self.assertEqual(sc["optimizedPrompt"], "优化后的提示词")
            self.assertEqual(sc["model"], "flash_lite")

            # Disk-only prepare + poll flow (zero ConversationService env vars)
            offline_client = po.ConversationServiceClient(ls_address="", csrf_token="")
            offline_srv = mcp_server.PromptOptimizerMcpApp(brain, ui_html, client=offline_client)
            _write_jsonl(
                brain / "disk-hist-1" / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-12-19T01:00:00Z",
                        "content": "<USER_REQUEST>\n我们用 SQLite 做本地索引缓存\n</USER_REQUEST>",
                    }
                ],
            )
            prep = offline_srv.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "po_prepare_prompt",
                        "arguments": {
                            "draft": "帮我优化一下数据库缓存性能",
                            "mode": "deep",
                            "all_projects": True,
                        },
                    },
                }
            )
            assert prep is not None
            psc = prep["result"]["structuredContent"]
            self.assertIn("[Prompt Optimizer]", psc["metaPrompt"])
            self.assertGreaterEqual(len(psc["usedHistory"]), 1)

            # Poll running -> done
            poll_running = offline_srv.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "po_poll_result", "arguments": {"conversation_id": "bg-999"}},
                }
            )
            assert poll_running is not None
            self.assertEqual(poll_running["result"]["structuredContent"]["status"], "running")

            _write_jsonl(
                brain / "bg-999" / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "model": "gemini-4-flash",
                        "content": "<OPTIMIZED_PROMPT>\n优化后的缓存需求\n</OPTIMIZED_PROMPT>\n<CHANGE_NOTES>\n- 结合了 SQLite 缓存上下文\n</CHANGE_NOTES>",
                    }
                ],
            )
            poll_done = offline_srv.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "po_poll_result", "arguments": {"conversation_id": "bg-999"}},
                }
            )
            assert poll_done is not None
            dsc = poll_done["result"]["structuredContent"]
            self.assertEqual(dsc["status"], "done")
            self.assertEqual(dsc["optimizedPrompt"], "优化后的缓存需求")

    def test_plugin_manifest_and_bundle(self) -> None:
        manifest = json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertTrue(set(manifest.keys()).issubset(self.ALLOWED_KEYS))
        name = manifest["name"]
        self.assertEqual(name, "prompt-optimizer")
        self.assertFalse(any(name.startswith(p) for p in self.RESTRICTED_PREFIXES))
        self.assertLessEqual(len(manifest.get("suggestedPrompts", [])), 3)
        self.assertTrue((REPO_ROOT / manifest["logo"]).is_file())
        self.assertTrue((REPO_ROOT / "mcp_config.json").is_file())
        self.assertTrue((REPO_ROOT / "skills" / "prompt-optimizer" / "SKILL.md").is_file())

        html = (REPO_ROOT / "ui" / "dist" / "app.html").read_text(encoding="utf-8")
        self.assertNotIn("<!-- INLINE_SCRIPT -->", html)
        self.assertEqual(html.count("<!doctype html>"), 1)
        self.assertIn("<script>", html)


if __name__ == "__main__":
    unittest.main()
