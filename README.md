# antigravity-prompt-optimizer

> **Prompt Optimizer** (`prompt-optimizer`) — Refine rough draft prompts with [Google Antigravity](https://antigravity.google)'s built-in models via an **interactive sidebar UI panel (MCP App)** or **chat skill / CLI**, with **zero runtime dependencies** and **zero extra API keys**.

在 Antigravity 侧边栏直接打开**提示词优化器**，输入粗略想法后调用 Antigravity 内置模型自动优化，并在面板内自由**审查、修改**后再一键发送到当前对话。

---

## Features / 核心特性

- **两种优化模式一键切换**：
  - **⚡ 快速模式（Fast，默认 `flash_lite`）**：只看**当前附加的参考文件 + 你的输入草稿**，响应快、省额度。
  - **🧠 深度模式（Deep，默认 `flash`）**：自动从所选项目/对话的**历史对话记录**中语义召回最相关的过往提问与回复摘要 + 近期轮次脉络，再结合**当前参考文件 + 草稿**深度改写，上下文更连贯。
- **默认免配内置模型 + 可选自由切换任意外部/本地模型**：
  - **Antigravity 内置模型（默认，免配置）**：在右侧辅助面板直接通过官方 MCP App 后台会话桥接调用当前内置模型，零 API Key 开箱即用；CLI 模式调用本地 `ConversationService`（`flash_lite` / `flash` / `pro`）并自动销毁临时会话。
  - **可选自定义模型（1–3 秒极速、零后台对话残留）**：点击顶部 `⚙ 模型` 抽屉即可添加 **DeepSeek、硅基流动、Gemini API、OpenRouter、本地 Ollama** 或任意 OpenAI 兼容接口，支持测试连通性，并可**为快速模式和深度模式分别绑定默认模型**。密钥仅保存在本机 `~/.gemini/antigravity/cache/prompt_optimizer_config.json`（脱敏展示、绝不进仓库）。
- **审查修改后再发送**：
  - 生成结果呈现在可自由编辑的文本框里，同时透明展示「本次优化要点」与「已参考的文件 / 历史对话」。
  - 确认满意后可一键 **「发送到当前对话」**、**「附加为下条上下文」**、**「复制」** 或 **「继续二轮优化」**。
- **4 种优化风格 + 安全文件快选**：
  - 内置 `工程开发`、`排错调试`、`精简精准`、`通用清晰` 4 种风格。
  - 支持直接粘贴路径或扫描工作区勾选最多 8 个文本文件（自动跳过二进制文件并做智能截断）。
- **零运行时依赖**：纯 Python 3.9+ 标准库实现 CLI 与 MCP App 服务端，前端已预打包为单文件 `ui/dist/app.html`。

---

## Installation / 安装到 Antigravity

### 方式一：通过 Antigravity CLI 一行安装（推荐）

```bash
agy plugin install https://github.com/dgj2019314686-cell/antigravity-prompt-optimizer
```

### 方式二：手动克隆到插件目录（`prompt-optimizer`）

- **Windows (PowerShell)**
  ```powershell
  git clone https://github.com/dgj2019314686-cell/antigravity-prompt-optimizer.git "$env:USERPROFILE\.gemini\config\plugins\prompt-optimizer"
  ```
  > 注意：Antigravity 在 Windows 上扫描插件目录时会跳过 Junction/符号链接，请使用实体目录（`git clone` 或运行本仓库的 `tools/sync-local.ps1` 复制）。

- **macOS / Linux**
  ```bash
  git clone https://github.com/dgj2019314686-cell/antigravity-prompt-optimizer.git ~/.gemini/config/plugins/prompt-optimizer
  ```
  > 若系统只有 `python3` 没有 `python`，请将 `mcp_config.json` 中的 `"command": "python"` 改为 `"python3"`。

---

## Usage / 使用方式

### 1. 侧边栏 UI 窗口（推荐）
1. 在右侧辅助面板点 **`+` → Prompt Optimizer**（或在左侧边栏点 **Prompt Optimizer**）。
2. 选择 **「快速模式」** 或 **「深度模式」**，按需勾选参考文件与风格（深度模式还可自选全部项目 / 单个项目 / 单个对话，并预览将命中的历史）。
3. 输入至少 3 个字的粗略想法，点 **「优化提示词」**（或按 `Ctrl+Enter`）。
4. 在下方编辑框审查修改优化结果，点击 **「发送到当前对话」** 即可开始执行！

### 2. 对话内直接调用 Skill
直接对 Agent 说：
- “打开 Prompt Optimizer 侧边栏面板”
- “/prompt-optimizer 帮我先用快速模式优化这条需求再执行：……”

### 3. CLI 直接调用

```powershell
# 快速模式（仅当前文件 + 草稿）
python skills/prompt-optimizer/scripts/prompt_optimizer.py optimize "给网页加个暗黑模式切换" --mode fast --file src/app.tsx

# 深度模式（结合当前项目历史对话 + 文件 + 草稿）
python skills/prompt-optimizer/scripts/prompt_optimizer.py optimize "按之前讨论的方案补上单测" --mode deep --file mcp/server.py
```

---

## Development / 二次开发

```powershell
# 运行全部单元测试
python -m unittest discover -s tests -v

# 修改 ui/src 后重新打包单文件 ui/dist/app.html（含语法校验）
cd ui
npm install
npm run build

# 同步到本机 Antigravity 插件目录
.\tools\sync-local.ps1
```

## License

MIT © [GuoJun Ding](https://github.com/dgj2019314686-cell)
