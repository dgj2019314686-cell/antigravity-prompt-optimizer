import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

type OptMode = "fast" | "deep";
type OptStyle = "dev" | "debug" | "concise" | "general";
type OptModel = "flash_lite" | "flash" | "pro";
type HistoryScope = "all" | "project" | "conversation";

interface ProjectItem {
  project_id: string;
  conversation_count: number;
  latest_title: string;
  latest_update_time: string;
}

interface ConvItem {
  conversation_id: string;
  project_id: string;
  title: string;
  archived: boolean;
  update_time: string;
}

interface WsFile {
  path: string;
  rel: string;
  size: number;
}

interface HistoryRef {
  conversation_id: string;
  title: string;
  step_index: number;
  short_time: string;
  reason: string;
  preview: string;
}

interface UsedFileRef {
  path: string;
  display_name: string;
  total_chars: number;
  truncated: boolean;
}

interface ModelProfileSummary {
  id: string;
  name: string;
  provider: "openai_compatible" | "gemini";
  base_url: string;
  model: string;
  has_api_key: boolean;
  api_key_preview: string;
}

interface ModelConfig {
  fastProfile: string;
  deepProfile: string;
  profiles: ModelProfileSummary[];
}

interface InitPayload {
  draft?: string;
  mode?: OptMode;
  style?: OptStyle;
  model?: OptModel;
  files?: string[];
  workspaceDir?: string;
  workspaceFiles?: WsFile[];
  activeProjectId?: string;
  activeConversationId?: string;
  allProjects?: boolean;
  projects?: ProjectItem[];
  conversations?: ConvItem[];
  serviceReady?: boolean;
  modelConfig?: ModelConfig;
  warnings?: string[];
}

interface OptimizePayload {
  optimizedPrompt: string;
  changeNotes: string[];
  mode: OptMode;
  model: OptModel;
  style: OptStyle;
  elapsedSec: number;
  usedFiles: UsedFileRef[];
  usedHistory: HistoryRef[];
  warnings: string[];
}

const MIN_DRAFT = 3;

const PRESETS: Record<
  string,
  { name: string; provider: "openai_compatible" | "gemini"; base_url: string; model: string }
