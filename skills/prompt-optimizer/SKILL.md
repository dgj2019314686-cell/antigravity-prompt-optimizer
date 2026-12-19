---
name: prompt-optimizer
description: >-
  Optimize and refine the user's rough draft prompt using Antigravity's
  built-in models before executing, in either Fast mode (current files + draft)
  or Deep mode (historical conversations + current files + draft). Use when the
  user invokes /prompt-optimizer, asks to optimize/polish/enhance a prompt
  ("优化提示词", "润色一下我的问题", "帮我把需求写清楚再执行"), or asks to
  open the Prompt Optimizer sidebar panel.
---

# Prompt Optimizer

Refine a user's rough draft into a clear, actionable prompt that the user can
review and edit before running.

## Two Ways to Use

### 1. Interactive Sidebar Panel (Recommended for drafting & editing)

When the user asks to open the Prompt Optimizer window/panel (or wants to edit
before sending), call the MCP App tool `open_prompt_optimizer` (optionally
passing `draft`, `mode`, `style`, `files`, and `project_id`).

- **Fast mode (`fast`, default `flash_lite`)**: uses only the user's draft +
  selected current reference files.
- **Deep mode (`deep`, default `flash`)**: automatically recalls relevant
  historical turns + recent turns from the chosen project/conversation alongside
  selected files and the draft.

### 2. Inline Chat Optimization (`/prompt-optimizer`)

When the user directly gives a rough prompt in chat and asks you to optimize it
first (without running the task yet):

1. Respect the requested mode:
   - **Fast mode**: inspect only the draft and any explicitly mentioned files.
   - **Deep mode**: inspect relevant prior turns in the current conversation /
     project (or run `scripts/prompt_optimizer.py optimize --mode deep`) plus
     mentioned files.
2. Output the refined prompt clearly inside a copyable block, followed by 2–4
   short bullet points explaining what was clarified or added.
3. **Stop and wait for user approval/edits** — do NOT execute the optimized
   task until the user confirms or modifies it.

## CLI Usage (Optional)

`scripts/prompt_optimizer.py` lives next to this `SKILL.md` (zero third-party
dependencies, Python 3.9+ stdlib):

```powershell
# Fast mode (flash_lite, current file + draft)
python "<SCRIPT>" optimize "给登录页加暗黑模式" --mode fast --file src/login.tsx

# Deep mode (flash, project history + current file + draft)
python "<SCRIPT>" optimize "延续上次的方案补上单元测试" --mode deep --file mcp/server.py
```
