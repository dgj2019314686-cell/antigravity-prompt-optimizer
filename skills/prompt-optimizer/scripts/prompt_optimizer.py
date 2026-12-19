#!/usr/bin/env python3
"""Prompt Optimizer core engine for Google Antigravity.

Zero third-party dependencies (Python 3.9+ standard library only).
Supports two optimization modes:
  - fast: current selected file(s) + draft prompt (default model: flash_lite)
  - deep: historical conversations (semantic recall + recent turns) + current
          file(s) + draft prompt (default model: flash)

Uses Antigravity's built-in ConversationService to run an ephemeral
optimization turn and immediately deletes the temporary conversation so no
clutter is left in the user's sidebar.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DEFAULT_FAST_MODEL = "flash_lite"
DEFAULT_DEEP_MODEL = "flash"
VALID_MODELS = ("flash_lite", "flash", "pro")
VALID_MODES = ("fast", "deep")
VALID_STYLES = ("dev", "debug", "concise", "general")
VALID_PROVIDERS = ("openai_compatible", "gemini")
BUILTIN_PROFILE_ID = "builtin"

MAX_FILE_CHARS = 6000
MAX_TOTAL_FILE_CHARS = 18000
MAX_HISTORY_CHARS = 6000
MAX_FILES_COUNT = 8
MIN_DRAFT_CHARS = 3

_USER_REQUEST_RE = re.compile(
    r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL
)
_METADATA_BLOCK_RE = re.compile(
    r"<(ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|EPHEMERAL_MESSAGE|SYSTEM_[A-Z_]+)>.*?</\1>",
    re.DOTALL,
)
_OPT_PROMPT_RE = re.compile(
    r"<OPTIMIZED_PROMPT>\s*(.*?)\s*</OPTIMIZED_PROMPT>", re.DOTALL | re.IGNORECASE
)
_CHANGE_NOTES_RE = re.compile(
    r"<CHANGE_NOTES>\s*(.*?)\s*</CHANGE_NOTES>", re.DOTALL | re.IGNORECASE
)
_ASCII_WORD_RE = re.compile(r"[a-z0-9][a-z0-9_+#.-]{1,}")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_WHITESPACE_RE = re.compile(r"\s+")

_IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".nuxt",
    "target",
    "out",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".idea",
    ".vscode",
}
_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svgz",
    ".pdf", ".zip", ".tar", ".gz", ".7z", ".rar", ".exe", ".dll", ".so",
    ".dylib", ".bin", ".pyc", ".pyo", ".class", ".woff", ".woff2", ".ttf",
    ".otf", ".mp3", ".mp4", ".mov", ".avi", ".wav", ".sqlite", ".sqlite3", ".db",
}

_ZH_STOP_CHARS = set(
    "的了么吗呢啊吧呀哦哈嘛啦哇把被给让向从对跟和与或及而在是有无不没也很都就还又再才只最更太真挺"
    "我你他她它们咱谁哪什怎啥这那每各某些几多少个种次下上中内外前后里边"
    "请帮能可要会想该应需得做搞弄用去来过到"
)
_EN_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "has", "was",
    "were", "are", "you", "your", "can", "could", "would", "should", "about",
    "into", "how", "what", "when", "where", "why", "which", "who", "please",
    "help", "want", "need", "make", "just", "some", "any", "all", "not",
}
_CONCEPT_CLUSTERS: tuple[tuple[str, ...], ...] = (
    ("手机", "移动端", "安卓", "苹果", "软件", "客户端", "mobile", "phone", "android", "ios", "app"),
    ("远控", "远程", "操控", "控制", "扫码", "二维码", "remote", "control", "qrcode"),
    ("论文", "文献", "学术", "研读", "精读", "paper", "arxiv", "pdf", "research"),
    ("登录", "登陆", "认证", "鉴权", "授权", "密码", "密钥", "令牌", "账号", "login", "auth", "oauth", "token", "password", "sso"),
    ("报错", "错误", "异常", "失败", "崩溃", "故障", "修复", "排查", "调试", "error", "bug", "exception", "crash", "fix", "debug", "fail"),
    ("打包", "构建", "编译", "部署", "发布", "上线", "build", "bundle", "deploy", "release", "vite", "esbuild"),
    ("搜索", "查找", "检索", "定位", "查询", "筛选", "过滤", "search", "find", "query", "lookup", "filter"),
    ("插件", "扩展", "技能", "工具", "服务", "plugin", "extension", "skill", "mcp", "tool"),
    ("邮箱", "邮件", "发信", "收信", "email", "mail", "smtp", "imap"),
    ("数据库", "缓存", "索引", "存储", "表结构", "迁移", "db", "database", "sqlite", "sql", "postgres", "mysql", "redis", "cache"),
    ("界面", "窗口", "面板", "侧边栏", "前端", "页面", "按钮", "样式", "主题", "暗黑", "ui", "gui", "sidebar", "pane", "html", "css", "theme", "dark"),
    ("安装", "配置", "环境", "依赖", "初始化", "启动", "运行", "install", "setup", "config", "env", "init"),
    ("仓库", "开源", "代码", "提交", "分支", "合并", "github", "git", "repo", "commit", "pr", "branch"),
    ("接口", "请求", "网络", "代理", "超时", "api", "http", "https", "rest", "rpc", "proxy"),
    ("测试", "单测", "验证", "检查", "test", "unittest", "pytest", "verify"),
    ("性能", "优化", "加速", "内存", "卡顿", "慢", "performance", "optimize", "fast", "memory"),
)

STYLE_DESCRIPTIONS: dict[str, str] = {
    "dev": (
        "工程开发风格：清晰拆分为「目标」「涉及范围/文件」「核心约束」「验收标准」，"
        "补齐边界条件、错误处理和可验证的测试要求，但不要臆造用户没提到的无关功能。"
    ),
    "debug": (
        "排错调试风格：清晰组织「现象描述」「预期 vs 实际」「优先排查方向与文件」「修复约束与验证方式」，"
        "引导先定位根因再给出最小化修复。"
    ),
    "concise": (
        "精简精准风格：用最少的字把目标、约束和输出要求表达得毫不含糊，去掉废话与客套，"
        "控制在 3–8 行之内，直接可执行。"
    ),
    "general": (
        "通用清晰风格：结构清楚地写明「背景与目标」「具体要求」「输出格式/风格」，"
        "语言自然易读，适合写作、分析、学习或综合任务。"
    ),
}


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def default_brain_dir() -> Path:
    override = os.environ.get("ANTIGRAVITY_BRAIN_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".gemini" / "antigravity" / "brain"


def default_prompt_search_db() -> Path:
    override = os.environ.get("AGY_PROMPT_SEARCH_DB", "").strip()
    if override:
        return Path(override).expanduser()
    return (
        Path.home()
        / ".gemini"
        / "antigravity"
        / "cache"
        / "prompt_search.sqlite3"
    )


def default_config_path() -> Path:
    override = os.environ.get("AGY_PROMPT_OPTIMIZER_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    return (
        Path.home()
        / ".gemini"
        / "antigravity"
        / "cache"
        / "prompt_optimizer_config.json"
    )


def mask_api_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "•" * len(k)
    return f"{k[:4]}••••{k[-4:]}"


def load_optimizer_config(config_path: Optional[Path] = None) -> dict[str, Any]:
    """Load local custom model profiles & fast/deep defaults."""
    path = config_path or default_config_path()
    default_cfg: dict[str, Any] = {
        "fast_profile": BUILTIN_PROFILE_ID,
        "deep_profile": BUILTIN_PROFILE_ID,
        "profiles": [],
    }
    if not path.is_file():
        return default_cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return default_cfg
    except (OSError, json.JSONDecodeError):
        return default_cfg

    profiles: list[dict[str, Any]] = []
    for item in raw.get("profiles") or []:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        if not pid or pid == BUILTIN_PROFILE_ID:
            continue
        provider = str(item.get("provider") or "openai_compatible").strip()
        if provider not in VALID_PROVIDERS:
            provider = "openai_compatible"
        profiles.append(
            {
                "id": pid,
                "name": str(item.get("name") or pid).strip(),
                "provider": provider,
                "base_url": str(item.get("base_url") or "").strip(),
                "model": str(item.get("model") or "").strip(),
                "api_key": str(item.get("api_key") or "").strip(),
            }
        )

    valid_ids = {BUILTIN_PROFILE_ID} | {p["id"] for p in profiles}
    fast_p = str(raw.get("fast_profile") or BUILTIN_PROFILE_ID)
    deep_p = str(raw.get("deep_profile") or BUILTIN_PROFILE_ID)
    return {
        "fast_profile": fast_p if fast_p in valid_ids else BUILTIN_PROFILE_ID,
        "deep_profile": deep_p if deep_p in valid_ids else BUILTIN_PROFILE_ID,
        "profiles": profiles,
    }


def save_optimizer_config(
    cfg: dict[str, Any], config_path: Optional[Path] = None
) -> Path:
    path = config_path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def sanitize_config_for_ui(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return config safe for UI/IPC without exposing raw API keys."""
    safe_profiles = [
        {
            "id": p["id"],
            "name": p["name"],
            "provider": p["provider"],
            "base_url": p["base_url"],
            "model": p["model"],
            "has_api_key": bool(p.get("api_key")),
            "api_key_preview": mask_api_key(p.get("api_key", "")),
        }
        for p in cfg.get("profiles") or []
    ]
    return {
        "fastProfile": cfg.get("fast_profile", BUILTIN_PROFILE_ID),
        "deepProfile": cfg.get("deep_profile", BUILTIN_PROFILE_ID),
        "profiles": safe_profiles,
    }