> = {
  deepseek: {
    name: "DeepSeek Chat",
    provider: "openai_compatible",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
  siliconflow: {
    name: "硅基流动 Qwen2.5",
    provider: "openai_compatible",
    base_url: "https://api.siliconflow.cn/v1",
    model: "Qwen/Qwen2.5-7B-Instruct",
  },
  gemini: {
    name: "Gemini 2.5 Flash",
    provider: "gemini",
    base_url: "https://generativelanguage.googleapis.com/v1beta",
    model: "gemini-2.5-flash",
  },
  openrouter: {
    name: "OpenRouter Flash",
    provider: "openai_compatible",
    base_url: "https://openrouter.ai/api/v1",
    model: "google/gemini-2.5-flash",
  },
  ollama: {
    name: "本地 Ollama",
    provider: "openai_compatible",
    base_url: "http://localhost:11434/v1",
    model: "qwen2.5:7b",
  },
};

const state = {
  mode: "fast" as OptMode,
  style: "dev" as OptStyle,
  model: "flash_lite" as OptModel,
  selectedProfileId: "builtin",
  profileManuallyPicked: false,
  modelConfig: {
    fastProfile: "builtin",
    deepProfile: "builtin",
    profiles: [] as ModelProfileSummary[],
  } as ModelConfig,
  settingsOpen: false,
  editingProfileId: "",
  files: [] as string[],
  filePickerOpen: false,
  workspaceDir: "",
  workspaceFiles: [] as WsFile[],
  historyScope: "project" as HistoryScope,
  projectId: "",
  conversationId: "",
  allProjects: true,
  projects: [] as ProjectItem[],
  conversations: [] as ConvItem[],
  optimizing: false,
  serviceReady: false,
  canMessage: false,
  canUpdateContext: false,
  initialized: false,
  lastResult: null as OptimizePayload | null,
};

// StandardSchemaV1 passthrough so custom Antigravity `_meta` keys in ui/message
// results (e.g. `_meta["com.google.antigravity/message"].conversationId`) are preserved.
const PASSTHROUGH_SCHEMA = {
  "~standard": {
    version: 1 as const,
    vendor: "prompt-optimizer",
    validate: (value: unknown) => ({ value }),
  },
};

interface PreparePayload {
  metaPrompt: string;
  mode: OptMode;
  style: OptStyle;
  usedFiles: UsedFileRef[];
  usedHistory: HistoryRef[];
  warnings: string[];
  canServerOptimize?: boolean;
}

interface PollPayload {
  status: "running" | "done";
  optimizedPrompt?: string;
  changeNotes?: string[];
  model?: string;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

const el = {
  profileSelect: document.getElementById("profileSelect") as HTMLSelectElement,
  settingsToggle: document.getElementById("settingsToggle") as HTMLButtonElement,
  settingsPanel: document.getElementById("settingsPanel") as HTMLElement,
  closeSettingsBtn: document.getElementById("closeSettingsBtn") as HTMLButtonElement,
  fastProfileSelect: document.getElementById("fastProfileSelect") as HTMLSelectElement,
  deepProfileSelect: document.getElementById("deepProfileSelect") as HTMLSelectElement,
  savedProfilesList: document.getElementById("savedProfilesList") as HTMLDivElement,
  profileFormTitle: document.getElementById("profileFormTitle") as HTMLDivElement,
  presetPills: document.getElementById("presetPills") as HTMLDivElement,
  profName: document.getElementById("profName") as HTMLInputElement,
  profProvider: document.getElementById("profProvider") as HTMLSelectElement,
  profBaseUrl: document.getElementById("profBaseUrl") as HTMLInputElement,
  profModel: document.getElementById("profModel") as HTMLInputElement,
  profApiKey: document.getElementById("profApiKey") as HTMLInputElement,
  cancelEditProfileBtn: document.getElementById("cancelEditProfileBtn") as HTMLButtonElement,
  saveProfileBtn: document.getElementById("saveProfileBtn") as HTMLButtonElement,
  modeFast: document.getElementById("modeFast") as HTMLButtonElement,
  modeDeep: document.getElementById("modeDeep") as HTMLButtonElement,
  draftInput: document.getElementById("draftInput") as HTMLTextAreaElement,
  stylePills: document.getElementById("stylePills") as HTMLDivElement,
  charCount: document.getElementById("charCount") as HTMLSpanElement,
  optimizeBtn: document.getElementById("optimizeBtn") as HTMLButtonElement,
  optimizeBtnText: document.getElementById("optimizeBtnText") as HTMLSpanElement,
  fileCountSub: document.getElementById("fileCountSub") as HTMLSpanElement,
  toggleFilePicker: document.getElementById("toggleFilePicker") as HTMLButtonElement,
  selectedFiles: document.getElementById("selectedFiles") as HTMLDivElement,
  filePickerBox: document.getElementById("filePickerBox") as HTMLDivElement,
  manualFileInput: document.getElementById("manualFileInput") as HTMLInputElement,
  addManualFileBtn: document.getElementById("addManualFileBtn") as HTMLButtonElement,
  wsDirInput: document.getElementById("wsDirInput") as HTMLInputElement,
  scanWsBtn: document.getElementById("scanWsBtn") as HTMLButtonElement,
  wsFilterInput: document.getElementById("wsFilterInput") as HTMLInputElement,
  wsFileList: document.getElementById("wsFileList") as HTMLDivElement,
  historyPanel: document.getElementById("historyPanel") as HTMLElement,
  previewHistoryBtn: document.getElementById("previewHistoryBtn") as HTMLButtonElement,
  scopeAll: document.getElementById("scopeAll") as HTMLButtonElement,
  scopeProject: document.getElementById("scopeProject") as HTMLButtonElement,
  scopeConv: document.getElementById("scopeConv") as HTMLButtonElement,
  historyPickers: document.getElementById("historyPickers") as HTMLDivElement,
  projectSelect: document.getElementById("projectSelect") as HTMLSelectElement,
  convSelect: document.getElementById("convSelect") as HTMLSelectElement,
  historyPreviewBox: document.getElementById("historyPreviewBox") as HTMLDivElement,
  loadingCard: document.getElementById("loadingCard") as HTMLElement,
  loadingTitle: document.getElementById("loadingTitle") as HTMLDivElement,
  loadingSub: document.getElementById("loadingSub") as HTMLDivElement,
  warnBox: document.getElementById("warnBox") as HTMLDivElement,
  resultCard: document.getElementById("resultCard") as HTMLElement,
  resultMetaBadge: document.getElementById("resultMetaBadge") as HTMLSpanElement,
  reOptimizeBtn: document.getElementById("reOptimizeBtn") as HTMLButtonElement,
  resultEditor: document.getElementById("resultEditor") as HTMLTextAreaElement,
  notesBox: document.getElementById("notesBox") as HTMLDivElement,
  usedRefsBox: document.getElementById("usedRefsBox") as HTMLDivElement,
  sendToChatBtn: document.getElementById("sendToChatBtn") as HTMLButtonElement,
  attachCtxBtn: document.getElementById("attachCtxBtn") as HTMLButtonElement,
  copyResultBtn: document.getElementById("copyResultBtn") as HTMLButtonElement,
  useAsDraftBtn: document.getElementById("useAsDraftBtn") as HTMLButtonElement,
  toast: document.getElementById("toast") as HTMLDivElement,
};

let toastTimer: number | undefined;
function showToast(msg: string): void {
  el.toast.textContent = msg;
  el.toast.classList.add("show");
  if (toastTimer !== undefined) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => el.toast.classList.remove("show"), 2000);
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function shortFileName(p: string): string {
  const parts = p.replace(/\\/g, "/").split("/");
  return parts[parts.length - 1] || p;
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function effectiveHistoryScope(): {
  project_id: string;
  all_projects: boolean;
  conversation_id: string;
} {
  if (state.historyScope === "all") {
    return { project_id: "", all_projects: true, conversation_id: "" };
  }
  if (state.historyScope === "project") {
    return {
      project_id: state.projectId,
      all_projects: !state.projectId,
      conversation_id: "",
    };
  }
  return {
    project_id: state.allProjects ? "" : state.projectId,
    all_projects: state.allProjects || !state.projectId,
    conversation_id: state.conversationId,
  };
}

function populateProfileSelect(sel: HTMLSelectElement, selectedVal: string): void {
  sel.innerHTML = "";
  const builtinOpt = document.createElement("option");
  builtinOpt.value = "builtin";
  builtinOpt.textContent = "Antigravity 内置模型（免配）";
  sel.appendChild(builtinOpt);

  for (const p of state.modelConfig.profiles) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `${p.name} (${p.model})`;
    sel.appendChild(opt);
  }
  const valid =
    selectedVal === "builtin" ||
    state.modelConfig.profiles.some((p) => p.id === selectedVal);
  sel.value = valid ? selectedVal : "builtin";
}

function renderModelSettings(): void {
  el.settingsPanel.classList.toggle("hidden", !state.settingsOpen);
  populateProfileSelect(el.profileSelect, state.selectedProfileId);
  populateProfileSelect(el.fastProfileSelect, state.modelConfig.fastProfile);
  populateProfileSelect(el.deepProfileSelect, state.modelConfig.deepProfile);

  const list = state.modelConfig.profiles;
  if (!list.length) {
    el.savedProfilesList.innerHTML = `<div class="empty-hint">暂无自定义模型（默认使用 Antigravity 内置模型）。可在下方添加 DeepSeek / 硅基流动 / Gemini / Ollama 等，实现 1–3 秒极速优化并自由切换模型。</div>`;
  } else {
    el.savedProfilesList.innerHTML = list
      .map(
        (p) => `
        <div class="profile-row">
          <div class="profile-info">
            <div class="profile-name">${escapeHtml(p.name)}</div>
            <div class="profile-meta">${escapeHtml(p.model)} · ${
              p.has_api_key ? escapeHtml(p.api_key_preview) : "无 Key"
            }</div>
          </div>
          <div class="profile-actions">
            <button class="btn btn-sm btn-ghost" data-prof-action="test" data-prof-id="${escapeHtml(p.id)}" type="button">测试</button>
            <button class="btn btn-sm btn-ghost" data-prof-action="edit" data-prof-id="${escapeHtml(p.id)}" type="button">编辑</button>
            <button class="btn btn-sm btn-ghost" data-prof-action="delete" data-prof-id="${escapeHtml(p.id)}" type="button">删除</button>
          </div>
        </div>`,
      )
      .join("");
  }

  el.profileFormTitle.textContent = state.editingProfileId
    ? `编辑模型：${state.editingProfileId}`
    : "新增自定义模型";
  el.cancelEditProfileBtn.classList.toggle("hidden", !state.editingProfileId);
}

function renderHeaderAndModes(): void {
  const isFast = state.mode === "fast";
  el.modeFast.classList.toggle("active", isFast);
  el.modeFast.setAttribute("aria-selected", String(isFast));
  el.modeDeep.classList.toggle("active", !isFast);
  el.modeDeep.setAttribute("aria-selected", String(!isFast));
  el.historyPanel.classList.toggle("hidden", isFast);
  renderModelSettings();

  for (const btn of el.stylePills.querySelectorAll<HTMLButtonElement>(".style-pill")) {
    btn.classList.toggle("active", btn.dataset.style === state.style);
  }
}

function renderComposerState(): void {
  const len = el.draftInput.value.trim().length;
  el.charCount.textContent = `${len} 字`;
  const disabled = state.optimizing || len < MIN_DRAFT;
  el.optimizeBtn.disabled = disabled;
  el.optimizeBtn.title =
    len < MIN_DRAFT
      ? `请输入至少 ${MIN_DRAFT} 个字符再优化。`
      : "使用 Antigravity 内置模型优化提示词 (Ctrl+Enter)";
  el.optimizeBtnText.textContent = state.optimizing ? "优化中..." : "优化提示词";
}

function renderFiles(): void {
  el.fileCountSub.textContent =
    state.files.length > 0
      ? `(已选 ${state.files.length}/8)`
      : "(可选，最多 8 个)";
  el.toggleFilePicker.textContent = state.filePickerOpen ? "收起选择" : "+ 添加文件";
  el.filePickerBox.classList.toggle("hidden", !state.filePickerOpen);

  if (!state.files.length) {
    el.selectedFiles.innerHTML = `<span class="empty-hint">未附加文件（不选也可直接优化）</span>`;
  } else {
    el.selectedFiles.innerHTML = state.files
      .map(
        (f, idx) => `
        <span class="file-chip" title="${escapeHtml(f)}">
          <span class="file-chip-name">${escapeHtml(shortFileName(f))}</span>
          <button class="chip-x" data-remove-file="${idx}" type="button" aria-label="移除">×</button>
        </span>`,
      )
      .join("");
  }

  // Render workspace file picker list
  const q = el.wsFilterInput.value.trim().toLowerCase();
  const list = state.workspaceFiles.filter((f) => !q || f.rel.toLowerCase().includes(q));
  if (!state.workspaceDir) {
    el.wsFileList.innerHTML = `<div style="padding:8px;font-size:11.5px;color:var(--text-tertiary);">在上方输入工作区目录后点「扫描」，或直接粘贴文件路径添加。</div>`;
  } else if (!list.length) {
    el.wsFileList.innerHTML = `<div style="padding:8px;font-size:11.5px;color:var(--text-tertiary);">未找到匹配文件</div>`;
  } else {
    const selectedSet = new Set(state.files.map((x) => x.toLowerCase()));
    el.wsFileList.innerHTML = list
      .slice(0, 40)
      .map((f) => {
        const isSel = selectedSet.has(f.path.toLowerCase());
        return `
          <div class="file-row ${isSel ? "selected" : ""}" data-toggle-ws-file="${escapeHtml(f.path)}">
            <span class="file-row-rel" title="${escapeHtml(f.path)}">${escapeHtml(f.rel)}</span>
            <span>${isSel ? "✓" : "+"}</span>
          </div>`;
      })
      .join("");
  }
}

function renderHistoryControls(): void {
  el.scopeAll.classList.toggle("active", state.historyScope === "all");
  el.scopeProject.classList.toggle("active", state.historyScope === "project");
  el.scopeConv.classList.toggle("active", state.historyScope === "conversation");

  el.historyPickers.classList.toggle("hidden", state.historyScope === "all");
  el.convSelect.classList.toggle("hidden", state.historyScope !== "conversation");

  const psel = el.projectSelect;
  psel.innerHTML = "";
  if (state.historyScope === "conversation") {
    const allOpt = document.createElement("option");
    allOpt.value = "__ALL__";
    allOpt.textContent = "全部项目的对话";
    psel.appendChild(allOpt);
  }
  for (const p of state.projects) {
    if (!p.project_id) continue;
    const opt = document.createElement("option");
    opt.value = p.project_id;
    const label =
      p.latest_title.length > 20 ? p.latest_title.slice(0, 20) + "…" : p.latest_title;
    opt.textContent = `项目: ${label} (${p.conversation_count}对话)`;
    psel.appendChild(opt);
  }
  if (!psel.options.length) {
    const opt = document.createElement("option");
    opt.value = "__ALL__";
    opt.textContent = "全部项目";
    psel.appendChild(opt);
  }
  if (state.historyScope === "project") {
    if (!state.projectId && psel.options[0].value !== "__ALL__") {
      state.projectId = psel.options[0].value;
      state.allProjects = false;
    }
    psel.value = state.projectId || psel.options[0].value;
  } else {
    psel.value = state.allProjects || !state.projectId ? "__ALL__" : state.projectId;
  }

  const csel = el.convSelect;
  csel.innerHTML = "";
  for (const c of state.conversations) {
    const opt = document.createElement("option");
    opt.value = c.conversation_id;
    const t = c.title.length > 24 ? c.title.slice(0, 24) + "…" : c.title;
    opt.textContent = `${c.archived ? "[归档] " : ""}${t}`;
    csel.appendChild(opt);
  }
  if (!csel.options.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "暂无可选对话";
    csel.appendChild(opt);
    state.conversationId = "";
  } else {
    if (!state.conversations.some((c) => c.conversation_id === state.conversationId)) {
      state.conversationId = state.conversations[0].conversation_id;
    }
    csel.value = state.conversationId;
  }
}

function renderResult(): void {
  const res = state.lastResult;
  el.resultCard.classList.toggle("hidden", !res);
  el.sendToChatBtn.classList.toggle("hidden", !state.canMessage);
  el.attachCtxBtn.classList.toggle("hidden", !state.canUpdateContext);
  if (!res) return;

  const modeLabel = res.mode === "deep" ? "深度模式" : "快速模式";
  el.resultMetaBadge.textContent = `${modeLabel} · ${res.model} · ${res.elapsedSec}s`;

  if (res.changeNotes.length) {
    el.notesBox.classList.remove("hidden");
    el.notesBox.innerHTML = `
      <div style="font-weight:600;color:var(--text-primary);">本次优化要点</div>
      <ul>${res.changeNotes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul>
    `;
  } else {
    el.notesBox.classList.add("hidden");
  }

  if (res.usedFiles.length || res.usedHistory.length) {
    el.usedRefsBox.classList.remove("hidden");
    const fileBadges = res.usedFiles
      .map(
        (f) =>
          `<div class="ref-item"><span class="ref-tag">文件</span>${escapeHtml(f.display_name)}${
            f.truncated ? " (已截断)" : ""
          }</div>`,
      )
      .join("");
    const histBadges = res.usedHistory
      .map(
        (h) =>
          `<div class="ref-item"><span class="ref-tag">${escapeHtml(h.reason)}</span><strong>${escapeHtml(
            h.title,
          )}</strong> #${h.step_index} — ${escapeHtml(h.preview)}</div>`,
      )
      .join("");
    el.usedRefsBox.innerHTML = `
      <details>
        <summary style="cursor:pointer;font-weight:600;color:var(--text-primary);">
          已参考上下文：${res.usedFiles.length} 个文件 · ${res.usedHistory.length} 条历史对话
        </summary>
        <div class="ref-list">${fileBadges}${histBadges}</div>
      </details>
    `;
  } else {
    el.usedRefsBox.classList.add("hidden");
  }

  if (res.warnings.length) {
    el.warnBox.classList.remove("hidden");
    el.warnBox.textContent = res.warnings.join("；");
  } else {
    el.warnBox.classList.add("hidden");
  }
}

function renderAll(): void {
  renderHeaderAndModes();
  renderComposerState();
  renderFiles();
  renderHistoryControls();
  renderResult();
}

const app = new App({ name: "Prompt Optimizer", version: "0.1.0" }, {});

function applyInitPayload(data: InitPayload | undefined): void {
  if (!data) return;
  state.initialized = true;
  if (data.mode === "fast" || data.mode === "deep") state.mode = data.mode;
  if (
    data.style === "dev" ||
    data.style === "debug" ||
    data.style === "concise" ||
    data.style === "general"
  ) {
    state.style = data.style;
  }
  if (data.model === "flash_lite" || data.model === "flash" || data.model === "pro") {
    state.model = data.model;
  }
  if (typeof data.draft === "string" && data.draft) {
    el.draftInput.value = data.draft;
  }
  if (Array.isArray(data.files) && data.files.length) {
    state.files = data.files.slice(0, 8);
  }
  state.workspaceDir = data.workspaceDir ?? "";
  el.wsDirInput.value = state.workspaceDir;
  state.workspaceFiles = data.workspaceFiles ?? [];
  state.projectId = data.activeProjectId ?? "";
  state.conversationId = data.activeConversationId ?? "";
  state.allProjects = Boolean(data.allProjects) || !state.projectId;
  state.historyScope = state.conversationId
    ? "conversation"
    : state.allProjects
      ? "all"
      : "project";
  state.projects = data.projects ?? [];
  state.conversations = data.conversations ?? [];
  state.serviceReady = Boolean(data.serviceReady);
  if (data.modelConfig) {
    state.modelConfig = data.modelConfig;
    state.selectedProfileId =
      state.mode === "deep"
        ? data.modelConfig.deepProfile
        : data.modelConfig.fastProfile;
  }
  if (data.warnings?.length) {
    el.warnBox.classList.remove("hidden");
    el.warnBox.textContent = data.warnings.join("；");
  } else {
    el.warnBox.classList.add("hidden");
  }
  renderAll();
}

let loadingTimer: number | undefined;

async function runOptimizeViaHostBridge(
  draft: string,
  hScope: { project_id: string; all_projects: boolean; conversation_id: string },
  startedMs: number,
): Promise<void> {
  // Step 1: Assemble Fast or Deep meta-prompt from local files & disk history
  const prepRes = await app.callServerTool({
    name: "po_prepare_prompt",
    arguments: {
      draft,
      mode: state.mode,
      style: state.style,
      files: state.files,
      workspace_dir: state.workspaceDir,
      project_id: state.mode === "deep" ? hScope.project_id : "",
      all_projects: state.mode === "deep" ? hScope.all_projects : false,
      conversation_id: state.mode === "deep" ? hScope.conversation_id : "",
    },
  });
  const prepared = prepRes.structuredContent as unknown as PreparePayload | undefined;
  if (prepRes.isError || !prepared) {
    const msg =
      prepRes.content?.[0]?.type === "text" ? prepRes.content[0].text : "组装上下文失败";
    el.warnBox.classList.remove("hidden");
    el.warnBox.textContent = msg;
    showToast("优化失败");
    return;
  }

  // If in global full-page view without host `message` capability, let user copy the meta-prompt
  if (!state.canMessage) {
    state.lastResult = {
      optimizedPrompt: prepared.metaPrompt,
      changeNotes: [
        "当前为左侧全局全屏页，宿主未开放内置对话通道。",
        "建议从右侧辅助面板（+ → Prompt Optimizer）打开，即可自动调用内置模型并一键发送到当前对话。",
        "下方已为你组装好包含参考文件与历史的优化请求，可直接复制使用。",
      ],
      mode: prepared.mode,
      model: state.model,
      style: prepared.style,
      elapsedSec: Number(((Date.now() - startedMs) / 1000).toFixed(2)),
      usedFiles: prepared.usedFiles,
      usedHistory: prepared.usedHistory,
      warnings: prepared.warnings,
    };
    el.resultEditor.value = prepared.metaPrompt;
    renderResult();
    showToast("请从右侧 + 面板打开以直接调用内置模型");
    return;
  }

  // Step 2: Ask Antigravity host to run a background conversation in the same project
  el.loadingTitle.textContent =
    state.mode === "deep"
      ? "深度优化中（已调用内置模型后台会话）..."
      : "快速优化中（已调用内置模型后台会话）...";

  const msgResp = (await app.request(
    {
      method: "ui/message",
      params: {
        role: "user",
        content: [{ type: "text", text: prepared.metaPrompt }],
        _meta: {
          "com.google.antigravity/message": { target: "new" },
        },
      },
    },
    PASSTHROUGH_SCHEMA as never,
  )) as {
    isError?: boolean;
    _meta?: Record<string, { conversationId?: string }>;
  };

  const bgCid = msgResp?._meta?.["com.google.antigravity/message"]?.conversationId;
  if (msgResp?.isError || !bgCid) {
    el.warnBox.classList.remove("hidden");
    el.warnBox.textContent =
      "宿主未能启动后台优化会话。请确认是从右侧辅助面板（+ → Prompt Optimizer）打开的。";
    showToast("启动后台优化失败");
    return;
  }

  // Step 3: Poll local transcript until PLANNER_RESPONSE finishes
  const deadline = Date.now() + 75_000;
  while (Date.now() < deadline) {
    await sleep(600);
    const pollRes = await app.callServerTool({
      name: "po_poll_result",
      arguments: { conversation_id: bgCid },
    });
    const polled = pollRes.structuredContent as unknown as PollPayload | undefined;
    if (polled?.status === "done" && polled.optimizedPrompt) {
      const elapsedSec = Number(((Date.now() - startedMs) / 1000).toFixed(2));
      state.lastResult = {
        optimizedPrompt: polled.optimizedPrompt,
        changeNotes: polled.changeNotes ?? [],
        mode: prepared.mode,
        model: (polled.model as OptModel) || state.model,
        style: prepared.style,
        elapsedSec,
        usedFiles: prepared.usedFiles,
        usedHistory: prepared.usedHistory,
        warnings: prepared.warnings,
      };
      el.resultEditor.value = polled.optimizedPrompt;
      renderResult();
      el.resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
      showToast(`优化完成 (${elapsedSec}s)`);
      return;
    }
  }

  el.warnBox.classList.remove("hidden");
  el.warnBox.textContent = `等待内置模型响应超时（后台会话 ${bgCid.slice(0, 8)}），请重试。`;
  showToast("优化超时");
}

async function runOptimize(): Promise<void> {
  const draft = el.draftInput.value.trim();
  if (draft.length < MIN_DRAFT) {
    showToast(`请输入至少 ${MIN_DRAFT} 个字符再优化。`);
    return;
  }
  if (state.optimizing) return;

  const useCustomProfile = state.selectedProfileId !== "builtin";
  const selectedProfObj = state.modelConfig.profiles.find(
    (p) => p.id === state.selectedProfileId,
  );
  const activeLabel = useCustomProfile
    ? selectedProfObj?.name || state.selectedProfileId
    : "Antigravity 内置模型";

  state.optimizing = true;
  el.warnBox.classList.add("hidden");
  el.loadingCard.classList.remove("hidden");
  el.loadingTitle.textContent =
    state.mode === "deep"
      ? `深度优化中（召回历史 + ${activeLabel}）...`
      : `快速优化中（${activeLabel}）...`;
  const started = Date.now();
  const subSuffix = useCustomProfile
    ? "直连自定义模型（无后台对话残留）"
    : state.serviceReady
      ? "临时会话用完会自动清理"
      : "正在后台调用 Antigravity 内置模型";
  el.loadingSub.textContent = `已用 0.0s · ${subSuffix}`;
  if (loadingTimer !== undefined) window.clearInterval(loadingTimer);
  loadingTimer = window.setInterval(() => {
    const sec = ((Date.now() - started) / 1000).toFixed(1);
    el.loadingSub.textContent = `已用 ${sec}s · ${subSuffix}`;
  }, 200);
  renderComposerState();

  try {
    const hScope = effectiveHistoryScope();
    if (!useCustomProfile && !state.serviceReady) {
      await runOptimizeViaHostBridge(draft, hScope, started);
      return;
    }

    const res = await app.callServerTool({
      name: "po_optimize",
      arguments: {
        draft,
        mode: state.mode,
        model: state.model,
        profile_id: useCustomProfile ? state.selectedProfileId : "builtin",
        style: state.style,
        files: state.files,
        workspace_dir: state.workspaceDir,
        project_id: state.mode === "deep" ? hScope.project_id : "",
        all_projects: state.mode === "deep" ? hScope.all_projects : false,
        conversation_id: state.mode === "deep" ? hScope.conversation_id : "",
      },
    });
    const payload = res.structuredContent as unknown as OptimizePayload | undefined;
    if (res.isError || !payload) {
      const msg =
        res.content?.[0]?.type === "text" ? res.content[0].text : "优化失败，请重试。";
      el.warnBox.classList.remove("hidden");
      el.warnBox.textContent = msg;
      showToast("优化失败");
    } else {
      state.lastResult = payload;
      el.resultEditor.value = payload.optimizedPrompt;
      renderResult();
      el.resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
      showToast(`优化完成 (${payload.elapsedSec}s)`);
    }
  } catch (err) {
    el.warnBox.classList.remove("hidden");
    el.warnBox.textContent = `优化请求出错：${err instanceof Error ? err.message : String(err)}`;
  } finally {
    state.optimizing = false;
    if (loadingTimer !== undefined) {
      window.clearInterval(loadingTimer);
      loadingTimer = undefined;
    }
    el.loadingCard.classList.add("hidden");
    renderComposerState();
  }
}

async function scanWorkspaceFiles(): Promise<void> {
  const dir = el.wsDirInput.value.trim();
  if (!dir) {
    showToast("请先输入工作区目录路径");
    return;
  }
  state.workspaceDir = dir;
  try {
    const res = await app.callServerTool({
      name: "po_list_files",
      arguments: { workspace_dir: dir, query: el.wsFilterInput.value.trim(), limit: 50 },
    });
    const payload = res.structuredContent as
      | { workspaceDir?: string; files?: WsFile[] }
      | undefined;
    if (payload) {
      state.workspaceDir = payload.workspaceDir || dir;
      state.workspaceFiles = payload.files ?? [];
      renderFiles();
      showToast(`扫描到 ${state.workspaceFiles.length} 个文本文件`);
    }
  } catch (err) {
    showToast(`扫描失败: ${err instanceof Error ? err.message : String(err)}`);
  }
}

async function refreshHistoryList(): Promise<void> {
  try {
    const hScope = effectiveHistoryScope();
    const res = await app.callServerTool({
      name: "po_refresh_context",
      arguments: {
        project_id: hScope.project_id,
        all_projects: hScope.all_projects,
      },
    });
    const payload = res.structuredContent as
      | { projects?: ProjectItem[]; conversations?: ConvItem[] }
      | undefined;
    if (payload) {
      if (payload.projects) state.projects = payload.projects;
      if (payload.conversations) state.conversations = payload.conversations;
      renderHistoryControls();
    }
  } catch (err) {
    showToast(`刷新历史列表失败: ${err instanceof Error ? err.message : String(err)}`);
  }
}

async function previewHistory(): Promise<void> {
  const hScope = effectiveHistoryScope();
  el.previewHistoryBtn.disabled = true;
  el.previewHistoryBtn.textContent = "检索中...";
  try {
    const res = await app.callServerTool({
      name: "po_preview_history",
      arguments: {
        draft: el.draftInput.value.trim(),
        files: state.files,
        project_id: hScope.project_id,
        all_projects: hScope.all_projects,
        conversation_id: hScope.conversation_id,
      },
    });
    const payload = res.structuredContent as { history?: HistoryRef[] } | undefined;
    const list = payload?.history ?? [];
    el.historyPreviewBox.classList.remove("hidden");
    if (!list.length) {
      el.historyPreviewBox.innerHTML = `<div class="empty-hint">该范围内暂无可参考的历史提问</div>`;
    } else {
      el.historyPreviewBox.innerHTML = list
        .map(
          (h) =>
            `<div class="ref-item"><span class="ref-tag">${escapeHtml(h.reason)}</span><strong>${escapeHtml(
              h.title,
            )}</strong> #${h.step_index} — ${escapeHtml(h.preview)}</div>`,
        )
        .join("");
    }
  } catch (err) {
    showToast(`预览失败: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    el.previewHistoryBtn.disabled = false;
    el.previewHistoryBtn.textContent = "预览命中历史";
  }
}

function addFilePath(raw: string): void {
  const cleaned = raw.trim().replace(/^["']|["']$/g, "");
  if (!cleaned) return;
  if (state.files.length >= 8) {
    showToast("最多附加 8 个参考文件");
    return;
  }
  if (!state.files.some((f) => f.toLowerCase() === cleaned.toLowerCase())) {
    state.files.push(cleaned);
    renderFiles();
  }
}

function toggleFilePath(pathStr: string): void {
  const idx = state.files.findIndex((f) => f.toLowerCase() === pathStr.toLowerCase());
  if (idx >= 0) {
    state.files.splice(idx, 1);
  } else {
    if (state.files.length >= 8) {
      showToast("最多附加 8 个参考文件");
      return;
    }
    state.files.push(pathStr);
  }
  renderFiles();
}

function resetProfileForm(): void {
  state.editingProfileId = "";
  el.profName.value = "";
  el.profProvider.value = "openai_compatible";
  el.profBaseUrl.value = "";
  el.profModel.value = "";
  el.profApiKey.value = "";
  el.profApiKey.placeholder = "API Key（本地 Ollama 可留空）";
  renderModelSettings();
}

async function saveProfileForm(): Promise<void> {
  const name = el.profName.value.trim();
  const provider = el.profProvider.value as "openai_compatible" | "gemini";
  const base_url = el.profBaseUrl.value.trim();
  const model = el.profModel.value.trim();
  const api_key = el.profApiKey.value.trim();
  if (!model) {
    showToast("请填写模型 ID");
    return;
  }
  el.saveProfileBtn.disabled = true;
  try {
    const res = await app.callServerTool({
      name: "po_save_profile",
      arguments: {
        id: state.editingProfileId,
        name: name || model,
        provider,
        base_url,
        model,
        api_key,
      },
    });
    const sc = res.structuredContent as { modelConfig?: ModelConfig } | undefined;
    if (res.isError || !sc?.modelConfig) {
      const msg = res.content?.[0]?.type === "text" ? res.content[0].text : "保存失败";
      showToast(msg);
      return;
    }
    state.modelConfig = sc.modelConfig;
    resetProfileForm();
    showToast("模型配置已保存");
  } catch (err) {
    showToast(`保存失败: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    el.saveProfileBtn.disabled = false;
  }
}

async function saveModeDefaults(): Promise<void> {
  try {
    const res = await app.callServerTool({
      name: "po_set_mode_profiles",
      arguments: {
        fast_profile: el.fastProfileSelect.value,
        deep_profile: el.deepProfileSelect.value,
      },
    });
    const sc = res.structuredContent as { modelConfig?: ModelConfig } | undefined;
    if (sc?.modelConfig) {
      state.modelConfig = sc.modelConfig;
      if (!state.profileManuallyPicked) {
        state.selectedProfileId =
          state.mode === "deep"
            ? sc.modelConfig.deepProfile
            : sc.modelConfig.fastProfile;
      }
      renderModelSettings();
      showToast("已更新模式默认模型");
    }
  } catch (err) {
    showToast(`更新失败: ${err instanceof Error ? err.message : String(err)}`);
  }
}

// Event listeners
el.modeFast.addEventListener("click", () => {
  state.mode = "fast";
  state.model = "flash_lite";
  state.profileManuallyPicked = false;
  state.selectedProfileId = state.modelConfig.fastProfile;
  renderHeaderAndModes();
});

el.modeDeep.addEventListener("click", () => {
  state.mode = "deep";
  state.model = "flash";
  state.profileManuallyPicked = false;
  state.selectedProfileId = state.modelConfig.deepProfile;
  renderHeaderAndModes();
  if (!state.projects.length) void refreshHistoryList();
});

el.profileSelect.addEventListener("change", () => {
  state.selectedProfileId = el.profileSelect.value;
  state.profileManuallyPicked = true;
});

el.settingsToggle.addEventListener("click", () => {
  state.settingsOpen = !state.settingsOpen;
  renderModelSettings();
});

el.closeSettingsBtn.addEventListener("click", () => {
  state.settingsOpen = false;
  renderModelSettings();
});

el.fastProfileSelect.addEventListener("change", () => void saveModeDefaults());
el.deepProfileSelect.addEventListener("change", () => void saveModeDefaults());
el.saveProfileBtn.addEventListener("click", () => void saveProfileForm());
el.cancelEditProfileBtn.addEventListener("click", () => resetProfileForm());

el.presetPills.addEventListener("click", (ev) => {
  const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>("[data-preset]");
  if (!btn?.dataset.preset) return;
  const preset = PRESETS[btn.dataset.preset];
  if (!preset) return;
  state.editingProfileId = "";
  el.profName.value = preset.name;
  el.profProvider.value = preset.provider;
  el.profBaseUrl.value = preset.base_url;
  el.profModel.value = preset.model;
  el.profApiKey.value = "";
  el.profApiKey.placeholder =
    btn.dataset.preset === "ollama" ? "本地 Ollama 无需 API Key" : "请输入 API Key";
  renderModelSettings();
});

el.savedProfilesList.addEventListener("click", (ev) => {
  const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>("[data-prof-action]");
  if (!btn) return;
  const action = btn.dataset.profAction;
  const pid = btn.dataset.profId ?? "";
  const prof = state.modelConfig.profiles.find((p) => p.id === pid);

  if (action === "edit" && prof) {
    state.editingProfileId = prof.id;
    el.profName.value = prof.name;
    el.profProvider.value = prof.provider;
    el.profBaseUrl.value = prof.base_url;
    el.profModel.value = prof.model;
    el.profApiKey.value = "";
    el.profApiKey.placeholder = prof.has_api_key
      ? `留空则保留原 Key (${prof.api_key_preview})`
      : "可选 API Key";
    renderModelSettings();
  } else if (action === "delete") {
    void (async () => {
      const res = await app.callServerTool({
        name: "po_delete_profile",
        arguments: { id: pid },
      });
      const sc = res.structuredContent as { modelConfig?: ModelConfig } | undefined;
      if (sc?.modelConfig) {
        state.modelConfig = sc.modelConfig;
        if (state.selectedProfileId === pid) state.selectedProfileId = "builtin";
        if (state.editingProfileId === pid) resetProfileForm();
        else renderModelSettings();
        showToast("已删除模型配置");
      }
    })();
  } else if (action === "test") {
    btn.disabled = true;
    btn.textContent = "测试中...";
    void (async () => {
      try {
        const res = await app.callServerTool({
          name: "po_test_profile",
          arguments: { id: pid },
        });
        const sc = res.structuredContent as { ok?: boolean; elapsedSec?: number } | undefined;
        if (res.isError || !sc?.ok) {
          const msg = res.content?.[0]?.type === "text" ? res.content[0].text : "连通失败";
          showToast(msg);
        } else {
          showToast(`连通成功 (${sc.elapsedSec}s)`);
        }
      } catch (err) {
        showToast(`连通失败: ${err instanceof Error ? err.message : String(err)}`);
      } finally {
        btn.disabled = false;
        btn.textContent = "测试";
      }
    })();
  }
});

el.stylePills.addEventListener("click", (ev) => {
  const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>(".style-pill");
  if (!btn?.dataset.style) return;
  state.style = btn.dataset.style as OptStyle;
  renderHeaderAndModes();
});

el.draftInput.addEventListener("input", () => renderComposerState());
el.draftInput.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
    ev.preventDefault();
    void runOptimize();
  }
});

el.optimizeBtn.addEventListener("click", () => void runOptimize());
el.reOptimizeBtn.addEventListener("click", () => void runOptimize());

el.toggleFilePicker.addEventListener("click", () => {
  state.filePickerOpen = !state.filePickerOpen;
  renderFiles();
});

el.addManualFileBtn.addEventListener("click", () => {
  addFilePath(el.manualFileInput.value);
  el.manualFileInput.value = "";
});

el.manualFileInput.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") {
    ev.preventDefault();
    addFilePath(el.manualFileInput.value);
    el.manualFileInput.value = "";
  }
});

el.scanWsBtn.addEventListener("click", () => void scanWorkspaceFiles());
el.wsFilterInput.addEventListener("input", () => renderFiles());

el.selectedFiles.addEventListener("click", (ev) => {
  const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>("button[data-remove-file]");
  if (!btn) return;
  const idx = Number(btn.dataset.removeFile);
  if (!Number.isNaN(idx)) {
    state.files.splice(idx, 1);
    renderFiles();
  }
});

el.wsFileList.addEventListener("click", (ev) => {
  const row = (ev.target as HTMLElement | null)?.closest<HTMLElement>("[data-toggle-ws-file]");
  if (!row?.dataset.toggleWsFile) return;
  toggleFilePath(row.dataset.toggleWsFile);
});