def upsert_model_profile(
    profile: dict[str, Any],
    config_path: Optional[Path] = None,
    clear_api_key: bool = False,
) -> dict[str, Any]:
    """Add or update a custom model profile, preserving existing key if omitted."""
    cfg = load_optimizer_config(config_path)
    name = str(profile.get("name") or "").strip()
    model = str(profile.get("model") or "").strip()
    provider = str(profile.get("provider") or "openai_compatible").strip()
    base_url = str(profile.get("base_url") or "").strip()
    api_key = str(profile.get("api_key") or "").strip()
    pid = str(profile.get("id") or "").strip()

    if provider not in VALID_PROVIDERS:
        raise ValueError(f"不支持的提供商类型: {provider}")
    if not model:
        raise ValueError("模型名称（model）不能为空。")
    if provider == "openai_compatible" and not base_url:
        raise ValueError("OpenAI 兼容接口必须填写 Base URL。")
    if not name:
        name = model
    if not pid:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.lower()).strip("-") or "custom"
        existing_ids = {p["id"] for p in cfg["profiles"]} | {BUILTIN_PROFILE_ID}
        pid = slug
        n = 2
        while pid in existing_ids:
            pid = f"{slug}-{n}"
            n += 1
    if pid == BUILTIN_PROFILE_ID:
        raise ValueError("不能覆盖内置模型标识 'builtin'。")

    existing = next((p for p in cfg["profiles"] if p["id"] == pid), None)
    if existing is not None:
        final_key = "" if clear_api_key else (api_key or existing.get("api_key", ""))
        existing.update(
            {
                "name": name,
                "provider": provider,
                "base_url": base_url,
                "model": model,
                "api_key": final_key,
            }
        )
    else:
        cfg["profiles"].append(
            {
                "id": pid,
                "name": name,
                "provider": provider,
                "base_url": base_url,
                "model": model,
                "api_key": "" if clear_api_key else api_key,
            }
        )

    save_optimizer_config(cfg, config_path)
    return cfg


def delete_model_profile(
    profile_id: str, config_path: Optional[Path] = None
) -> dict[str, Any]:
    cfg = load_optimizer_config(config_path)
    cfg["profiles"] = [p for p in cfg["profiles"] if p["id"] != profile_id]
    if cfg.get("fast_profile") == profile_id:
        cfg["fast_profile"] = BUILTIN_PROFILE_ID
    if cfg.get("deep_profile") == profile_id:
        cfg["deep_profile"] = BUILTIN_PROFILE_ID
    save_optimizer_config(cfg, config_path)
    return cfg