function setHistoryScope(next: HistoryScope): void {
  if (state.historyScope === next) return;
  state.historyScope = next;
  if (next === "all") {
    state.allProjects = true;
  } else if (next === "project") {
    const named = state.projects.filter((p) => p.project_id);
    if (!state.projectId && named.length) state.projectId = named[0].project_id;
    state.allProjects = !state.projectId;
  }
  el.historyPreviewBox.classList.add("hidden");
  renderHistoryControls();
  void refreshHistoryList();
}

el.scopeAll.addEventListener("click", () => setHistoryScope("all"));
el.scopeProject.addEventListener("click", () => setHistoryScope("project"));
el.scopeConv.addEventListener("click", () => setHistoryScope("conversation"));
el.previewHistoryBtn.addEventListener("click", () => void previewHistory());

el.projectSelect.addEventListener("change", () => {
  const val = el.projectSelect.value;
  if (val === "__ALL__") {
    state.allProjects = true;
    state.projectId = "";
  } else {
    state.allProjects = false;
    state.projectId = val;
  }
  state.conversationId = "";
  el.historyPreviewBox.classList.add("hidden");
  void refreshHistoryList();
});

el.convSelect.addEventListener("change", () => {
  state.conversationId = el.convSelect.value;
  el.historyPreviewBox.classList.add("hidden");
});

el.sendToChatBtn.addEventListener("click", async () => {
  const text = el.resultEditor.value.trim();
  if (!text || !state.canMessage) return;
  el.sendToChatBtn.disabled = true;
  try {
    await app.sendMessage({
      role: "user",
      content: [{ type: "text", text }],
    });
    showToast("已发送到当前对话！");
  } catch (err) {
    showToast(`发送失败: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    el.sendToChatBtn.disabled = false;
  }
});

el.attachCtxBtn.addEventListener("click", async () => {
  const text = el.resultEditor.value.trim();
  if (!text || !state.canUpdateContext) return;
  try {
    await app.updateModelContext({
      content: [
        {
          type: "text",
          text,
          _meta: { "com.google.antigravity/ui": { label: "优化后的提示词" } },
        } as unknown as { type: "text"; text: string },
      ],
    });
    showToast("已附加到下条消息上下文");
  } catch (err) {
    showToast(`附加失败: ${err instanceof Error ? err.message : String(err)}`);
  }
});

el.copyResultBtn.addEventListener("click", async () => {
  const text = el.resultEditor.value.trim();
  if (!text) return;
  const ok = await copyText(text);
  showToast(ok ? "已复制优化后的提示词" : "复制失败");
});

el.useAsDraftBtn.addEventListener("click", () => {
  const text = el.resultEditor.value.trim();
  if (!text) return;
  el.draftInput.value = text;
  el.draftInput.focus();
  renderComposerState();
  showToast("已放回草稿区，可调整后再次优化");
});

// Register MCP App handlers BEFORE connect()
app.ontoolresult = (result) => {
  applyInitPayload(result.structuredContent as unknown as InitPayload | undefined);
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function boot(): Promise<void> {
  try {
    await app.connect();
    const ctx = app.getHostContext();
    if (ctx?.theme) applyDocumentTheme(ctx.theme);
    if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);

    const caps = app.getHostCapabilities() as Record<string, unknown> | undefined;
    state.canMessage = Boolean(caps?.message);
    state.canUpdateContext = Boolean(caps?.updateModelContext);
    renderAll();

    // Self-healing fallback if host didn't deliver ontoolresult on cold open
    window.setTimeout(() => {
      if (!state.initialized) {
        void refreshHistoryList();
      }
    }, 700);
  } catch (err) {
    el.warnBox.classList.remove("hidden");
    el.warnBox.textContent = `无法连接 MCP App 宿主：${
      err instanceof Error ? err.message : String(err)
    }`;
  }
}

void boot();