def set_mode_profiles(
    fast_profile: Optional[str] = None,
    deep_profile: Optional[str] = None,
    config_path: Optional[Path] = None,
) -> dict[str, Any]:
    cfg = load_optimizer_config(config_path)
    valid_ids = {BUILTIN_PROFILE_ID} | {p["id"] for p in cfg["profiles"]}
    if fast_profile is not None:
        if fast_profile not in valid_ids:
            raise ValueError(f"未知的快速模式模型配置: {fast_profile}")
        cfg["fast_profile"] = fast_profile
    if deep_profile is not None:
        if deep_profile not in valid_ids:
            raise ValueError(f"未知的深度模式模型配置: {deep_profile}")
        cfg["deep_profile"] = deep_profile
    save_optimizer_config(cfg, config_path)
    return cfg


def _is_local_url(url: str) -> bool:
    low = url.lower()
    return (
        low.startswith("http://localhost")
        or low.startswith("http://127.0.0.1")
        or low.startswith("http://[::1]")
    )


def call_custom_model(
    profile: dict[str, Any],
    prompt_text: str,
    timeout: float = 60.0,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> str:
    """Invoke a user-configured OpenAI-compatible or Gemini REST model."""
    provider = str(profile.get("provider") or "openai_compatible")
    model = str(profile.get("model") or "").strip()
    base_url = str(profile.get("base_url") or "").strip()
    api_key = str(profile.get("api_key") or "").strip()

    if provider == "gemini":
        root = (
            base_url.rstrip("/")
            if base_url
            else "https://generativelanguage.googleapis.com/v1beta"
        )
        if not api_key:
            raise ValueError("Gemini API 模式需要填写 API Key。")
        url = f"{root}/models/{model}:generateContent?key={api_key}"
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
            "generationConfig": {"temperature": 0.3},
        }
        headers = {"Content-Type": "application/json"}
    else:
        if not base_url:
            raise ValueError("请填写 OpenAI 兼容接口的 Base URL。")
        if base_url.rstrip("/").endswith("/chat/completions"):
            url = base_url.rstrip("/")
        else:
            url = base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt_text}],
            "temperature": 0.3,
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

    eff_opener = opener
    if eff_opener is None:
        eff_opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if _is_local_url(url)
            else urllib.request.build_opener()
        )

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with eff_opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise RuntimeError(f"模型接口返回 HTTP {exc.code}: {err_body or exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"连接模型接口失败: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"模型接口返回非 JSON 响应: {exc}") from exc

    if provider == "gemini":
        cands = data.get("candidates") or []
        if not cands:
            raise RuntimeError(f"Gemini 未返回候选结果: {raw[:240]}")
        parts = ((cands[0].get("content") or {}).get("parts")) or []
        text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
    else:
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"模型未返回 choices: {raw[:240]}")
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            text = "".join(
                str(p.get("text") or "") if isinstance(p, dict) else str(p)
                for p in content
            ).strip()
        else:
            text = str(content or "").strip()

    if not text:
        raise RuntimeError("自定义模型返回了空内容，请检查模型名或配额。")
    return text


def _is_optimizer_ephemeral_prompt(text: str) -> bool:
    head = (text or "").lstrip()
    return head.startswith("[Prompt Optimizer]") or head.startswith(
        "你是一位资深的 AI 编程与提示词工程专家。"
    )


def discover_local_conversations(
    brain_dir: Path,
    project_id: Optional[str] = None,
    include_archived: bool = True,
    prompt_search_db: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """Discover conversations directly from local disk (zero ConversationService needed).

    Enriches titles and project IDs from `~/.gemini/antigravity/cache/prompt_search.sqlite3`
    when available, and scans `brain_dir/*/transcript.jsonl` for any additional chats.
    """
    cached_meta: dict[str, dict[str, Any]] = {}
    db_path = prompt_search_db or default_prompt_search_db()
    if db_path.is_file():
        try:
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT conversation_id, project_id, title, summary, archived, pinned, update_time
                FROM conversations
                """
            ).fetchall()
            conn.close()
            for r in rows:
                title = normalize_single_line(
                    str(r["title"] or r["summary"] or "")
                )
                if len(title) > 80:
                    title = title[:80] + "..."
                cached_meta[r["conversation_id"]] = {
                    "conversation_id": r["conversation_id"],
                    "project_id": str(r["project_id"] or ""),
                    "title": title or r["conversation_id"][:8],
                    "archived": bool(r["archived"]),
                    "pinned": bool(r["pinned"]),
                    "update_time": str(r["update_time"] or ""),
                }
        except sqlite3.Error:
            pass

    results: list[dict[str, Any]] = []
    seen: set[str] = set()

    # 1. Include cached conversations that still exist on disk
    for cid, meta in cached_meta.items():
        tp = brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        if not tp.is_file():
            continue
        if not include_archived and meta["archived"]:
            continue
        if project_id and meta["project_id"] != project_id:
            continue
        seen.add(cid)
        results.append(meta)

    # 2. If not restricted to a specific project_id (or no cached project metadata),
    # scan brain_dir directly for any interactive transcripts with USER_EXPLICIT prompts.
    if brain_dir.is_dir() and not project_id:
        for child in brain_dir.iterdir():
            if not child.is_dir() or child.name in seen:
                continue
            tp = child / ".system_generated" / "logs" / "transcript.jsonl"
            if not tp.is_file():
                continue
            first_prompt = ""
            try:
                with tp.open("r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if '"USER_EXPLICIT"' not in line or '"USER_INPUT"' not in line:
                            continue
                        try:
                            e = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if e.get("type") == "USER_INPUT" and e.get("source") == "USER_EXPLICIT":
                            first_prompt = extract_user_request(e.get("content"))
                            if first_prompt:
                                break
            except OSError:
                continue
            if not first_prompt or _is_optimizer_ephemeral_prompt(first_prompt):
                continue
            mtime_iso = datetime.fromtimestamp(
                tp.stat().st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            title = normalize_single_line(first_prompt)
            if len(title) > 64:
                title = title[:64] + "..."
            results.append(
                {
                    "conversation_id": child.name,
                    "project_id": "",
                    "title": title,
                    "archived": False,
                    "pinned": False,
                    "update_time": mtime_iso,
                }
            )
            seen.add(child.name)

    results.sort(key=lambda c: c.get("update_time") or "", reverse=True)
    return results


def default_project_id() -> str:
    return os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()


def normalize_single_line(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def format_short_time(iso_str: str) -> str:
    if not iso_str:
        return ""
    s = iso_str.strip()
    if len(s) >= 16 and s[10] in ("T", " "):
        return f"{s[:10]} {s[11:16]}Z"
    return s[:10]


def extract_user_request(raw_content: Any) -> str:
    if raw_content is None:
        return ""
    if isinstance(raw_content, list):
        parts = [
            item if isinstance(item, str) else str(item.get("text") or "")
            for item in raw_content
            if isinstance(item, (str, dict))
        ]
        text = "\n".join(p for p in parts if p)
    elif isinstance(raw_content, str):
        text = raw_content
    else:
        return ""

    match = _USER_REQUEST_RE.search(text)
    if match:
        return match.group(1).strip()
    return _METADATA_BLOCK_RE.sub("", text).strip()


def _stem_ascii(word: str) -> str:
    if len(word) >= 6 and word.endswith("ing"):
        return word[:-3]
    if len(word) >= 5 and word.endswith("ed"):
        return word[:-2]
    if len(word) >= 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _extract_features(text: str) -> Counter[str]:
    lower = text.lower()
    counts: Counter[str] = Counter()
    for m in _ASCII_WORD_RE.finditer(lower):
        w = m.group(0).strip(".-_")
        if len(w) >= 2 and w not in _EN_STOP_WORDS:
            counts[f"w:{_stem_ascii(w)}"] += 1
    for m in _CJK_RUN_RE.finditer(lower):
        run = m.group(0)
        for i in range(len(run) - 1):
            bg = run[i : i + 2]
            if not (bg[0] in _ZH_STOP_CHARS and bg[1] in _ZH_STOP_CHARS):
                counts[f"b:{bg}"] += 1
        for ch in run:
            if ch not in _ZH_STOP_CHARS:
                counts[f"u:{ch}"] += 1
    for idx, cluster in enumerate(_CONCEPT_CLUSTERS):
        if any(term in lower for term in cluster):
            counts[f"c:{idx}"] += 1
    return counts


def _feature_weight(key: str) -> float:
    if key.startswith("w:"):
        return 1.8
    if key.startswith("b:"):
        return 1.6
    if key.startswith("c:"):
        return 1.3
    return 0.45


@dataclass
class FileSnippet:
    path: str
    display_name: str
    content: str
    total_chars: int
    truncated: bool


@dataclass
class HistoryTurn:
    conversation_id: str
    title: str
    step_index: int
    created_at: str
    user_prompt: str
    assistant_excerpt: str
    reason: str = "semantic"
    score: float = 0.0


@dataclass
class OptimizationResult:
    optimized_prompt: str
    change_notes: list[str]
    mode: str
    model: str
    style: str
    elapsed_sec: float
    used_files: list[dict[str, Any]] = field(default_factory=list)
    used_history: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class ConversationServiceError(RuntimeError):
    pass


class ConversationServiceClient:
    """Thin stdlib HTTP+JSON client for Antigravity's ConversationService."""

    def __init__(
        self,
        ls_address: Optional[str] = None,
        csrf_token: Optional[str] = None,
        timeout: float = 15.0,
    ) -> None:
        self.addr = (
            os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
            if ls_address is None
            else ls_address
        ).strip()
        self.token = (
            os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
            if csrf_token is None
            else csrf_token
        ).strip()
        self.timeout = timeout
        # Bypass system proxies (Clash/V2Ray) for localhost RPCs.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def is_configured(self) -> bool:
        return bool(self.addr and self.token)

    def call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_configured:
            raise ConversationServiceError(
                "ANTIGRAVITY_LS_ADDRESS or ANTIGRAVITY_CSRF_TOKEN is not set."
            )
        url = f"http://{self.addr}/product.v1.ConversationService/{method}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": self.token,
            },
            method="POST",
        )
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ConversationServiceError(
                f"ConversationService/{method} failed: {exc}"
            ) from exc
        try:
            return json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError as exc:
            raise ConversationServiceError(
                f"Invalid JSON from ConversationService/{method}: {exc}"
            ) from exc

    def list_conversations(
        self,
        project_id: Optional[str] = None,
        include_archived: bool = True,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page_token = ""
        seen: set[str] = set()
        while True:
            body: dict[str, Any] = {
                "pageSize": 100,
                "includeArchived": include_archived,
            }
            if project_id:
                body["projectId"] = project_id
            if page_token:
                body["pageToken"] = page_token
            resp = self.call("ListConversations", body)
            for item in resp.get("conversations") or []:
                if not item.get("id"):
                    continue
                meta = item.get("metadata") or {}
                ann = item.get("annotations") or {}
                state = item.get("state") or {}
                # Skip ephemeral conversations from this plugin itself.
                tags = meta.get("tags") or []
                if "prompt-optimizer-ephemeral" in tags:
                    continue
                title = normalize_single_line(
                    str(ann.get("title") or state.get("summary") or "")
                )
                if len(title) > 80:
                    title = title[:80] + "..."
                results.append(
                    {
                        "conversation_id": item["id"],
                        "project_id": str(meta.get("projectId") or ""),
                        "title": title or item["id"][:8],
                        "archived": bool(ann.get("archived", False)),
                        "pinned": bool(ann.get("pinned", False)),
                        "update_time": str(state.get("updateTime") or ""),
                    }
                )
            nxt = str(resp.get("nextPageToken") or "")
            if not nxt or nxt in seen:
                break
            seen.add(nxt)
            page_token = nxt
        return results


def _read_jsonl_lines(path: Path, indices: set[int]) -> dict[int, dict[str, Any]]:
    found: dict[int, dict[str, Any]] = {}
    if not indices or not path.is_file():
        return found
    max_idx = max(indices)
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh):
            if idx > max_idx:
                break
            if idx in indices:
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        found[idx] = obj
                except json.JSONDecodeError:
                    pass
    return found


def parse_conversation_turns(
    transcript_path: Path,
    conversation_id: str,
    title: str,
) -> list[HistoryTurn]:
    """Extract deduplicated (user_prompt, assistant_reply_excerpt) turns."""
    if not transcript_path.is_file():
        return []

    user_raw: list[tuple[int, dict[str, Any]]] = []
    assistant_raw: list[tuple[int, dict[str, Any]]] = []
    truncated_indices: set[int] = set()

    with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            if '"USER_INPUT"' not in line and '"PLANNER_RESPONSE"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            etype = entry.get("type")
            if etype == "USER_INPUT" and entry.get("source") == "USER_EXPLICIT":
                if "content" in (entry.get("truncated_fields") or []):
                    truncated_indices.add(idx)
                user_raw.append((idx, entry))
            elif etype == "PLANNER_RESPONSE" and entry.get("content"):
                assistant_raw.append((idx, entry))

    full_entries: dict[int, dict[str, Any]] = {}
    if truncated_indices:
        full_entries = _read_jsonl_lines(
            transcript_path.with_name("transcript_full.jsonl"), truncated_indices
        )

    # Deduplicate user inputs by step_index
    by_step: dict[int, tuple[str, int, str]] = {}
    for line_idx, entry in user_raw:
        try:
            step = int(entry.get("step_index"))
        except (TypeError, ValueError):
            continue
        eff = full_entries.get(line_idx, entry)
        text = extract_user_request(eff.get("content"))
        if not text:
            continue
        ts = str(entry.get("created_at") or "")
        prev = by_step.get(step)
        if prev is None or (ts, line_idx) >= (prev[0], prev[1]):
            by_step[step] = (ts, line_idx, text)

    sorted_steps = sorted(by_step.items(), key=lambda kv: kv[0])
    # Collect assistant text chunks keyed by step_index
    assist_by_step: list[tuple[int, str]] = []
    for _idx, entry in assistant_raw:
        try:
            astep = int(entry.get("step_index"))
        except (TypeError, ValueError):
            continue
        content = str(entry.get("content") or "").strip()
        if content:
            assist_by_step.append((astep, content))

    turns: list[HistoryTurn] = []
    for i, (step, (ts, _line_idx, utext)) in enumerate(sorted_steps):
        next_step = sorted_steps[i + 1][0] if i + 1 < len(sorted_steps) else 10**9
        # Take the last PLANNER_RESPONSE before the next user turn as summary.
        reply = ""
        for astep, acontent in assist_by_step:
            if step < astep < next_step:
                reply = acontent
        reply_excerpt = normalize_single_line(reply)
        if len(reply_excerpt) > 260:
            reply_excerpt = reply_excerpt[:260] + "..."
        turns.append(
            HistoryTurn(
                conversation_id=conversation_id,
                title=title,
                step_index=step,
                created_at=ts,
                user_prompt=utext,
                assistant_excerpt=reply_excerpt,
            )
        )
    return turns


def read_file_contexts(
    file_paths: list[str],
    workspace_dir: Optional[Path] = None,
    max_file_chars: int = MAX_FILE_CHARS,
    max_total_chars: int = MAX_TOTAL_FILE_CHARS,
) -> tuple[list[FileSnippet], list[str]]:
    """Safely read up to MAX_FILES_COUNT text files with size guards."""
    snippets: list[FileSnippet] = []
    warnings: list[str] = []
    budget = max_total_chars
    seen: set[str] = set()

    for raw in file_paths[:MAX_FILES_COUNT]:
        raw = str(raw or "").strip().strip('"').strip("'")
        if not raw:
            continue
        p = Path(raw).expanduser()
        if not p.is_absolute() and workspace_dir is not None:
            p = workspace_dir / p
        try:
            resolved = p.resolve()
        except OSError:
            resolved = p
        key = str(resolved).lower()
        if key in seen:
            continue
        seen.add(key)

        if not resolved.is_file():
            warnings.append(f"跳过不存在的文件: {raw}")
            continue
        if resolved.suffix.lower() in _BINARY_EXTS:
            warnings.append(f"跳过二进制文件: {resolved.name}")
            continue
        try:
            head_bytes = resolved.read_bytes()[:4096]
        except OSError as exc:
            warnings.append(f"无法读取 {resolved.name}: {exc}")
            continue
        if b"\x00" in head_bytes:
            warnings.append(f"跳过二进制内容文件: {resolved.name}")
            continue

        try:
            text = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            warnings.append(f"无法读取 {resolved.name}: {exc}")
            continue

        total_chars = len(text)
        cap = min(max_file_chars, budget)
        if cap < 200:
            warnings.append(f"文件总长度已达上限，跳过: {resolved.name}")
            continue

        truncated = total_chars > cap
        if truncated:
            head_len = int(cap * 0.72)
            tail_len = cap - head_len
            excerpt = (
                text[:head_len]
                + f"\n... [中间省略 {total_chars - cap} 字符] ...\n"
                + text[-tail_len:]
            )
        else:
            excerpt = text

        budget -= len(excerpt)
        display_name = resolved.name
        if workspace_dir is not None:
            try:
                display_name = str(resolved.relative_to(workspace_dir.resolve()))
            except ValueError:
                pass
        snippets.append(
            FileSnippet(
                path=str(resolved),
                display_name=display_name,
                content=excerpt,
                total_chars=total_chars,
                truncated=truncated,
            )
        )

    return snippets, warnings


def list_workspace_files(
    workspace_dir: Path,
    query: str = "",
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Fast recursive file listing for the sidebar file picker."""
    if not workspace_dir.is_dir():
        return []
    q = query.strip().lower()
    matches: list[dict[str, Any]] = []
    root_resolved = workspace_dir.resolve()
    scanned = 0
    max_scan = 2500

    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = [
            d for d in sorted(dirnames) if d not in _IGNORE_DIRS and not d.startswith(".")
        ]
        for fname in sorted(filenames):
            scanned += 1
            if scanned > max_scan:
                break
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() in _BINARY_EXTS:
                continue
            try:
                rel = str(fpath.relative_to(root_resolved)).replace("\\", "/")
            except ValueError:
                rel = fname
            if q and q not in rel.lower():
                continue
            try:
                size = fpath.stat().st_size
            except OSError:
                size = 0
            matches.append({"path": str(fpath), "rel": rel, "size": size})
            if len(matches) >= limit:
                return matches
        if scanned > max_scan:
            break
    return matches


def gather_history_context(
    draft: str,
    brain_dir: Path,
    client: Optional[ConversationServiceClient] = None,
    project_id: Optional[str] = None,
    all_projects: bool = False,
    conversation_id: Optional[str] = None,
    file_hints: Optional[list[str]] = None,
    top_semantic: int = 4,
    recent_k: int = 2,
    conversations_override: Optional[list[dict[str, Any]]] = None,
) -> tuple[list[HistoryTurn], list[str]]:
    """Select the most relevant + most recent historical turns for Deep mode."""
    warnings: list[str] = []
    convs: list[dict[str, Any]] = []

    if conversations_override is not None:
        convs = list(conversations_override)
    elif client is not None and client.is_configured:
        try:
            convs = client.list_conversations(
                project_id=None if all_projects else project_id,
                include_archived=True,
            )
        except ConversationServiceError as exc:
            warnings.append(f"读取语言服务对话列表失败，已降级读取本地日志: {exc}")
            convs = discover_local_conversations(
                brain_dir,
                project_id=None if all_projects else project_id,
                include_archived=True,
            )
    else:
        convs = discover_local_conversations(
            brain_dir,
            project_id=None if all_projects else project_id,
            include_archived=True,
        )

    if conversation_id:
        convs = [
            c
            for c in convs
            if str(c.get("conversation_id", "")).startswith(conversation_id)
        ]

    # Limit to the 30 most recently updated conversations so Deep mode stays snappy.
    convs = convs[:30]
    all_turns: list[HistoryTurn] = []
    for c in convs:
        cid = c["conversation_id"]
        tp = brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        all_turns.extend(parse_conversation_turns(tp, cid, c.get("title") or cid[:8]))

    if not all_turns:
        return [], warnings

    query_text = draft + " " + " ".join(file_hints or [])
    q_feats = _extract_features(query_text)

    # Compute IDF across all turns
    turn_feats: list[Counter[str]] = []
    df: Counter[str] = Counter()
    total_len = 0
    for t in all_turns:
        combined = f"{t.title} {t.user_prompt} {t.assistant_excerpt}"
        feats = _extract_features(combined)
        turn_feats.append(feats)
        total_len += sum(feats.values()) or 1
        for k in feats:
            if k in q_feats:
                df[k] += 1

    n_docs = len(all_turns)
    avg_len = max(1.0, total_len / n_docs)
    idf_map = {
        k: math.log((n_docs + 1.0) / (df.get(k, 0) + 0.5)) + 1.0 for k in q_feats
    }

    scored: list[tuple[float, str, HistoryTurn]] = []
    for t, feats in zip(all_turns, turn_feats):
        doc_len = sum(feats.values()) or 1
        len_norm = 0.65 + 0.35 * (doc_len / avg_len)
        score = 0.0
        strong = 0
        for k in q_feats:
            tf = feats.get(k, 0)
            if tf <= 0:
                continue
            tf_sat = (tf * 2.2) / (tf + 1.2 * len_norm)
            score += _feature_weight(k) * idf_map[k] * tf_sat
            if not k.startswith("u:"):
                strong += 1
        if score > 0 and (strong > 0 or not any(not k.startswith("u:") for k in q_feats)):
            scored.append((score, t.created_at, t))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

    selected: list[HistoryTurn] = []
    seen_keys: set[tuple[str, int]] = set()
    for sc, _ts, t in scored[:top_semantic]:
        key = (t.conversation_id, t.step_index)
        if key not in seen_keys:
            seen_keys.add(key)
            t.reason = "语义相关"
            t.score = round(sc, 2)
            selected.append(t)

    # Also include the most recent turns for temporal continuity.
    recent_sorted = sorted(all_turns, key=lambda t: (t.created_at, t.step_index), reverse=True)
    added_recent = 0
    for t in recent_sorted:
        if added_recent >= recent_k:
            break
        key = (t.conversation_id, t.step_index)
        if key not in seen_keys:
            seen_keys.add(key)
            t.reason = "近期上下文"
            selected.append(t)
            added_recent += 1

    return selected, warnings


def build_optimizer_meta_prompt(
    draft: str,
    mode: str,
    style: str,
    files: list[FileSnippet],
    history: list[HistoryTurn],
) -> str:
    """Build the meta-prompt sent to Antigravity's built-in model."""
    style_guide = STYLE_DESCRIPTIONS.get(style, STYLE_DESCRIPTIONS["dev"])
    mode_note = (
        "深度模式（已综合历史对话脉络与当前参考文件）"
        if mode == "deep"
        else "快速模式（仅基于当前参考文件与原始草稿）"
    )

    sections: list[str] = [
        "[Prompt Optimizer] 你是一位资深的 AI 编程与提示词工程专家。请把用户的原始草稿改写成一份清晰、可执行、上下文完整的高质量提示词，供用户审查微调后直接发送给 AI 助手。",
        "",
        "【硬性要求】",
        "1. 严禁调用任何工具，直接完成改写并输出。",
        "2. 忠实保留用户的核心意图，不臆造用户未要求的额外需求；语言与用户原始草稿保持一致。",
        f"3. 本次模式：{mode_note}。",
        f"4. 改写风格：{style_guide}",
        "5. 如果提供了参考文件或历史对话，请把其中真正相关的文件路径、模块名、既有约定或之前决策自然融入优化后的提示词，去掉无关背景。",
        "6. 严格按以下两个 XML 标签格式输出，不要在标签外添加任何寒暄或多余文字：",
        "<OPTIMIZED_PROMPT>",
        "(这里放优化后的完整提示词，用户可直接修改发送)",
        "</OPTIMIZED_PROMPT>",
        "<CHANGE_NOTES>",
        "- 用 2 到 4 条简短要点说明你补充/澄清了什么（每条不超过 35 字）",
        "</CHANGE_NOTES>",
        "",
        "【用户原始草稿】",
        draft.strip(),
    ]

    if files:
        sections.append("")
        sections.append("【当前参考文件】")
        for f in files:
            trunc_note = "（已截断）" if f.truncated else ""
            sections.append(f"--- 文件: {f.display_name} ({f.path}) {trunc_note} ---")
            sections.append(f.content)

    if mode == "deep" and history:
        sections.append("")
        sections.append("【相关历史对话上下文】")
        used_chars = 0
        for h in history:
            u_text = normalize_single_line(h.user_prompt)
            if len(u_text) > 420:
                u_text = u_text[:420] + "..."
            block = (
                f"- [{h.reason}] 对话《{h.title}》(#{h.step_index}, {format_short_time(h.created_at)})\n"
                f"  用户曾问：{u_text}"
            )
            if h.assistant_excerpt:
                block += f"\n  助手要点：{h.assistant_excerpt}"
            if used_chars + len(block) > MAX_HISTORY_CHARS:
                break
            sections.append(block)
            used_chars += len(block)

    return "\n".join(sections)


def parse_optimizer_output(raw_reply: str) -> tuple[str, list[str]]:
    """Extract `(optimized_prompt, change_notes)` from model output."""
    text = (raw_reply or "").strip()
    opt_match = _OPT_PROMPT_RE.search(text)
    if opt_match:
        optimized = opt_match.group(1).strip()
    else:
        # Fallback: strip any stray tags if the model answered directly.
        optimized = _CHANGE_NOTES_RE.sub("", text).strip()

    notes: list[str] = []
    notes_match = _CHANGE_NOTES_RE.search(text)
    if notes_match:
        for line in notes_match.group(1).splitlines():
            cleaned = line.strip().lstrip("-*•·").strip()
            if cleaned:
                notes.append(cleaned)
    return optimized, notes


def poll_conversation_result(
    brain_dir: Path,
    conversation_id: str,
) -> dict[str, Any]:
    """Check if a background optimization conversation has finished its reply."""
    tp = brain_dir / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"
    if not tp.is_file():
        return {"status": "running"}

    last_idx = -1
    last_entry: Optional[dict[str, Any]] = None
    with tp.open("r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh):
            if '"PLANNER_RESPONSE"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") == "PLANNER_RESPONSE" and entry.get("content"):
                last_idx = idx
                last_entry = entry

    if last_entry is None:
        return {"status": "running"}

    status = str(last_entry.get("status") or "").upper()
    if status and status != "DONE":
        return {"status": "running"}

    raw_reply = str(last_entry.get("content") or "")
    if "content" in (last_entry.get("truncated_fields") or []):
        full_map = _read_jsonl_lines(
            tp.with_name("transcript_full.jsonl"), {last_idx}
        )
        if last_idx in full_map and full_map[last_idx].get("content"):
            raw_reply = str(full_map[last_idx]["content"])

    if not raw_reply.strip():
        return {"status": "running"}

    optimized, notes = parse_optimizer_output(raw_reply)
    return {
        "status": "done",
        "optimizedPrompt": optimized,
        "changeNotes": notes,
        "model": str(last_entry.get("model") or "built-in"),
    }


def prepare_optimization_prompt(
    draft: str,
    mode: str = "fast",
    style: str = "dev",
    file_paths: Optional[list[str]] = None,
    workspace_dir: Optional[Path] = None,
    project_id: Optional[str] = None,
    all_projects: bool = False,
    conversation_id: Optional[str] = None,
    brain_dir: Optional[Path] = None,
    client: Optional[ConversationServiceClient] = None,
) -> dict[str, Any]:
    """Build the meta-prompt + context metadata without calling ConversationService."""
    draft_clean = (draft or "").strip()
    if len(draft_clean) < MIN_DRAFT_CHARS:
        raise ValueError(f"请输入至少 {MIN_DRAFT_CHARS} 个字符再优化。")

    mode = mode if mode in VALID_MODES else "fast"
    style = style if style in VALID_STYLES else "dev"
    brain = brain_dir or default_brain_dir()

    files, warnings = read_file_contexts(
        file_paths or [], workspace_dir=workspace_dir
    )
    history: list[HistoryTurn] = []
    if mode == "deep":
        eff_pid = None if all_projects else (project_id if project_id is not None else (default_project_id() or None))
        history, hist_warnings = gather_history_context(
            draft=draft_clean,
            brain_dir=brain,
            client=client,
            project_id=eff_pid,
            all_projects=all_projects or (eff_pid is None),
            conversation_id=conversation_id,
            file_hints=[f.display_name for f in files],
        )
        warnings.extend(hist_warnings)

    meta_prompt = build_optimizer_meta_prompt(
        draft=draft_clean,
        mode=mode,
        style=style,
        files=files,
        history=history,
    )
    return {
        "metaPrompt": meta_prompt,
        "mode": mode,
        "style": style,
        "usedFiles": [
            {
                "path": f.path,
                "display_name": f.display_name,
                "total_chars": f.total_chars,
                "truncated": f.truncated,
            }
            for f in files
        ],
        "usedHistory": [
            {
                "conversation_id": h.conversation_id,
                "title": h.title,
                "step_index": h.step_index,
                "short_time": format_short_time(h.created_at),
                "reason": h.reason,
                "preview": normalize_single_line(h.user_prompt)[:120],
            }
            for h in history
        ],
        "warnings": warnings,
    }


def _read_final_planner_response(brain_dir: Path, conversation_id: str) -> str:
    tp = brain_dir / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"
    if not tp.is_file():
        return ""
    last_idx = -1
    last_entry: Optional[dict[str, Any]] = None
    with tp.open("r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh):
            if '"PLANNER_RESPONSE"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") == "PLANNER_RESPONSE" and entry.get("content"):
                last_idx = idx
                last_entry = entry

    if last_entry is None:
        return ""
    if "content" in (last_entry.get("truncated_fields") or []):
        full_map = _read_jsonl_lines(
            tp.with_name("transcript_full.jsonl"), {last_idx}
        )
        if last_idx in full_map and full_map[last_idx].get("content"):
            return str(full_map[last_idx]["content"])
    return str(last_entry.get("content") or "")


def optimize_prompt(
    draft: str,
    mode: str = "fast",
    model: Optional[str] = None,
    style: str = "dev",
    file_paths: Optional[list[str]] = None,
    workspace_dir: Optional[Path] = None,
    project_id: Optional[str] = None,
    all_projects: bool = False,
    conversation_id: Optional[str] = None,
    brain_dir: Optional[Path] = None,
    client: Optional[ConversationServiceClient] = None,
    profile_id: Optional[str] = None,
    config_path: Optional[Path] = None,
    http_opener: Optional[urllib.request.OpenerDirector] = None,
    timeout_sec: float = 65.0,
) -> OptimizationResult:
    """Run Fast or Deep prompt optimization via built-in or custom model."""
    draft_clean = (draft or "").strip()
    if len(draft_clean) < MIN_DRAFT_CHARS:
        raise ValueError(f"请输入至少 {MIN_DRAFT_CHARS} 个字符再优化。")

    mode = mode if mode in VALID_MODES else "fast"
    style = style if style in VALID_STYLES else "dev"
    brain = brain_dir or default_brain_dir()

    custom_profile: Optional[dict[str, Any]] = None
    if profile_id and profile_id != BUILTIN_PROFILE_ID:
        cfg = load_optimizer_config(config_path)
        custom_profile = next(
            (p for p in cfg["profiles"] if p["id"] == profile_id), None
        )
        if custom_profile is None:
            raise ValueError(f"未找到指定的自定义模型配置: {profile_id}")

    t0 = time.perf_counter()
    files, warnings = read_file_contexts(
        file_paths or [], workspace_dir=workspace_dir
    )

    cs = client if client is not None else ConversationServiceClient()
    history: list[HistoryTurn] = []
    if mode == "deep":
        eff_pid = None if all_projects else (project_id if project_id is not None else (default_project_id() or None))
        history, hist_warnings = gather_history_context(
            draft=draft_clean,
            brain_dir=brain,
            client=cs if cs.is_configured else None,
            project_id=eff_pid,
            all_projects=all_projects or (eff_pid is None),
            conversation_id=conversation_id,
            file_hints=[f.display_name for f in files],
        )
        warnings.extend(hist_warnings)

    meta_prompt = build_optimizer_meta_prompt(
        draft=draft_clean,
        mode=mode,
        style=style,
        files=files,
        history=history,
    )

    if custom_profile is not None:
        eff_model_label = custom_profile["name"] or custom_profile["model"]
        reply = call_custom_model(
            custom_profile,
            meta_prompt,
            timeout=timeout_sec,
            opener=http_opener,
        )
    else:
        eff_model_label = (
            model
            if model in VALID_MODELS
            else (DEFAULT_DEEP_MODEL if mode == "deep" else DEFAULT_FAST_MODEL)
        )
        if not cs.is_configured:
            raise ConversationServiceError(
                "未检测到 Antigravity 内置语言服务环境（ANTIGRAVITY_LS_ADDRESS / ANTIGRAVITY_CSRF_TOKEN）。"
            )
        created = cs.call(
            "CreateConversation",
            {
                "title": "[ephemeral] prompt-optimizer",
                "model": eff_model_label,
                "tags": ["prompt-optimizer-ephemeral"],
                "prompt": [{"text": meta_prompt}],
            },
        )
        temp_cid = str((created.get("conversation") or {}).get("id") or "")
        if not temp_cid:
            raise ConversationServiceError("CreateConversation 未返回有效的 conversation.id。")

        reply = ""
        try:
            deadline = time.perf_counter() + timeout_sec
            run_state = ""
            while time.perf_counter() < deadline:
                time.sleep(0.4)
                info = cs.call("GetConversation", {"conversationId": temp_cid})
                run_state = str((info.get("state") or {}).get("runState") or "")
                if run_state == "RUN_STATE_IDLE":
                    break
            if run_state != "RUN_STATE_IDLE":
                warnings.append(f"优化等待超时（{int(timeout_sec)}s），尝试读取已生成内容。")
            reply = _read_final_planner_response(brain, temp_cid)
        finally:
            try:
                cs.call("DeleteConversation", {"conversationId": temp_cid})
            except Exception as exc:
                warnings.append(f"清理临时优化会话失败（{temp_cid[:8]}）: {exc}")

    if not reply.strip():
        raise RuntimeError("模型未返回有效优化结果，请重试或切换模型。")

    optimized, change_notes = parse_optimizer_output(reply)
    elapsed = round(time.perf_counter() - t0, 2)

    return OptimizationResult(
        optimized_prompt=optimized,
        change_notes=change_notes,
        mode=mode,
        model=eff_model_label,
        style=style,
        elapsed_sec=elapsed,
        used_files=[
            {
                "path": f.path,
                "display_name": f.display_name,
                "total_chars": f.total_chars,
                "truncated": f.truncated,
            }
            for f in files
        ],
        used_history=[
            {
                "conversation_id": h.conversation_id,
                "title": h.title,
                "step_index": h.step_index,
                "short_time": format_short_time(h.created_at),
                "reason": h.reason,
                "preview": normalize_single_line(h.user_prompt)[:120],
            }
            for h in history
        ],
        warnings=warnings,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prompt_optimizer",
        description="Optimize prompts with Antigravity built-in models (fast or deep mode).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_opt = sub.add_parser("optimize", help="Optimize a draft prompt.")
    p_opt.add_argument("draft", help="Draft prompt text (at least 3 chars).")
    p_opt.add_argument("--mode", choices=list(VALID_MODES), default="fast")
    p_opt.add_argument("--model", choices=list(VALID_MODELS), default=None)
    p_opt.add_argument("--style", choices=list(VALID_STYLES), default="dev")
    p_opt.add_argument("--file", dest="files", action="append", default=[], help="Reference file path (repeatable).")
    p_opt.add_argument("--workspace", default="", help="Optional workspace root for relative file paths.")
    p_opt.add_argument("--project-id", default=None)
    p_opt.add_argument("--all-projects", action="store_true")
    p_opt.add_argument("--conversation-id", default=None)
    p_opt.add_argument("--format", choices=["markdown", "json"], default="markdown")

    p_files = sub.add_parser("list-files", help="List text files under a workspace directory.")
    p_files.add_argument("workspace", help="Workspace directory path.")
    p_files.add_argument("--query", default="")
    p_files.add_argument("--limit", type=int, default=40)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list-files":
            items = list_workspace_files(Path(args.workspace), query=args.query, limit=args.limit)
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return 0

        ws = Path(args.workspace).expanduser() if args.workspace else Path.cwd()
        res = optimize_prompt(
            draft=args.draft,
            mode=args.mode,
            model=args.model,
            style=args.style,
            file_paths=args.files,
            workspace_dir=ws,
            project_id=args.project_id,
            all_projects=args.all_projects,
            conversation_id=args.conversation_id,
        )
        if args.format == "json":
            print(json.dumps(asdict(res), ensure_ascii=False, indent=2))
        else:
            print(res.optimized_prompt)
            if res.change_notes:
                print("\n--- 优化要点 ---")
                for n in res.change_notes:
                    print(f"- {n}")
            print(
                f"\n[{res.mode} | {res.model} | {res.elapsed_sec}s | "
                f"files={len(res.used_files)} | history={len(res.used_history)}]"
            )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
