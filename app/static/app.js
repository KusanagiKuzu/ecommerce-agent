import { $, $$, api, busy, button, chatRequest, download, el, empty, fields, fmt, markdownToHtml, options, output, pct, platform, status, streamChatSession, submit, table, timestamp } from "./ui.js";
import { mountResearch } from "./selection-workbench.js?v=4";
import { mountMcp } from "./mcp-settings.js?v=3";

const loadMarket = mountResearch($(".research[data-kind='market']"));
const loadConsumers = mountResearch($(".research[data-kind='consumer']"));
let conversation = "";
let historyRequest = 0;
let sessionListRequest = 0;
let pendingTimer;
let activeChatAbort = null;
let activeStreamConversation = "";
let sessionSearchTimer;
let currentChatHistory = [];
let chatSessionsCache = [];
const recentTurnTraces = new Map();
const chatWorkspace = $(".chat-workspace");
const chatHistoryToggle = $("#chat-history-toggle");
const chatHistoryBackdrop = $("#chat-history-backdrop");
const chatHistoryPanel = $("#chat-history-drawer");
const watchLabels = { price: "价格", promotion: "促销", main_image: "主图", selling_points: "卖点", title: "标题" };

// ── 全局主题切换与持久化 ──
const THEME_STORAGE_KEY = "app_theme";
const themeToggleBtn = $("#theme-toggle");

function getActiveTheme() {
  if (document.documentElement.dataset.theme === "dark") return "dark";
  if (document.documentElement.dataset.theme === "light") return "light";
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch { /* ignore storage access errors */ }
  return "light";
}

function applyTheme(theme, { persist = false } = {}) {
  const normalized = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = normalized;
  if (persist) {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, normalized);
    } catch { /* ignore storage access errors */ }
  }
  if (themeToggleBtn) {
    const isDark = normalized === "dark";
    themeToggleBtn.setAttribute("aria-pressed", String(isDark));
    themeToggleBtn.setAttribute("aria-label", isDark ? "切换到浅色模式" : "切换到深色模式");
    themeToggleBtn.title = isDark ? "当前：深色模式（点击切换浅色）" : "当前：浅色模式（点击切换深色）";
    const labelNode = $(".theme-toggle-label", themeToggleBtn);
    if (labelNode) labelNode.textContent = isDark ? "深色" : "浅色";
  }
}

applyTheme(getActiveTheme());
themeToggleBtn?.addEventListener("click", () => {
  const nextTheme = getActiveTheme() === "dark" ? "light" : "dark";
  applyTheme(nextTheme, { persist: true });
});

// ── 用户身份、修改密码与管理员用户管理 ──
const userMenuBtn = $("#sidebar-user-menu");
const userPopover = $("#sidebar-user-popover");
const passwordModal = $("#password-modal");
const adminModal = $("#admin-modal");

function syncUserBadge(user) {
  if (!user) return;
  const display = user.display_name || user.displayName || user.username || "用户";
  const role = user.role || "user";
  $("#sidebar-user-name").textContent = display;
  $("#sidebar-user-role").textContent = role === "admin" ? "系统管理员" : "团队成员";
  $("#sidebar-user-avatar").textContent = String(display).trim().charAt(0).toUpperCase() || "U";
  const isAdmin = role === "admin";
  window.currentUser = { ...(window.currentUser || {}), ...user, role };
  document.documentElement.setAttribute("data-role", role);
  $$("[data-admin-only]").forEach(node => { node.hidden = !isAdmin; });
}

syncUserBadge(window.currentUser);

function setUserPopover(open) {
  userPopover.hidden = !open;
  userMenuBtn.setAttribute("aria-expanded", String(open));
}

userMenuBtn.addEventListener("click", event => {
  event.stopPropagation();
  setUserPopover(userPopover.hidden);
});
document.addEventListener("click", event => {
  if (!userPopover.hidden && !event.target.closest(".sidebar-user-wrap")) {
    setUserPopover(false);
  }
});

function openDialog(dialog) {
  setUserPopover(false);
  status(dialog, "");
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
}

function closeDialog(dialog) {
  if (typeof dialog.close === "function") dialog.close();
  else dialog.removeAttribute("open");
}

$$("[data-close-modal]").forEach(btn => {
  btn.addEventListener("click", () => closeDialog($("#" + btn.dataset.closeModal)));
});
[passwordModal, adminModal].forEach(dialog => {
  dialog?.addEventListener("click", event => {
    if (event.target === dialog) closeDialog(dialog);
  });
});

$("#open-password-modal").addEventListener("click", () => {
  $("#password-form").reset();
  openDialog(passwordModal);
});
$("#logout-btn").addEventListener("click", () => window.logout?.());

submit($("#password-form"), async form => {
  const { old_password, new_password, confirm_password } = fields(form);
  if (new_password !== confirm_password) throw new Error("两次输入的新密码不一致");
  await api("/api/auth/change-password", "POST", { old_password, new_password });
  form.reset();
  setTimeout(() => closeDialog(passwordModal), 700);
  return "密码已更新";
});

async function loadAdminUsers() {
  const container = $("#admin-users-container");
  const statusNode = $("#admin-users-status");
  status(statusNode, "");
  const users = await api("/api/auth/admin/users");
  const currentUsername = window.currentUser?.username;
  container.replaceChildren(table(
    ["账号", "显示名称", "角色", "状态", "最近登录", "操作"],
    users.map(user => {
      const roleTag = el("span", user.role === "admin" ? "管理员" : "普通成员", {
        class: `badge-pill ${user.role === "admin" ? "admin" : "info"}`,
      });
      const stateTag = el("span", user.is_active ? "正常" : "已停用", {
        class: `badge-pill ${user.is_active ? "ok" : "off"}`,
      });
      const actions = el("div", null, { class: "form-actions" });
      if (user.username !== currentUsername) {
        const toggleBtn = button(user.is_active ? "停用" : "启用", () => void busy(statusNode, toggleBtn, async () => {
          await api(`/api/auth/admin/users/${encodeURIComponent(user.username)}`, "PATCH", { is_active: !user.is_active });
          await loadAdminUsers();
          return `账号 ${user.username} 已${user.is_active ? "停用" : "启用"}`;
        }));
        actions.append(toggleBtn);
      }
      const resetBtn = button("重置密码", () => {
        const nextPassword = window.prompt(`为用户「${user.username}」设置新密码（至少 6 位）：`);
        if (nextPassword == null) return;
        if (nextPassword.trim().length < 6) {
          status(statusNode, "新密码长度至少 6 位", true);
          return;
        }
        void busy(statusNode, resetBtn, async () => {
          await api(`/api/auth/admin/users/${encodeURIComponent(user.username)}`, "PATCH", { password: nextPassword.trim() });
          return `已重置 ${user.username} 的登录密码`;
        });
      });
      actions.append(resetBtn);
      return [
        user.username,
        user.display_name || user.username,
        roleTag,
        stateTag,
        user.last_login ? timestamp(user.last_login) : "从未登录",
        actions,
      ];
    }),
  ));
}

async function openAdminModal() {
  openDialog(adminModal);
  try {
    await loadAdminUsers();
  } catch (error) {
    status($("#admin-users-status"), error.message, true);
  }
}

$("#open-admin-modal").addEventListener("click", () => void openAdminModal());
$("#nav-admin-users").addEventListener("click", () => void openAdminModal());

submit($("#admin-create-user-form"), async form => {
  const payload = fields(form);
  const res = await api("/api/auth/admin/users", "POST", payload);
  form.reset();
  await loadAdminUsers();
  return res.message || "账号创建成功";
});

// ── AI 助手对话与实时流式输出 ──
const CHAT_TOOL_LABELS = {
  agent_status: "查询 Agent 状态",
  mcp_status: "检查 MCP 连接",
  mcp_raw: "读取上次 MCP 结果",
  product_listing: "生成并评分商品文案",
  product_research: "整理研究资料",
  ops_diagnosis: "多 Agent 协同诊断经营异常",
  competitor_review: "分析关注商品的变化",
  amazon_quote: "检查外部查询条件",
  shopee_quote: "确认 Shopee 查询范围",
  market_search_quote: "准备商品查询范围",
  amazon_confirm_prompt: "读取待确认查询",
  data_clarification: "确认查询范围",
  amazon_execute: "执行已确认的查询",
  amazon_progress: "读取查询结果",
};

function friendlyChatToolName(raw) {
  const text = String(raw || "").trim();
  if (CHAT_TOOL_LABELS[text]) return CHAT_TOOL_LABELS[text];
  const lower = text.toLowerCase();
  if (!text) return "数据分析";
  if (lower.includes("search_values")) return "平台类目与品牌检索";
  if (lower.includes("query_metrics")) return "平台销量与大盘趋势";
  if (lower.includes("search_social")) return "社媒讨论与口碑";
  if (lower.includes("product.detail") || lower.includes("get_product_detail")) return "商品详情信息";
  if (lower.includes("review")) return "买家评价数据";
  if (lower.includes("search_products")) return "平台商品搜索";
  if (lower.includes("connection_status")) return "数据源连接状态";
  if (lower.includes("local_overview") || lower.includes("store_overview")) return "店铺经营概览";
  if (lower.includes("local_sku") || lower.includes("sku")) return "商品经营明细";
  if (lower.includes("alert")) return "经营异常告警";
  if (lower.includes("watch")) return "关注商品动态";
  if (lower.includes("discover")) return "平台数据目录";
  if (lower.includes("task")) return "查询进度同步";
  if (lower.includes("run")) return "市场数据查询";
  return text.replace(/kleardata\s*·\s*/i, "").replace(/MCP\d*\s*/gi, "").trim() || "市场数据";
}

function isChatStreaming() {
  return activeChatAbort !== null;
}

function createSvgUseIcon(symbolId, size = 20) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "ui-icon");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", `/static/icons.svg#${symbolId}`);
  svg.append(use);
  return svg;
}

function createStopSquareIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "ui-icon");
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const rect = document.createElementNS(ns, "rect");
  rect.setAttribute("x", "6");
  rect.setAttribute("y", "6");
  rect.setAttribute("width", "12");
  rect.setAttribute("height", "12");
  rect.setAttribute("rx", "2");
  rect.setAttribute("fill", "currentColor");
  svg.append(rect);
  return svg;
}

function setChatSendMode(streaming) {
  const sendBtn = $("#chat-send");
  if (!sendBtn) return;
  sendBtn.disabled = false;
  sendBtn.classList.toggle("is-streaming", streaming);
  sendBtn.classList.toggle("is-stop", streaming);
  if (streaming) {
    sendBtn.type = "button";
    sendBtn.setAttribute("aria-label", "停止生成");
    sendBtn.setAttribute("title", "停止生成");
    sendBtn.replaceChildren(createStopSquareIcon(), el("span", "停止生成", { class: "chat-stop-label" }));
  } else {
    sendBtn.type = "submit";
    sendBtn.setAttribute("aria-label", "发送");
    sendBtn.setAttribute("title", "发送");
    sendBtn.replaceChildren(createSvgUseIcon("send", 20));
  }
}

function renderSafeMarkdownElement(text) {
  const markdown = el("div", null, { class: "chat-markdown" });
  markdown.innerHTML = markdownToHtml(text);
  for (const grid of markdown.querySelectorAll("table")) {
    const wrap = el("div", null, { class: "chat-table-scroll", tabindex: "0", role: "region", "aria-label": "回复中的数据表" });
    grid.before(wrap);
    wrap.append(grid);
  }
  return markdown;
}

function tryParseJsonObject(raw) {
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed = JSON.parse(trimmed);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
  } catch {
    // Handle prefixed text such as "证据编号 MCP1\n{...}"
  }
  const start = trimmed.indexOf("{");
  const end = trimmed.lastIndexOf("}");
  if (start !== -1 && end > start) {
    try {
      const sliced = JSON.parse(trimmed.slice(start, end + 1));
      if (sliced && typeof sliced === "object" && !Array.isArray(sliced)) return sliced;
    } catch {
      return null;
    }
  }
  return null;
}

function extractToolTraceMeta(item) {
  const rawPayload = tryParseJsonObject(item?.result ?? item?.raw ?? item?.content ?? "");
  let cacheHit = null;
  if (typeof item?.cache_hit === "boolean") cacheHit = item.cache_hit;
  else if (typeof rawPayload?.cache_hit === "boolean") cacheHit = rawPayload.cache_hit;

  let creditsUsed = null;
  if (typeof item?.credits_used === "number" && Number.isFinite(item.credits_used)) {
    creditsUsed = item.credits_used;
  } else if (typeof rawPayload?.credits_used === "number" && Number.isFinite(rawPayload.credits_used)) {
    creditsUsed = rawPayload.credits_used;
  }
  return { cache_hit: cacheHit, credits_used: creditsUsed };
}

function formatTraceMetaText(trace) {
  if (trace.status === "running") return "执行中…";
  const hasCache = typeof trace.cache_hit === "boolean";
  const hasCredits = typeof trace.credits_used === "number" && Number.isFinite(trace.credits_used);
  if (!hasCache && !hasCredits) return "无积分/缓存详情";
  const parts = [];
  parts.push(hasCache ? (trace.cache_hit ? "命中缓存" : "未命中缓存") : "无缓存详情");
  parts.push(hasCredits ? `消耗积分：${trace.credits_used}` : "无积分详情");
  return parts.join(" · ");
}

function renderToolTraceDetails(traces, { open = false } = {}) {
  const details = el("details", null, { class: "chat-tool-trace" });
  if (open) details.open = true;
  details.append(el("summary", `工具执行轨迹（${traces.length} 项）`, { class: "chat-tool-trace-summary" }));
  const list = el("ul", null, { class: "chat-tool-trace-list" });
  for (const trace of traces) {
    const item = el("li", null, { class: "chat-tool-trace-item" });
    const titleWrap = el("div", null, { class: "chat-tool-trace-head" });
    titleWrap.append(
      el("strong", friendlyChatToolName(trace.tool), { class: "chat-tool-trace-name" }),
      el("span", trace.status === "running" ? "进行中" : "已完成", {
        class: `chat-tool-trace-state ${trace.status === "running" ? "is-running" : "is-done"}`,
      }),
    );
    item.append(titleWrap, el("span", formatTraceMetaText(trace), { class: "chat-tool-trace-meta" }));
    list.append(item);
  }
  details.append(list);
  return details;
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fallback to execCommand below
    }
  }
  const textarea = el("textarea", null, {
    readonly: "",
    "aria-hidden": "true",
    style: "position:fixed;left:-9999px;top:0;opacity:0;",
  });
  textarea.value = text;
  document.body.append(textarea);
  textarea.select();
  textarea.setSelectionRange(0, textarea.value.length);
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } finally {
    textarea.remove();
  }
  if (!copied) throw new Error("复制失败，请手动选择文本复制");
  return true;
}

async function copyMarkdownText(markdownText, btn) {
  try {
    await copyTextToClipboard(markdownText || "");
    const orig = btn.dataset.origLabel || btn.textContent;
    btn.dataset.origLabel = orig;
    btn.textContent = "已复制";
    btn.classList.add("is-copied");
    clearTimeout(btn._copyTimer);
    btn._copyTimer = setTimeout(() => {
      btn.textContent = orig;
      btn.classList.remove("is-copied");
    }, 1800);
  } catch (error) {
    status($("#chat-form"), error.message, true);
  }
}

async function downloadAuthedFile(path, fallbackFilename, errorPrefix = "导出失败") {
  const token = localStorage.getItem("access_token");
  const response = await fetch(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (response.status === 401) {
    for (const key of ["access_token", "username", "display_name", "role"]) {
      localStorage.removeItem(key);
    }
    if (window.location.pathname !== "/login") {
      const target = window.location.pathname + window.location.search + window.location.hash;
      window.location.replace(`/login?redirect=${encodeURIComponent(target || "/")}`);
    }
    throw new Error("登录状态已失效，请重新登录");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `${errorPrefix}（${response.status}）`);
  }
  const blob = await response.blob();
  download(fallbackFilename, blob, blob.type || "application/octet-stream");
}

function syncChatExportButton() {
  const exportBtn = $("#chat-export-md");
  if (!exportBtn) return;
  const hasMessages = currentChatHistory.some(entry => entry.role === "user" || entry.role === "assistant");
  exportBtn.disabled = !conversation && !hasMessages;
}

function buildChatTurnMarkdown(userQuestion, assistantEntry, traces = []) {
  const lines = ["# AI 运营助手结论", ""];
  if (assistantEntry?.created_at) {
    lines.push(`- 时间：${timestamp(assistantEntry.created_at)}`, "");
  }
  if (userQuestion) {
    lines.push("## 提问", "", String(userQuestion), "");
  }
  if (Array.isArray(traces) && traces.length) {
    lines.push("## 工具执行摘要", "");
    for (const trace of traces) {
      const stateText = trace.status === "running" ? "进行中" : "已完成";
      lines.push(`- ${friendlyChatToolName(trace.tool)}（${stateText} · ${formatTraceMetaText(trace)}）`);
    }
    lines.push("");
  }
  lines.push("## 回答结论", "", String(assistantEntry?.content || ""), "");
  if (assistantEntry?.sources?.length) {
    const labels = [...new Set(assistantEntry.sources.map(source =>
      friendlyChatToolName(source.title || source.ref || "")).filter(Boolean))];
    if (labels.length) {
      lines.push("## 数据来源", "", labels.map(item => `- ${item}`).join("\n"), "");
    }
  }
  return lines.join("\n");
}

function buildChatSessionMarkdown(history = []) {
  const lines = ["# AI 运营助手对话记录", ""];
  let turnIndex = 0;
  let lastUser = "";
  for (const entry of history) {
    if (entry.role === "user") {
      turnIndex += 1;
      lastUser = entry.content || "";
      lines.push(`## 第 ${turnIndex} 轮 · 用户提问`, "", lastUser, "");
    } else if (entry.role === "assistant") {
      if (turnIndex === 0) turnIndex = 1;
      lines.push(`## 第 ${turnIndex} 轮 · AI 结论`, "", entry.content || "", "");
    }
  }
  return lines.join("\n");
}

function collectChatFormPayload(rawMessage) {
  const form = $("#chat-form");
  const formData = fields(form);
  const payload = { message: rawMessage };
  if (conversation) payload.conversation_id = conversation;
  if (formData.materials) payload.materials = formData.materials;
  if (formData.report_date) payload.report_date = formData.report_date;
  for (const key of ["research_id", "watch_id"]) {
    if (formData[key]) payload[key] = Number(formData[key]);
  }
  return payload;
}

function splitStoredTurnMessage(rawContent) {
  const text = String(rawContent || "");
  const marker = "\n\n附加资料\n";
  const idx = text.indexOf(marker);
  if (text.length > 5000 && idx !== -1) {
    return {
      message: text.slice(0, idx).slice(0, 5000),
      materials: text.slice(idx + marker.length).slice(0, 20000),
    };
  }
  return { message: text.slice(0, 5000) };
}

async function withdrawChatTurn(userMessageId, triggerBtn) {
  if (isChatStreaming()) {
    status($("#chat-form"), "当前正在生成回复，请先停止生成。");
    return;
  }
  triggerBtn.disabled = true;
  try {
    await api(`/chat/messages/${userMessageId}`, "DELETE");
    await Promise.all([switchConversation(conversation), loadChat()]);
    status($("#chat-form"), "已撤回该轮对话");
  } catch (error) {
    status($("#chat-form"), error.message, true);
  } finally {
    triggerBtn.disabled = false;
  }
}

async function regenerateChatTurn(userMessageId, originalContent, triggerBtn) {
  if (isChatStreaming()) {
    status($("#chat-form"), "当前正在生成回复，请先停止生成。");
    return;
  }
  if (!conversation) return;
  triggerBtn.disabled = true;
  try {
    await api(`/chat/sessions/${conversation}/truncate`, "POST", {
      message_id: userMessageId,
      inclusive: true,
    });
    const remaining = await api(`/chat/history?conversation_id=${conversation}`);
    renderMessages(remaining);
    const split = splitStoredTurnMessage(originalContent);
    const payload = { ...collectChatFormPayload(split.message), conversation_id: conversation };
    if (split.materials) payload.materials = split.materials;
    await runChatTurn(payload);
  } catch (error) {
    status($("#chat-form"), error.message, true);
  } finally {
    triggerBtn.disabled = false;
  }
}

function startInlineEdit(bubble, contentNode, textNode, actionsNode, userMessageId, originalContent) {
  if (isChatStreaming()) {
    status($("#chat-form"), "当前正在生成回复，请先停止生成。");
    return;
  }
  if ($(".chat-inline-edit", contentNode)) return;
  textNode.hidden = true;
  actionsNode.hidden = true;
  const editor = el("div", null, { class: "chat-inline-edit" });
  const textarea = el("textarea", null, {
    class: "chat-inline-edit-input",
    rows: "3",
    maxlength: "5000",
    "aria-label": "编辑提问内容",
  });
  textarea.value = originalContent;
  const editorActions = el("div", null, { class: "chat-inline-edit-actions" });
  const cancelBtn = button("取消", () => {
    editor.remove();
    textNode.hidden = false;
    actionsNode.hidden = false;
  }, "chat-msg-action-btn chat-inline-edit-cancel");
  const confirmBtn = button("确认重发", async () => {
    const nextText = textarea.value.trim();
    if (!nextText) {
      status($("#chat-form"), "提问内容不能为空", true);
      textarea.focus();
      return;
    }
    if (!conversation || isChatStreaming()) return;
    confirmBtn.disabled = true;
    cancelBtn.disabled = true;
    try {
      await api(`/chat/sessions/${conversation}/truncate`, "POST", {
        message_id: userMessageId,
        inclusive: true,
      });
      const remaining = await api(`/chat/history?conversation_id=${conversation}`);
      renderMessages(remaining);
      const payload = { ...collectChatFormPayload(nextText), conversation_id: conversation };
      await runChatTurn(payload);
    } catch (error) {
      status($("#chat-form"), error.message, true);
      confirmBtn.disabled = false;
      cancelBtn.disabled = false;
    }
  }, "primary-button chat-inline-edit-confirm");
  editorActions.append(cancelBtn, confirmBtn);
  editor.append(textarea, editorActions);
  contentNode.append(editor);
  textarea.focus();
}

function sendChatChoice(message, field, id) {
  const form = $("#chat-form");
  const send = $("#chat-send");
  if (isChatStreaming() || send.disabled) return;
  if (id) form.dataset[field] = id;
  form.elements.message.value = message;
  form.requestSubmit(send);
}

function buildEntryTraces(entry, isLatestAssistant) {
  if (isLatestAssistant && conversation && recentTurnTraces.has(conversation)) {
    const cached = recentTurnTraces.get(conversation);
    if (cached && cached.answer === entry.content && cached.traces?.length) {
      return cached.traces;
    }
  }
  if (entry.tool_results?.length) {
    return entry.tool_results.map(item => ({
      tool: item.title || item.ref || "",
      status: "done",
      ...extractToolTraceMeta(item),
    }));
  }
  if (entry.sources?.length) {
    return entry.sources.map(item => ({
      tool: item.title || item.ref || "",
      status: "done",
      ...extractToolTraceMeta(item),
    }));
  }
  return [];
}

function renderMessages(history, { preserveScroll = false } = {}) {
  currentChatHistory = Array.isArray(history) ? history : [];
  syncChatExportButton();
  const target = $("#chat-messages");
  const scrollTop = target.scrollTop;
  const nearBottom = target.scrollHeight - scrollTop - target.clientHeight < 48;
  target.replaceChildren();
  if (!history.length) {
    target.append($("#chat-welcome-template").content.cloneNode(true));
    return;
  }
  let currentUserTurn = null;
  let lastAssistantIdx = -1;
  history.forEach((entry, idx) => {
    if (entry.role === "assistant") lastAssistantIdx = idx;
  });

  history.forEach((entry, idx) => {
    const bubble = el("article", null, { class: `chat-message ${entry.role}` });
    const avatar = el("span", entry.role === "user" ? "你" : "AI", { class: "message-avatar", "aria-hidden": "true" });
    const content = el("div", null, { class: "message-content" });

    if (entry.role === "user") {
      currentUserTurn = { id: entry.id ?? null, content: entry.content || "" };
      if (entry.id != null) {
        bubble.dataset.messageId = String(entry.id);
        bubble.dataset.turnUserId = String(entry.id);
      }
      const userText = el("div", entry.content, { class: "chat-user-text" });
      content.append(userText);
      if (conversation && entry.id != null) {
        const actions = el("div", null, { class: "chat-message-actions" });
        const editBtn = button("编辑重发", () =>
          startInlineEdit(bubble, content, userText, actions, entry.id, entry.content),
        "chat-msg-action-btn chat-action-edit");
        const withdrawBtn = button("撤回", () =>
          void withdrawChatTurn(entry.id, withdrawBtn),
        "chat-msg-action-btn chat-action-withdraw");
        actions.append(editBtn, withdrawBtn);
        content.append(actions);
      }
    } else {
      const turnUserId = currentUserTurn?.id ?? null;
      const turnUserContent = currentUserTurn?.content ?? "";
      if (entry.id != null) bubble.dataset.messageId = String(entry.id);
      if (turnUserId != null) bubble.dataset.turnUserId = String(turnUserId);

      const traces = buildEntryTraces(entry, idx === lastAssistantIdx);
      if (traces.length) {
        content.append(renderToolTraceDetails(traces));
      }

      if (entry.rendered) {
        const markdown = el("div", null, { class: "chat-markdown" });
        markdown.innerHTML = entry.rendered;
        for (const grid of markdown.querySelectorAll("table")) {
          const wrap = el("div", null, { class: "chat-table-scroll", tabindex: "0", role: "region", "aria-label": "回复中的数据表" });
          grid.before(wrap);
          wrap.append(grid);
        }
        content.append(markdown);
      } else {
        content.append(el("div", entry.content, { class: "chat-assistant-text" }));
      }
      if (entry.confirm_cost) {
        const action = el("div", null, { class: "chat-cost-confirmation" });
        const confirm = button("确认查询",
          () => sendChatChoice("确认执行", "quoteId", entry.quote_id), "primary-button chat-confirm-cost");
        action.append(confirm);
        content.append(action);
      }
      if (entry.data_options?.length) {
        const choices = el("div", null, { class: "chat-data-options", role: "group", "aria-label": "数据查询选项" });
        for (const choice of entry.data_options) {
          choices.append(button(choice, () => sendChatChoice(choice, "dataChoiceId", entry.data_choice_id)));
        }
        content.append(choices);
      }
      if (entry.sources?.length) {
        const labels = [...new Set(entry.sources.map(source => {
          const raw = source.title || source.ref || "";
          return friendlyChatToolName(raw);
        }).filter(Boolean))];
        if (labels.length) {
          content.append(el("small", "数据来源：" + labels.join(" · ")));
        }
      }

      const actions = el("div", null, { class: "chat-message-actions" });
      if (entry.content) {
        const copyBtn = button("复制 Markdown", () =>
          void copyMarkdownText(entry.content, copyBtn),
        "chat-msg-action-btn chat-action-copy");
        const exportTurnBtn = button("导出结论 (.md)", () =>
          download(
            `AI结论-${turnUserId || entry.id || "reply"}.md`,
            buildChatTurnMarkdown(turnUserContent, entry, traces),
            "text/markdown;charset=utf-8",
          ),
        "chat-msg-action-btn chat-action-export");
        actions.append(copyBtn, exportTurnBtn);
      }
      if (conversation && turnUserId != null) {
        const regenBtn = button("重新生成", () =>
          void regenerateChatTurn(turnUserId, turnUserContent, regenBtn),
        "chat-msg-action-btn chat-action-regenerate");
        actions.append(regenBtn);
      }
      if (actions.childElementCount) content.append(actions);
    }

    bubble.append(avatar, content);
    target.append(bubble);
  });
  target.scrollTop = !preserveScroll || nearBottom ? target.scrollHeight : scrollTop;
}

function appendStreamingTurn(userText, { includeUser = true } = {}) {
  const target = $("#chat-messages");
  $(".chat-welcome", target)?.remove();
  let userBubble = null;
  if (includeUser) {
    userBubble = el("article", null, { class: "chat-message user" });
    userBubble.append(
      el("span", "你", { class: "message-avatar", "aria-hidden": "true" }),
      el("div", userText, { class: "message-content" }),
    );
  }
  const aiBubble = el("article", null, { class: "chat-message assistant is-streaming" });
  const aiContent = el("div", null, { class: "message-content" });
  const toolBadge = el("div", null, { class: "chat-tool-badge", hidden: "" });
  const traceWrap = el("div", null, { class: "chat-tool-trace-wrap", hidden: "" });
  const streamText = el("div", "", { class: "chat-stream-text" });
  aiContent.append(toolBadge, traceWrap, streamText);
  aiBubble.append(
    el("span", "AI", { class: "message-avatar", "aria-hidden": "true" }),
    aiContent,
  );
  if (userBubble) target.append(userBubble, aiBubble);
  else target.append(aiBubble);
  target.scrollTop = target.scrollHeight;

  let rawText = "";
  const traces = [];
  function syncTraceWrap() {
    if (!traces.length) return;
    const wasOpen = Boolean($("details", traceWrap)?.open);
    traceWrap.replaceChildren(renderToolTraceDetails(traces, { open: wasOpen }));
    traceWrap.hidden = false;
  }

  return {
    setTool(label) {
      if (label) {
        toolBadge.textContent = label;
        toolBadge.hidden = false;
      } else {
        toolBadge.hidden = true;
      }
    },
    startTool(event) {
      const meta = extractToolTraceMeta(event);
      traces.push({
        tool: event?.tool || "",
        args: event?.args,
        status: "running",
        cache_hit: meta.cache_hit,
        credits_used: meta.credits_used,
      });
      syncTraceWrap();
    },
    endTool(event) {
      const meta = extractToolTraceMeta(event);
      let entry = [...traces].reverse().find(item => item.tool === (event?.tool || "") && item.status === "running");
      if (!entry) {
        entry = { tool: event?.tool || "", status: "done", cache_hit: null, credits_used: null };
        traces.push(entry);
      }
      entry.status = "done";
      entry.result = event?.result;
      if (meta.cache_hit !== null) entry.cache_hit = meta.cache_hit;
      if (meta.credits_used !== null) entry.credits_used = meta.credits_used;
      syncTraceWrap();
    },
    appendToken(chunk) {
      const nearBottom = target.scrollHeight - target.scrollTop - target.clientHeight < 72;
      rawText += chunk;
      streamText.textContent = rawText;
      if (nearBottom) target.scrollTop = target.scrollHeight;
    },
    getTraces() {
      return traces.map(item => ({ ...item }));
    },
    finalizeStopped() {
      aiBubble.classList.remove("is-streaming");
      toolBadge.hidden = true;
      if (rawText) {
        streamText.replaceWith(renderSafeMarkdownElement(rawText));
        const actions = el("div", null, { class: "chat-message-actions" });
        const copyBtn = button("复制 Markdown", () =>
          void copyMarkdownText(rawText, copyBtn),
        "chat-msg-action-btn chat-action-copy");
        const exportTurnBtn = button("导出结论 (.md)", () =>
          download(
            "AI结论-已停止生成.md",
            buildChatTurnMarkdown(userText, { content: rawText }, traces),
            "text/markdown;charset=utf-8",
          ),
        "chat-msg-action-btn chat-action-export");
        actions.append(copyBtn, exportTurnBtn);
        aiContent.append(actions);
      } else {
        streamText.remove();
      }
      aiContent.append(el("small", "已停止生成", { class: "chat-stopped-notice" }));
    },
    finalizeError(message) {
      aiBubble.classList.remove("is-streaming");
      toolBadge.hidden = true;
      if (rawText) {
        streamText.replaceWith(renderSafeMarkdownElement(rawText));
      } else {
        streamText.remove();
      }
      aiContent.append(el("p", message, { class: "error-text" }));
    },
  };
}

function updateActiveSession() {
  $$(".chat-session-item").forEach(item => {
    const active = item.dataset.conversation === conversation;
    item.classList.toggle("is-active", active);
    item.setAttribute("aria-pressed", String(active));
    item.closest(".chat-session-row")?.classList.toggle("is-active", active);
  });
}

async function loadChat() {
  const revision = ++sessionListRequest;
  const searchQuery = $("#chat-session-search")?.value?.trim() || "";
  const sessionPath = searchQuery ? `/chat/sessions?q=${encodeURIComponent(searchQuery)}` : "/chat/sessions";
  const [sessions, market, consumer, watches] = await Promise.all([
    api(sessionPath), api("/api/research?kind=market"), api("/api/research?kind=consumer"),
    api("/api/competitors"),
  ]);
  if (revision !== sessionListRequest) return;
  chatSessionsCache = Array.isArray(sessions) ? sessions : [];
  syncChatExportButton();
  const sessionList = $("#chat-session-list");
  const scrollTop = sessionList.scrollTop;
  sessionList.replaceChildren(...sessions.map(item => {
    const entry = button("", () => {
      void switchConversation(item.id).catch(error =>
        renderMessages([{ role: "assistant", content: error.message }]));
    }, "chat-session-item");
    entry.dataset.conversation = item.id;
    const meta = el("div", null, { class: "chat-session-meta" });
    const countOrRunning = item.running
      ? el("small", "生成中", { class: "chat-session-running" })
      : (item.message_count ? el("small", `${item.message_count} 条`) : el("small", ""));
    meta.append(
      el("small", timestamp(item.updated_at)),
      countOrRunning,
    );
    entry.append(el("span", item.title), meta);
    const rename = button("", () => {
      const nextTitle = window.prompt("请输入新的会话标题（1-120 字）：", item.title || "");
      if (nextTitle == null) return;
      const cleaned = nextTitle.trim();
      if (!cleaned || cleaned.length > 120) {
        status(chatHistoryPanel, "会话标题不能为空且长度不能超过 120 个字符", true);
        return;
      }
      void busy(chatHistoryPanel, rename, async () => {
        await api(`/chat/sessions/${item.id}`, "PATCH", { title: cleaned });
        await loadChat();
        return "会话已重命名。";
      });
    }, "ghost-button chat-session-rename");
    rename.replaceChildren(createSvgUseIcon("edit", 14));
    rename.setAttribute("aria-label", `重命名会话 ${item.title}`);
    rename.setAttribute("title", "重命名会话");

    const remove = button("", () => {
      if ((conversation === item.id && isChatStreaming()) || item.running) {
        status(chatHistoryPanel, "当前会话正在生成回复，请稍后删除。");
        return;
      }
      if (!window.confirm(`删除会话「${item.title}」及其中的聊天记录？此操作无法撤回。`)) return;
      void busy(chatHistoryPanel, remove, async () => {
        await api(`/chat/sessions/${item.id}`, "DELETE");
        if (conversation === item.id) await switchConversation("");
        await loadChat();
        return "会话已删除。";
      });
    }, "ghost-button chat-session-delete");
    remove.replaceChildren(createSvgUseIcon("trash", 14));
    remove.setAttribute("aria-label", `删除会话 ${item.title}`);
    remove.setAttribute("title", "删除会话");

    const rowActions = el("div", null, { class: "chat-session-row-actions" });
    rowActions.append(rename, remove);
    const row = el("div", null, { class: "chat-session-row" });
    row.append(entry, rowActions);
    return row;
  }));
  if (!sessions.length) {
    sessionList.append(el("p", searchQuery ? "未找到匹配的会话记录" : "暂无会话记录", { class: "chat-history-empty" }));
  }
  updateActiveSession();
  sessionList.scrollTop = scrollTop;
  options($("#chat-research"), [...market, ...consumer].map(item => [item.id, item.topic]), "不指定");
  options($("#chat-watch"), watches.map(item => [item.id, `${platform(item.platform)} · ${item.name}`]), "不指定");
  if (conversation && !isChatStreaming()) {
    const activeMeta = chatSessionsCache.find(item => item.id === conversation);
    if (activeMeta?.running) {
      void switchConversation(conversation).catch(() => {});
    }
  }
}

async function switchConversation(id) {
  if (activeChatAbort) {
    activeChatAbort.abort();
    status($("#chat-form"), "");
  }
  activeStreamConversation = "";
  conversation = id;
  setChatHistory(false);
  updateActiveSession();
  const revision = ++historyRequest;
  clearTimeout(pendingTimer);
  renderMessages([]);
  if (id) {
    const [history, taskStatus] = await Promise.all([
      api(`/chat/history?conversation_id=${id}`),
      api(`/chat/sessions/${encodeURIComponent(id)}/status`).catch(() => ({ running: false })),
    ]);
    if (revision === historyRequest) {
      renderMessages(history);
      if (taskStatus?.running) {
        void resumeStreamingSession(id, revision, history);
      } else {
        pollPending(history, id, revision);
      }
    }
  }
}

function pollPending(history, id, revision, delay = 2) {
  const messages = history.flatMap(entry => entry.pending_id ? [entry.pending_id] : []);
  if (!messages.length || revision !== historyRequest) return;
  pendingTimer = setTimeout(async () => {
    if (revision !== historyRequest) return;
    try {
      const states = await Promise.all(messages.map(message_id =>
        api("/chat/pending", "POST", { conversation_id: id, message_id })));
      if (revision !== historyRequest) return;
      if (states.some(state => !state.pending)) {
        const latest = await api(`/chat/history?conversation_id=${id}`);
        if (revision === historyRequest) {
          renderMessages(latest, { preserveScroll: true });
          pollPending(latest, id, revision);
        }
      } else {
        pollPending(history, id, revision, Math.max(2, ...states.map(state => state.retry_after || 3)));
      }
    } catch {
      pollPending(history, id, revision, 10);
    }
  }, delay * 1000);
}

function setChatHistory(open) {
  const wasOpen = chatWorkspace.classList.contains("is-history-open");
  chatWorkspace.classList.toggle("is-history-open", open);
  chatHistoryToggle.setAttribute("aria-expanded", String(open));
  chatHistoryBackdrop.hidden = !open;
  $("#chat").inert = open;
  if (open) $("#chat-history-close").focus();
  else if (wasOpen && chatHistoryToggle.getClientRects().length) chatHistoryToggle.focus();
}

chatHistoryToggle.addEventListener("click", () => setChatHistory(true));
$("#chat-history-close").addEventListener("click", () => setChatHistory(false));
chatHistoryBackdrop.addEventListener("click", () => setChatHistory(false));
document.addEventListener("keydown", event => {
  if (event.key !== "Escape" || $("#page-chat").hidden) return;
  if (chatWorkspace.classList.contains("is-history-open")) setChatHistory(false);
  else {
    const materials = $(".chat-materials[open]");
    if (!materials) return;
    materials.open = false;
    $("summary", materials).focus();
  }
});

$("#chat-messages").addEventListener("click", event => {
  const question = event.target.closest("[data-question]")?.dataset.question;
  if (question) {
    $("#chat-input").value = question;
    $("#chat-input").focus();
  }
});
$("#chat-new-session").addEventListener("click", () => {
  void switchConversation("");
  $("#chat-input").focus();
});
$("#chat-history-refresh").addEventListener("click", event =>
  void busy($(".chat-history-panel"), event.currentTarget, loadChat));
$("#chat-export-md")?.addEventListener("click", () => {
  if (!conversation) {
    if (!currentChatHistory.length) return;
    download("AI对话记录.md", buildChatSessionMarkdown(currentChatHistory), "text/markdown;charset=utf-8");
    return;
  }
  void busy($("#chat-form"), $("#chat-export-md"), async () => {
    const meta = chatSessionsCache.find(item => item.id === conversation);
    const safeTitle = (meta?.title || conversation).replace(/[\\/:*?"<>|]+/g, "_").slice(0, 60);
    await downloadAuthedFile(
      `/chat/sessions/${encodeURIComponent(conversation)}/export`,
      `${safeTitle || "AI对话记录"}.md`,
      "对话导出失败",
    );
    return "已导出会话 Markdown";
  });
});
$("#chat-print-btn")?.addEventListener("click", () => window.print());
$("#chat-session-search")?.addEventListener("input", () => {
  clearTimeout(sessionSearchTimer);
  sessionSearchTimer = setTimeout(() => {
    void loadChat().catch(error => status(chatHistoryPanel, error.message, true));
  }, 250);
});
renderMessages([]);

function handleLiveTurnEvent(event, liveTurn, form, revision) {
  if (event.type === "meta" && event.conversation_id) {
    activeStreamConversation = event.conversation_id;
    if (revision === historyRequest) {
      conversation = event.conversation_id;
      updateActiveSession();
      void loadChat().catch(() => {});
    }
    return;
  }
  if (revision !== historyRequest) return;
  if (event.type === "tool_start") {
    const label = `正在查询 · ${CHAT_TOOL_LABELS[event.tool] || friendlyChatToolName(event.tool)}`;
    liveTurn.setTool(label);
    liveTurn.startTool(event);
    status(form, `${label}…`);
  }
  if (event.type === "tool_end") {
    liveTurn.setTool("已取得数据，正在汇总结论…");
    liveTurn.endTool(event);
    status(form, "正在整理结果…");
  }
  if (event.type === "token" && event.content) {
    liveTurn.setTool("");
    liveTurn.appendToken(event.content);
  }
}

async function resumeStreamingSession(targetId, revision, history = []) {
  if (activeChatAbort || revision !== historyRequest) return;
  const form = $("#chat-form");
  const abortController = new AbortController();
  activeChatAbort = abortController;
  activeStreamConversation = targetId;
  setChatSendMode(true);
  status(form, "正在同步生成进度…");

  const lastUser = [...history].reverse().find(entry => entry.role === "user");
  const liveTurn = appendStreamingTurn(lastUser?.content || "", { includeUser: false });
  try {
    const result = await streamChatSession(
      targetId,
      event => handleLiveTurnEvent(event, liveTurn, form, revision),
      { signal: abortController.signal },
    );

    if (activeChatAbort === abortController) {
      activeChatAbort = null;
      activeStreamConversation = "";
      setChatSendMode(false);
    }
    if (result?.already_completed) {
      await loadChat();
      const latest = await api(`/chat/history?conversation_id=${targetId}`);
      if (revision === historyRequest) {
        renderMessages(latest);
        pollPending(latest, targetId, revision);
        status(form, "");
      }
      return;
    }
    if (result?.stopped) {
      if (revision === historyRequest) {
        liveTurn.finalizeStopped();
        status(form, "已停止生成");
      }
      await loadChat();
      if (revision === historyRequest && conversation === targetId) {
        const latest = await api(`/chat/history?conversation_id=${targetId}`);
        if (revision === historyRequest) renderMessages(latest);
      }
      return;
    }
    const collectedTraces = liveTurn.getTraces();
    if (result?.conversation_id && collectedTraces.length) {
      recentTurnTraces.set(result.conversation_id, {
        answer: result.answer || "",
        traces: collectedTraces,
      });
    }
    await loadChat();
    if (revision === historyRequest && conversation === targetId) {
      await switchConversation(targetId);
      status(form, "");
    }
  } catch (error) {
    if (error?.name === "AbortError") {
      if (abortController.userStopped && revision === historyRequest) {
        liveTurn.finalizeStopped();
        status(form, "已停止生成");
      }
      return;
    }
    if (revision === historyRequest) liveTurn.finalizeError(error.message);
    status(form, error.message, true);
  } finally {
    if (activeChatAbort === abortController) {
      activeChatAbort = null;
      activeStreamConversation = "";
      setChatSendMode(false);
    }
  }
}

async function runChatTurn(data, { resetInput = false } = {}) {
  if (activeChatAbort) return;
  const form = $("#chat-form");
  const revision = historyRequest;
  const abortController = new AbortController();
  activeChatAbort = abortController;
  activeStreamConversation = data.conversation_id || conversation || "";
  setChatSendMode(true);
  status(form, "处理中…");

  const liveTurn = appendStreamingTurn(data.message);
  if (resetInput) form.elements.message.value = "";
  try {
    const result = await chatRequest(
      data,
      event => handleLiveTurnEvent(event, liveTurn, form, revision),
      { signal: abortController.signal },
    );

    if (activeChatAbort === abortController) {
      activeChatAbort = null;
      activeStreamConversation = "";
      setChatSendMode(false);
    }
    if (result?.stopped) {
      if (revision === historyRequest) {
        liveTurn.finalizeStopped();
        status(form, "已停止生成");
      }
      if (result.conversation_id) conversation = result.conversation_id;
      await loadChat();
      if (revision === historyRequest && conversation) {
        await switchConversation(conversation);
      }
      return;
    }
    const collectedTraces = liveTurn.getTraces();
    if (result?.conversation_id && collectedTraces.length) {
      recentTurnTraces.set(result.conversation_id, {
        answer: result.answer || "",
        traces: collectedTraces,
      });
    }
    if (revision !== historyRequest) {
      await loadChat();
      return;
    }
    conversation = result.conversation_id;
    await loadChat();
    await switchConversation(conversation);
    status(form, "");
  } catch (error) {
    if (error?.name === "AbortError") {
      if (abortController.userStopped && revision === historyRequest) {
        liveTurn.finalizeStopped();
        status(form, "已停止生成");
      }
      return;
    }
    if (revision === historyRequest) liveTurn.finalizeError(error.message);
    status(form, error.message, true);
  } finally {
    if (activeChatAbort === abortController) {
      activeChatAbort = null;
      activeStreamConversation = "";
      setChatSendMode(false);
    }
  }
}

$("#chat-send").addEventListener("click", event => {
  if (!activeChatAbort) return;
  event.preventDefault();
  const targetAbort = activeChatAbort;
  const targetConversation = activeStreamConversation || conversation;
  targetAbort.userStopped = true;
  status($("#chat-form"), "正在停止生成…");
  if (targetConversation) {
    void api(`/chat/sessions/${encodeURIComponent(targetConversation)}/stop`, "POST")
      .catch(() => {})
      .finally(() => {
        void loadChat().catch(() => {});
      });
  }
  targetAbort.abort();
});

$("#chat-form").addEventListener("submit", event => {
  event.preventDefault();
  if (activeChatAbort) return;
  const form = event.currentTarget;
  const data = fields(form);
  if (form.dataset.quoteId) {
    data.quote_id = Number(form.dataset.quoteId);
    delete form.dataset.quoteId;
  }
  if (form.dataset.dataChoiceId) {
    data.data_choice_id = Number(form.dataset.dataChoiceId);
    delete form.dataset.dataChoiceId;
  }
  if (conversation) data.conversation_id = conversation;
  if (!data.report_date) delete data.report_date;
  for (const key of ["research_id", "watch_id"]) {
    if (data[key]) data[key] = Number(data[key]);
    else delete data[key];
  }
  void runChatTurn(data, { resetInput: true });
});

// ── 运营总览与异常任务状态流转 ──
function changeText(field, value) {
  if (field !== "main_image") return field === "price" ? `¥${value}` : value;
  try {
    const url = new URL(value);
    if (["https:", "http:"].includes(url.protocol)) {
      return el("a", "查看主图", { href: url.href, target: "_blank", rel: "noopener noreferrer" });
    }
  } catch { /* omit an invalid image URL */ }
  return "—";
}

const daySelect = $("#daily-date");
const dailyOutput = $("#daily-output");
const diagnosisOutput = $("#daily-diagnosis");
const dailyDiagnose = $("#daily-diagnose");
const dailyReset = $("#daily-reset");
let dailyRevision = 0;

const severityMeta = {
  high: ["高风险", "high"],
  medium: ["中风险", "warn"],
  low: ["低风险", "info"],
};
const alertStatusOptions = [
  ["pending", "待处理"],
  ["processing", "处理中"],
  ["done", "已处理"],
  ["reviewed", "已复盘"],
  ["ignored", "忽略"],
];

function buildDailyReportMarkdown(report, alertTasks = []) {
  const summary = report?.summary || {};
  const alerts = Array.isArray(report?.alerts) ? report.alerts : [];
  const metrics = Array.isArray(report?.metrics) ? report.metrics : [];
  const taskMap = new Map(
    (Array.isArray(alertTasks) ? alertTasks : []).map(task => [`${task.store}::${task.sku}::${task.alert_type}`, task]),
  );
  const statusLabelMap = new Map(alertStatusOptions);
  const lines = [
    `# 运营日报（${report.day}）`,
    "",
    `- 基准期：${report.baseline_start || "—"} 起的前七日`,
    "",
    "## 核心指标",
    "",
    `- 销量：${fmt(summary.units)}（较前一日 ${pct(summary.units_change)}）`,
    `- 销售额：${summary.sales == null ? "—" : `¥${fmt(summary.sales)}`}（较前一日 ${pct(summary.sales_change)}）`,
    `- 访客：${fmt(summary.visitors)}`,
    `- 转化率：${pct(summary.conversion)}`,
    `- 退款率：${pct(summary.refund_rate)}`,
    `- 异常数：${fmt(alerts.length)}`,
    "",
    "## 异常诊断",
    "",
  ];
  if (report?.director_report?.summary) {
    lines.push(String(report.director_report.summary), "");
  }
  if (alerts.length) {
    lines.push("| 店铺 | SKU | 级别 | 异常 | 当前 | 基准 | 处理状态 | AI 归因 / 评价 |");
    lines.push("| --- | --- | --- | --- | --- | --- | --- | --- |");
    for (const item of alerts) {
      const task = taskMap.get(`${item.store}::${item.sku}::${item.code}`);
      const sevKey = task?.severity || item.severity || "medium";
      const sevLabel = severityMeta[sevKey]?.[0] || "关注";
      const curVal = item.code === "stock" ? `${fmt(item.stock)} 件 / ${fmt(item.value)} 天` : pct(item.value);
      const refVal = item.code === "stock" ? `${item.reference} 天` : pct(item.reference);
      const statusLabel = statusLabelMap.get(task?.status || item.status || "pending") || "待处理";
      const noteText = (
        task?.ai_cause
        || item.agent_result?.summary
        || (item.reviews || []).map(review => `${review.day} ${review.text}`).join("；")
        || "—"
      ).replace(/\r?\n/g, " ").replace(/\|/g, "\\|");
      lines.push(`| ${item.store || "—"} | ${item.sku || "—"} | ${sevLabel} | ${item.label || item.code || "—"} | ${curVal} | ${refVal} | ${statusLabel} | ${noteText} |`);
    }
    lines.push("");
  } else {
    lines.push("当前数据未触发异常。", "");
  }
  if (report?.agent_analysis?.report) {
    lines.push("### AI 排查结论", "", String(report.agent_analysis.report), "");
  }
  lines.push("## 商品经营明细", "");
  if (metrics.length) {
    lines.push("| 店铺 | SKU | 销量 | 销量较前日 | 销售额 | 访客 | 订单 | 转化率 | 退款率 | 库存 | 可售天数 |");
    lines.push("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |");
    for (const item of metrics) {
      lines.push(`| ${item.store || "—"} | ${item.sku || "—"} | ${fmt(item.units)} | ${pct(item.units_change)} | ${fmt(item.sales)} | ${fmt(item.visitors)} | ${fmt(item.orders)} | ${pct(item.conversion)} | ${pct(item.refund_rate)} | ${fmt(item.stock)} | ${fmt(item.stock_days)} |`);
    }
    lines.push("");
  } else {
    lines.push("暂无商品经营明细。", "");
  }
  if (report?.competitor_changes?.length) {
    lines.push("## 同期相关商品变动", "");
    lines.push("| 商品类型 | 商品 | 快照 | 变动字段 |");
    lines.push("| --- | --- | --- | --- |");
    for (const item of report.competitor_changes) {
      const fieldsText = Object.keys(item.changes || {}).map(field => watchLabels[field] || field).join("、") || "—";
      lines.push(`| ${item.product_type || "—"} | ${item.name || "—"} | ${item.snapshot_id ?? "—"} | ${fieldsText} |`);
    }
    lines.push("");
  }
  const suggestions = [];
  for (const risk of report?.director_report?.top_risks || []) {
    for (const act of risk.recommended_actions || []) {
      suggestions.push(`- [${risk.store || ""} ${risk.sku || ""}] ${act}`.trim());
    }
  }
  if (!suggestions.length && alerts.length) {
    for (const item of alerts.slice(0, 10)) {
      suggestions.push(`- 核查 ${item.store || "店铺"} ${item.sku || ""} 的「${item.label || item.code}」异常原因并推进闭环处理。`);
    }
  }
  lines.push("## 行动建议", "");
  if (suggestions.length) lines.push(...suggestions);
  else lines.push("- 当前经营指标平稳，暂未触发异常告警，建议保持日常监控。");
  lines.push("");
  return lines.join("\n");
}

function renderDaily(report, alertTasks = []) {
  dailyOutput.replaceChildren();
  diagnosisOutput.replaceChildren();
  dailyDiagnose.disabled = !report;
  dailyReset.disabled = !report;
  const tiles = {
    alerts: report?.alerts.length, units: report?.summary.units,
    sales: report?.summary.sales == null ? null : `¥${fmt(report.summary.sales)}`,
    stock: report?.alerts.filter(item => item.code === "stock").length,
  };
  for (const [tile, value] of Object.entries(tiles)) {
    $(`[data-tile="${tile}"]`).textContent = value == null ? "-" : tile === "sales" ? value : fmt(value);
  }
  if (!report) {
    dailyOutput.append(empty(daySelect.value ? "该日期尚未生成日报。" : "导入经营数据后可生成日报。"));
    return;
  }
  if (report.agent_analysis?.report) diagnosisOutput.append(output(report.agent_analysis.report));
  if (report.agent_error) diagnosisOutput.append(el("p", report.agent_error, { class: "error-text" }));
  const summary = report.summary;
  const brief = el("div", null, { class: "report-brief" });
  for (const item of [
    `销量较前一日 ${pct(summary.units_change)}`,
    `销售额较前一日 ${pct(summary.sales_change)}`,
    `访客 ${fmt(summary.visitors)}`,
    `转化率 ${pct(summary.conversion)}`,
    `退款率 ${pct(summary.refund_rate)}`,
  ]) {
    brief.append(el("span", item));
  }
  dailyOutput.append(brief, el("h3", "异常提醒与闭环跟进"), empty(
    `基准期为 ${report.baseline_start} 起的前七日。触发销量、访客、转化率、退款率或库存阈值时自动生成异常任务。`
  ));

  const taskMap = new Map(
    alertTasks.map(task => [`${task.store}::${task.sku}::${task.alert_type}`, task])
  );

  if (report.alerts.length) {
    dailyOutput.append(table(
      ["店铺", "SKU", "级别", "异常", "当前", "基准", "AI 归因 / 评价", "处理状态"],
      report.alerts.map(item => {
        const task = taskMap.get(`${item.store}::${item.sku}::${item.code}`);
        const sevKey = task?.severity || item.severity || "medium";
        const [sevLabel, sevClass] = severityMeta[sevKey] || ["关注", "warn"];
        const sevBadge = el("span", sevLabel, { class: `badge-pill ${sevClass}` });
        const noteText = task?.ai_cause
          || (item.reviews || []).map(review => `${review.day} ${review.text}`).join("；")
          || "—";
        let statusCell = "—";
        if (task?.id) {
          const sel = el("select", null, { class: "alert-status-select", "aria-label": `${item.sku} 异常处理状态` });
          for (const [val, label] of alertStatusOptions) {
            const opt = new Option(label, val, false, (task.status || "pending") === val);
            sel.append(opt);
          }
          sel.addEventListener("change", async () => {
            sel.disabled = true;
            try {
              await api(`/alerts/${task.id}`, "PATCH", { status: sel.value });
            } catch (err) {
              status($("#daily-form"), err.message, true);
            } finally {
              sel.disabled = false;
            }
          });
          statusCell = sel;
        }
        return [
          item.store,
          item.sku,
          sevBadge,
          item.label,
          item.code === "stock" ? `${fmt(item.stock)} 件 / ${fmt(item.value)} 天` : pct(item.value),
          item.code === "stock" ? `${item.reference} 天` : pct(item.reference),
          noteText,
          statusCell,
        ];
      }),
    ));
  } else {
    dailyOutput.append(empty("当前数据未触发异常。"));
  }

  dailyOutput.append(el("h3", "商品经营明细"), table(
    ["店铺", "SKU", "销量", "销量较前日", "销售额", "访客", "订单", "转化率", "退款率", "库存", "可售天数"],
    report.metrics.map(item => [item.store, item.sku, fmt(item.units), pct(item.units_change), fmt(item.sales),
      fmt(item.visitors), fmt(item.orders), pct(item.conversion), pct(item.refund_rate), fmt(item.stock), fmt(item.stock_days)]),
  ));
  if (report.competitor_changes.length) {
    dailyOutput.append(el("h3", "同期相关商品变动"), table(["商品类型", "商品", "快照", "变动字段"],
      report.competitor_changes.map(item => [item.product_type, item.name, item.snapshot_id,
        Object.keys(item.changes).map(field => watchLabels[field]).join("、")])));
  }

  const exportActions = el("div", null, { class: "form-actions daily-export-actions" });
  exportActions.append(
    button("导出日报数据", () => download(`运营日报-${report.day}.json`, JSON.stringify(report, null, 2))),
    button(
      "导出日报 Markdown (.md)",
      () => download(`运营日报-${report.day}.md`, buildDailyReportMarkdown(report, alertTasks), "text/markdown;charset=utf-8"),
      "ghost-button daily-export-md",
    ),
    button("打印日报", () => window.print(), "ghost-button daily-print-btn"),
  );
  dailyOutput.append(exportActions);
}

async function loadDaily() {
  const ticket = ++dailyRevision;
  const day = daySelect.value;
  if (!day) {
    renderDaily(null);
    return;
  }
  try {
    const [report, tasks] = await Promise.all([
      api(`/reports/daily?day=${day}`),
      api(`/alerts?day=${day}`).catch(() => []),
    ]);
    if (ticket === dailyRevision) renderDaily(report, tasks);
  } catch (error) {
    if (ticket === dailyRevision) {
      renderDaily(null);
      dailyOutput.replaceChildren(empty(error.message));
    }
  }
}

const financePlatformFilter = $("#finance-platform-filter");
const financeWarningBanner = $("#finance-warning-banner");
const financeNoticeBanner = $("#finance-notice-banner");
const financeKpiGrid = $("#finance-kpi-grid");
const financeTrendChart = $("#finance-trend-chart");
let financeRevision = 0;

function formatFinanceMoney(value) {
  if (value == null) return null;
  const num = Number(value);
  if (!Number.isFinite(num)) return null;
  return `¥${num.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatFinanceRoi(value) {
  if (value == null) return null;
  const num = Number(value);
  if (!Number.isFinite(num)) return null;
  return num.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function financeMissingLabel(summary, deps = []) {
  if (!summary || !summary.row_count) return "数据未录入";
  const missing = Array.isArray(summary.missing_fields) ? summary.missing_fields : [];
  if (deps.some(field => missing.includes(field))) return "字段缺失";
  return "数据未录入";
}

function createFinanceKpiCard({ label, valueText, subText, isMissing = false, tone = "" }) {
  const card = el("article", null, { class: `finance-kpi-card${tone ? ` is-${tone}` : ""}` });
  const titleNode = el("span", label, { class: "finance-kpi-label" });
  const valueNode = el("strong", valueText, {
    class: `finance-kpi-value${isMissing ? " is-missing" : ""}`,
  });
  const subNode = el("small", subText, { class: "finance-kpi-sub", title: subText });
  card.append(titleNode, valueNode, subNode);
  return card;
}

function renderFinanceWarning(summary) {
  if (!financeWarningBanner) return;
  if (summary?.loss_making_ad_warning === true && summary.ad_roi != null && summary.breakeven_roi != null) {
    financeWarningBanner.hidden = false;
    const badge = el("span", "亏本投放预警", { class: "badge-pill high" });
    const message = el(
      "span",
      `当前推广 ROI（${formatFinanceRoi(summary.ad_roi)}）低于保本 ROI（${formatFinanceRoi(summary.breakeven_roi)}），广告投放处于亏损区间，建议及时核查投放计划或毛利结构。`,
    );
    financeWarningBanner.replaceChildren(badge, message);
  } else {
    financeWarningBanner.hidden = true;
    financeWarningBanner.replaceChildren();
  }
}

function renderFinanceNotice(summary) {
  if (!financeNoticeBanner) return;
  if (summary?.missing_notice) {
    financeNoticeBanner.hidden = false;
    financeNoticeBanner.replaceChildren(
      el("span", "数据完整性提示", { class: "badge-pill warn" }),
      el("span", summary.missing_notice),
    );
  } else {
    financeNoticeBanner.hidden = true;
    financeNoticeBanner.replaceChildren();
  }
}

function renderFinanceKpis(summary) {
  if (!financeKpiGrid) return;
  const salesText = formatFinanceMoney(summary?.sales);
  const grossProfitText = formatFinanceMoney(summary?.gross_profit);
  const netProfitText = formatFinanceMoney(summary?.net_profit);
  const adSpendText = formatFinanceMoney(summary?.ad_spend);
  const adRoiText = formatFinanceRoi(summary?.ad_roi);
  const breakevenRoiText = formatFinanceRoi(summary?.breakeven_roi);
  const refundAmountText = formatFinanceMoney(summary?.refund_amount);

  const salesMissing = financeMissingLabel(summary, ["sales"]);
  const grossDeps = ["sales", "refund_amount", "product_cost"];
  const grossMissing = financeMissingLabel(summary, grossDeps);
  const netDeps = ["sales", "refund_amount", "product_cost", "ad_spend", "platform_fee", "logistics_fee"];
  const netMissing = financeMissingLabel(summary, netDeps);
  const adZero = summary?.ad_spend != null && Number(summary.ad_spend) === 0;
  const adRoiMissing = adZero ? "推广费为 0" : financeMissingLabel(summary, ["sales", "ad_spend"]);
  const negativeGrossMargin = summary?.gross_margin != null && Number(summary.gross_margin) <= 0;
  const breakevenMissing = negativeGrossMargin ? "毛利率 ≤ 0" : financeMissingLabel(summary, grossDeps);
  const refundMissing = financeMissingLabel(summary, ["refund_amount"]);

  let roiStatusText = "状态：数据不足（暂不判定）";
  let breakevenTone = "";
  if (summary?.ad_roi_status === "loss_making") {
    roiStatusText = "状态：亏本投放预警";
    breakevenTone = "danger";
  } else if (summary?.ad_roi_status === "healthy") {
    roiStatusText = "状态：投放健康达标";
    breakevenTone = "success";
  }

  const cards = [
    createFinanceKpiCard({
      label: "销售额",
      valueText: salesText ?? salesMissing,
      subText: summary?.row_count ? `统计 ${fmt(summary.row_count)} 条经营记录` : "请先导入经营表",
      isMissing: salesText == null,
    }),
    createFinanceKpiCard({
      label: "毛利 / 毛利率",
      valueText: grossProfitText ?? grossMissing,
      subText: summary?.gross_margin != null ? `毛利率 ${pct(summary.gross_margin)}` : `毛利率：${grossMissing}`,
      isMissing: grossProfitText == null,
    }),
    createFinanceKpiCard({
      label: "净利 / 净利率",
      valueText: netProfitText ?? netMissing,
      subText: summary?.net_margin != null ? `净利率 ${pct(summary.net_margin)}` : `净利率：${netMissing}`,
      isMissing: netProfitText == null,
      tone: summary?.net_profit != null && Number(summary.net_profit) < 0 ? "danger" : "",
    }),
    createFinanceKpiCard({
      label: "推广费与推广 ROI",
      valueText: adRoiText ?? adRoiMissing,
      subText: adSpendText != null ? `推广费 ${adSpendText}` : `推广费：${financeMissingLabel(summary, ["ad_spend"])}`,
      isMissing: adRoiText == null && !adZero,
      tone: summary?.loss_making_ad_warning ? "danger" : "",
    }),
    createFinanceKpiCard({
      label: "保本 ROI",
      valueText: breakevenRoiText ?? breakevenMissing,
      subText: roiStatusText,
      isMissing: breakevenRoiText == null && !negativeGrossMargin,
      tone: breakevenTone,
    }),
    createFinanceKpiCard({
      label: "退款金额 / 退款损耗率",
      valueText: refundAmountText ?? refundMissing,
      subText: summary?.refund_rate != null ? `退款损耗率 ${pct(summary.refund_rate)}` : `退款损耗率：${financeMissingLabel(summary, ["sales", "refund_amount"])}`,
      isMissing: refundAmountText == null,
    }),
  ];

  financeKpiGrid.replaceChildren(...cards);
}

function createSvgElement(tag, attrs = {}, text = null) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(attrs)) {
    node.setAttribute(key, String(val));
  }
  if (text != null) node.textContent = String(text);
  return node;
}

function formatAxisMoney(val) {
  const abs = Math.abs(val);
  if (abs >= 10000) return `${(val / 10000).toFixed(1)}万`;
  return Math.round(val).toLocaleString("zh-CN");
}

function formatDayReadout(day) {
  const sales = formatFinanceMoney(day.sales) ?? "字段缺失";
  const gross = formatFinanceMoney(day.gross_profit) ?? "字段缺失";
  const net = formatFinanceMoney(day.net_profit) ?? "字段缺失";
  const ad = formatFinanceMoney(day.ad_spend) ?? "字段缺失";
  const roi = formatFinanceRoi(day.ad_roi) ?? (day.ad_spend != null && Number(day.ad_spend) === 0 ? "推广费为 0" : "字段缺失");
  const beRoi = formatFinanceRoi(day.breakeven_roi) ?? "字段缺失";
  const warn = day.loss_making_ad_warning ? " · 亏本投放预警" : "";
  return `${day.date} | 销售额 ${sales} | 毛利 ${gross} | 净利 ${net} | 广告费 ${ad} | 推广ROI ${roi} / 保本ROI ${beRoi}${warn}`;
}

function createReadoutPill(label, valueText, dotClass = "") {
  const pill = el("span", null, { class: "readout-pill" });
  if (dotClass) {
    pill.append(el("i", null, { class: `readout-dot ${dotClass}`, "aria-hidden": "true" }));
  }
  pill.append(el("span", `${label} `), el("strong", valueText));
  return pill;
}

function renderDayReadout(container, day) {
  if (!container || !day) return;
  const sales = formatFinanceMoney(day.sales) ?? "字段缺失";
  const gross = formatFinanceMoney(day.gross_profit) ?? "字段缺失";
  const net = formatFinanceMoney(day.net_profit) ?? "字段缺失";
  const ad = formatFinanceMoney(day.ad_spend) ?? "字段缺失";
  const roi = formatFinanceRoi(day.ad_roi) ?? (day.ad_spend != null && Number(day.ad_spend) === 0 ? "推广费为 0" : "字段缺失");
  const beRoi = formatFinanceRoi(day.breakeven_roi) ?? "字段缺失";
  const items = [
    el("span", day.date, { class: "readout-date" }),
    createReadoutPill("销售额", sales, "is-sales"),
    createReadoutPill("毛利", gross, "is-gross"),
    createReadoutPill("净利", net, "is-net"),
    createReadoutPill("广告费", ad, "is-ad"),
    createReadoutPill("推广ROI / 保本ROI", `${roi} / ${beRoi}`),
  ];
  if (day.loss_making_ad_warning) {
    items.push(el("span", "亏本投放预警", { class: "readout-pill is-danger" }));
  }
  container.replaceChildren(...items);
}

function renderFinanceTrendChart(daily) {
  if (!financeTrendChart) return;
  if (!Array.isArray(daily) || !daily.length) {
    financeTrendChart.replaceChildren(empty("暂无可绘制的财务趋势数据，请先导入包含销售额、成本或推广费的经营表。"));
    return;
  }

  const metricKeys = ["sales", "gross_profit", "net_profit", "ad_spend"];
  const values = [];
  for (const day of daily) {
    for (const key of metricKeys) {
      if (day[key] != null && Number.isFinite(Number(day[key]))) {
        values.push(Number(day[key]));
      }
    }
  }
  if (!values.length) {
    financeTrendChart.replaceChildren(empty("当前周期财务字段缺失，无法绘制趋势图，请先补齐导入对应明细。"));
    return;
  }

  const rawMin = Math.min(0, ...values);
  const rawMax = Math.max(0, ...values);
  const span = Math.max(rawMax - rawMin, 100);
  const minVal = rawMin < 0 ? rawMin - span * 0.1 : 0;
  const maxVal = rawMax + span * 0.1;
  const valueRange = Math.max(maxVal - minVal, 1);

  const width = 760;
  const height = 250;
  const pad = { top: 18, right: 20, bottom: 38, left: 66 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const yOf = val => pad.top + ((maxVal - val) / valueRange) * plotH;
  const zeroY = yOf(0);

  const svg = createSvgElement("svg", {
    class: "finance-chart-svg",
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": "营收、毛利、净利与广告费日趋势图",
  });

  const gridGroup = createSvgElement("g", { class: "finance-chart-grid" });
  const tickCount = 4;
  for (let t = 0; t <= tickCount; t++) {
    const val = minVal + (valueRange * t) / tickCount;
    const y = yOf(val);
    gridGroup.append(
      createSvgElement("line", {
        x1: pad.left,
        y1: y.toFixed(2),
        x2: width - pad.right,
        y2: y.toFixed(2),
        stroke: "var(--app-line)",
        "stroke-dasharray": t === 0 ? "none" : "3 3",
      }),
      createSvgElement(
        "text",
        {
          x: pad.left - 8,
          y: (y + 4).toFixed(2),
          "text-anchor": "end",
          fill: "var(--app-muted)",
          "font-size": "11",
        },
        formatAxisMoney(val),
      ),
    );
  }
  if (minVal < 0) {
    gridGroup.append(
      createSvgElement("line", {
        x1: pad.left,
        y1: zeroY.toFixed(2),
        x2: width - pad.right,
        y2: zeroY.toFixed(2),
        stroke: "var(--app-control)",
        "stroke-width": "1.2",
      }),
    );
  }
  svg.append(gridGroup);

  const slotW = plotW / daily.length;
  const barW = Math.min(26, Math.max(6, slotW * 0.44));
  const barsGroup = createSvgElement("g", { class: "finance-chart-bars" });
  const xPoints = daily.map((_, idx) => pad.left + slotW * (idx + 0.5));

  daily.forEach((day, idx) => {
    if (day.sales == null || !Number.isFinite(Number(day.sales))) return;
    const val = Number(day.sales);
    const valY = yOf(val);
    const topY = Math.min(zeroY, valY);
    const rectH = Math.max(2, Math.abs(zeroY - valY));
    barsGroup.append(
      createSvgElement("rect", {
        x: (xPoints[idx] - barW / 2).toFixed(2),
        y: topY.toFixed(2),
        width: barW.toFixed(2),
        height: rectH.toFixed(2),
        rx: "3",
        fill: "var(--finance-color-sales-fill, rgba(96, 165, 250, 0.28))",
        stroke: "var(--finance-color-sales-stroke, rgba(59, 130, 246, 0.45))",
      }),
    );
  });
  svg.append(barsGroup);

  const lineConfigs = [
    { key: "gross_profit", color: "var(--finance-color-gross, #10b981)", label: "毛利" },
    { key: "net_profit", color: "var(--finance-color-net, #7c3aed)", label: "净利" },
    { key: "ad_spend", color: "var(--finance-color-ad, #f59e0b)", label: "广告费" },
  ];

  const linesGroup = createSvgElement("g", { class: "finance-chart-lines" });
  for (const series of lineConfigs) {
    let segment = [];
    const flushSegment = () => {
      if (segment.length >= 2) {
        linesGroup.append(
          createSvgElement("polyline", {
            fill: "none",
            stroke: series.color,
            "stroke-width": "2.2",
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
            points: segment.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" "),
          }),
        );
      }
      segment = [];
    };

    daily.forEach((day, idx) => {
      const raw = day[series.key];
      if (raw == null || !Number.isFinite(Number(raw))) {
        flushSegment();
        return;
      }
      const cx = xPoints[idx];
      const cy = yOf(Number(raw));
      segment.push([cx, cy]);
    });
    flushSegment();

    daily.forEach((day, idx) => {
      const raw = day[series.key];
      if (raw == null || !Number.isFinite(Number(raw))) return;
      linesGroup.append(
        createSvgElement("circle", {
          cx: xPoints[idx].toFixed(2),
          cy: yOf(Number(raw)).toFixed(2),
          r: "3.5",
          fill: series.color,
          stroke: "var(--surface)",
          "stroke-width": "1.5",
        }),
      );
    });
  }
  svg.append(linesGroup);

  const xStep = Math.max(1, Math.ceil(daily.length / 7));
  const labelsGroup = createSvgElement("g", { class: "finance-chart-labels" });
  daily.forEach((day, idx) => {
    if (idx % xStep !== 0 && idx !== daily.length - 1) return;
    labelsGroup.append(
      createSvgElement(
        "text",
        {
          x: xPoints[idx].toFixed(2),
          y: height - 12,
          "text-anchor": "middle",
          fill: "var(--app-muted)",
          "font-size": "11",
        },
        day.date.slice(5),
      ),
    );
  });
  svg.append(labelsGroup);

  const readout = el("div", null, {
    class: "finance-chart-readout",
    "aria-live": "polite",
  });
  renderDayReadout(readout, daily[daily.length - 1]);
  const hitGroup = createSvgElement("g", { class: "finance-chart-hits" });
  daily.forEach((day, idx) => {
    const summaryLine = formatDayReadout(day);
    const hit = createSvgElement("rect", {
      x: (pad.left + slotW * idx).toFixed(2),
      y: pad.top,
      width: slotW.toFixed(2),
      height: plotH,
      fill: "transparent",
      tabindex: "0",
      role: "button",
      "aria-label": summaryLine,
      class: "finance-chart-hit",
    });
    hit.append(createSvgElement("title", {}, summaryLine));
    const show = () => { renderDayReadout(readout, day); };
    hit.addEventListener("mouseenter", show);
    hit.addEventListener("focus", show);
    hitGroup.append(hit);
  });
  svg.append(hitGroup);

  financeTrendChart.replaceChildren(svg, readout);
}

async function loadFinanceOverview() {
  if (!financeKpiGrid) return;
  const ticket = ++financeRevision;
  const selectedPlatform = financePlatformFilter?.value || "";
  const params = new URLSearchParams({ days: "30" });
  if (selectedPlatform) params.set("platform", selectedPlatform);
  try {
    const data = await api(`/operations/finance/overview?${params.toString()}`);
    if (ticket !== financeRevision) return;
    renderFinanceWarning(data.summary);
    renderFinanceNotice(data.summary);
    renderFinanceKpis(data.summary);
    renderFinanceTrendChart(data.daily);
  } catch (error) {
    if (ticket !== financeRevision) return;
    renderFinanceWarning(null);
    renderFinanceNotice(null);
    financeKpiGrid.replaceChildren(el("p", error.message, { class: "error-text" }));
    if (financeTrendChart) financeTrendChart.replaceChildren();
  }
}

async function loadDates() {
  const days = await api("/reports/dates");
  options(daySelect, days.map(day => [day, day]), days.length ? undefined : "暂无经营日期");
  await Promise.all([loadDaily(), loadFinanceOverview()]);
}

financePlatformFilter?.addEventListener("change", () => void loadFinanceOverview());
$("#finance-export-csv")?.addEventListener("click", () => {
  const trigger = $("#finance-export-csv");
  const statusRegion = $("#finance-export-status");
  void busy(statusRegion, trigger, async () => {
    const selectedPlatform = financePlatformFilter?.value || "";
    const params = new URLSearchParams({ days: "30" });
    if (selectedPlatform) params.set("platform", selectedPlatform);
    await downloadAuthedFile(
      `/operations/finance/export?${params.toString()}`,
      "finance_overview_export.csv",
      "财务导出失败",
    );
    return "已导出财务 CSV（UTF-8 BOM）。";
  });
});
$("#finance-print-btn")?.addEventListener("click", () => window.print());

submit($("#operations-upload"), async form => {
  const data = await api("/imports/operations", "POST", new FormData(form));
  form.reset();
  await loadDates();
  return `已导入 ${fmt(data.rows)} 条商品经营数据，涉及 ${data.days.length} 天。`;
});
$("#download-template").addEventListener("click", () => {
  void busy($("#operations-upload"), $("#download-template"), async () => {
    await downloadAuthedFile("/imports/operations/template", "operations-template.csv", "模板下载失败");
    return "已下载标准经营表模板（含平台与财务列）。";
  });
});
daySelect.addEventListener("change", () => void loadDaily());
submit($("#daily-form"), async () => {
  const day = daySelect.value;
  if (!day) throw new Error("请先导入经营数据");
  const report = await api(`/jobs/daily-run?day=${day}`, "POST");
  const tasks = await api(`/alerts?day=${day}`).catch(() => []);
  if (daySelect.value === day) {
    ++dailyRevision;
    renderDaily(report, tasks);
  }
});
dailyReset.addEventListener("click", () => {
  const day = daySelect.value;
  if (!day || !window.confirm(`确定清空 ${day} 已生成的日报与异常记录？（原始导入经营数据将保留）`)) return;
  void busy($("#daily-form"), dailyReset, async () => {
    await api(`/jobs/daily-run?day=${day}`, "DELETE");
    if (daySelect.value === day) {
      ++dailyRevision;
      renderDaily(null);
    }
    return `已清空 ${day} 的分析结果，可重新生成日报。`;
  });
});
dailyDiagnose.addEventListener("click", () => void busy($("#daily-form"), null, async () => {
  dailyDiagnose.disabled = true;
  const day = daySelect.value;
  try {
    const result = await api(`/reports/daily/diagnose?day=${day}`, "POST");
    const tasks = await api(`/alerts?day=${day}`).catch(() => []);
    if (day === daySelect.value) {
      await loadDaily();
      if (!tasks.length && result.report) diagnosisOutput.replaceChildren(output(result.report));
    }
  } finally {
    if (day === daySelect.value) dailyDiagnose.disabled = false;
  }
}));

// ── 商品文案生成、8 维质量评分与关键词覆盖率 ──
function renderListingQuality(draft) {
  const panel = $("#draft-quality-panel");
  const quality = draft.quality_score;
  const coverage = draft.keyword_coverage;
  if (!quality && !coverage) {
    panel.hidden = true;
    panel.replaceChildren();
    return;
  }
  panel.replaceChildren();
  panel.hidden = false;

  if (quality) {
    const scoreNum = quality.total_score ?? quality.overall_score ?? 0;
    const head = el("div", null, { class: "quality-score-head" });
    const scoreWrap = el("div", null, { class: "quality-score-number" });
    scoreWrap.append(
      el("strong", `${scoreNum}`),
      el("span", "/ 100 分"),
      el("span", `等级 ${quality.grade || "B"}`, { class: "badge-pill admin" }),
    );
    const covVal = coverage?.coverage_rate;
    const covRate = covVal != null
      ? `目标词覆盖率 ${covVal > 1 ? fmt(covVal) + "%" : pct(covVal)}`
      : "";
    head.append(scoreWrap, el("span", covRate, { class: "hint" }));
    panel.append(head);

    if (Array.isArray(quality.dimensions) && quality.dimensions.length) {
      const dims = el("div", null, { class: "quality-dims" });
      for (const dim of quality.dimensions) {
        const box = el("div", null, { class: "quality-dim-item" });
        box.append(el("span", dim.label || dim.key), el("strong", `${dim.score}`));
        dims.append(box);
      }
      panel.append(dims);
    }
  }

  if (coverage?.details && Object.keys(coverage.details).length) {
    const chips = el("div", null, { class: "keyword-chips" });
    for (const [kw, info] of Object.entries(coverage.details)) {
      const locs = (info.locations || []).join("/") || "未命中";
      chips.append(
        el("span", `${kw} · ${locs}`, { class: `keyword-chip ${info.covered ? "is-hit" : "is-miss"}` })
      );
    }
    panel.append(chips);
  }

  if (quality?.suggestions?.length) {
    const ul = el("ul", null, { class: "quality-suggestions" });
    for (const tip of quality.suggestions) ul.append(el("li", tip));
    panel.append(ul);
  }
}

submit($("#copy-form"), async form => {
  const draft = await api("/api/copy", "POST", fields(form));
  $("#draft-title").value = draft.title || "";
  $("#draft-bullets").value = (draft.bullets || []).join("\n");
  $("#draft-description").value = draft.description || "";
  $("#draft-search-terms").value = draft.search_terms || "";
  $("#copy-draft").disabled = $("#export-draft").disabled = false;
  renderListingQuality(draft);
  const scoreNum = draft.quality_score?.total_score ?? draft.quality_score?.overall_score;
  return scoreNum != null ? `文案已生成（质量评分 ${scoreNum} 分 · ${draft.quality_score.grade} 级）` : "文案已生成";
});
function draftText() {
  const parts = [
    "标题", $("#draft-title").value,
    "", "主要卖点", $("#draft-bullets").value,
    "", "详情正文", $("#draft-description").value,
  ];
  if ($("#draft-search-terms").value.trim()) {
    parts.push("", "推荐搜索词", $("#draft-search-terms").value.trim());
  }
  return parts.join("\n");
}
$("#copy-draft").addEventListener("click", event => void busy($("#copy-output"), event.target, async () => {
  await navigator.clipboard.writeText(draftText());
  return "已复制当前草稿";
}));
$("#export-draft").addEventListener("click", () => download("商品文案.txt", draftText()));

// ── 市场商品动态与关注商品监控 ──
const watches = $("#watches");
const watchHistory = $("#watch-history");
const watchAutomation = $("#watch-automation-form");
const watchForm = $("#watch-form");
const watchAddToggle = $("#watch-add-toggle");
const watchAddDrawer = $("#watch-add-drawer");
const watchAddClose = $("#watch-add-close");
const watchProductSearch = $("#watch-product-search");
const watchProductResults = $("#watch-product-results");
const watchAnalysis = $("#watch-analysis-form");
const watchAnalysisSummary = $("#watch-analysis-summary");
const watchAnalysisReport = $("#watch-analysis-report");
const generateWatchAnalysis = $("button[type=submit]", watchAnalysis);
let watchItems = [];
let selectedWatch = null;
let watchRevision = 0;
let analysisRevision = 0;
let analysisReady = false;
let productSearchRevision = 0;
let pendingProductSearch;

function setWatchAddDrawer(open, { focusInput = false } = {}) {
  if (!watchAddDrawer) return;
  watchAddDrawer.hidden = !open;
  if (watchAddToggle) {
    watchAddToggle.setAttribute("aria-expanded", String(open));
  }
  if (open && focusInput) {
    const target = watchProductSearch?.elements?.keyword || watchForm?.elements?.product_type;
    target?.focus();
  }
}

watchAddToggle?.addEventListener("click", () => {
  const isOpen = watchAddDrawer ? !watchAddDrawer.hidden : false;
  setWatchAddDrawer(!isOpen, { focusInput: !isOpen });
});
watchAddClose?.addEventListener("click", () => {
  setWatchAddDrawer(false);
  watchAddToggle?.focus();
});

async function loadWatchSearchPlatforms() {
  const submitButton = $("button[type='submit']", watchProductSearch);
  submitButton.disabled = true;
  try {
    const platforms = await api("/api/competitors/product-search/platforms");
    const select = watchProductSearch.elements.platform;
    options(select, platforms.map(item => [item.value, item.label]), platforms.length ? null : "暂无可搜索平台");
    if (!select.value && platforms.length) select.value = platforms[0].value;
    submitButton.disabled = !platforms.length;
    status(watchProductSearch, platforms.length ? "" : "请启用支持商品搜索的 MCP 连接。");
  } catch (error) {
    status(watchProductSearch, [404, 405].includes(error.status)
      ? "当前后端尚未加载商品搜索接口。请重启后端，再刷新页面。"
      : "暂时无法读取可搜索平台，请检查后端和 MCP 连接。", true);
  }
}

function useWatchProduct(item) {
  setWatchAddDrawer(true);
  const controls = watchForm.elements;
  controls.name.value = item.name;
  controls.product_type.value = item.product_type;
  controls.url.value = item.url;
  status(watchForm, `已选中${platform(item.platform)}商品 ${item.sku}。`);
  (controls.product_type.value ? $("button[type='submit'], button:not([type])", watchForm) : controls.product_type).focus();
}

function renderWatchProducts(items) {
  watchProductResults.replaceChildren();
  if (!items.length) {
    watchProductResults.append(empty("没有匹配到可关注的商品。"));
    return;
  }
  const results = table(["商品", "商品编号", "商品类型", ""], items.map(item => [
    el("a", item.name, { href: item.url, target: "_blank", rel: "noopener noreferrer" }),
    item.sku, item.product_type || "—", button("选用此商品", () => useWatchProduct(item)),
  ]));
  results.tabIndex = 0;
  results.setAttribute("role", "region");
  results.setAttribute("aria-label", "商品搜索结果");
  watchProductResults.append(results);
}

submit(watchProductSearch, async form => {
  const revision = ++productSearchRevision;
  const { keyword, platform: selectedPlatform } = fields(form);
  const criteria = JSON.stringify([selectedPlatform, keyword.trim()]);
  if (pendingProductSearch?.criteria !== criteria) {
    pendingProductSearch = { criteria, request_id: crypto.randomUUID() };
  }
  watchProductResults.replaceChildren();
  let result;
  try {
    result = await api("/api/competitors/product-search", "POST", {
      keyword, platform: selectedPlatform, request_id: pendingProductSearch.request_id,
    });
  } catch (error) {
    if ([404, 405].includes(error.status)) {
      throw new Error("当前后端尚未加载商品搜索接口。请重启后端，再刷新页面。");
    }
    throw error;
  }
  for (let attempt = 0; result.pending && revision === productSearchRevision && attempt < 12; attempt++) {
    status(watchProductSearch, "正在读取商品搜索结果…");
    await new Promise(resolve => setTimeout(resolve, 3000));
    result = await api(`/api/competitors/product-search/${result.search_id}`);
  }
  if (revision !== productSearchRevision) return;
  if (result.pending) return "搜索还在运行。再次点击「搜索商品」可读取这次搜索的结果。";
  pendingProductSearch = null;
  renderWatchProducts(result.items);
});

async function showWatch(id) {
  selectedWatch = id;
  const revision = ++watchRevision;
  const result = await api(`/api/competitors/${id}/history`);
  if (revision !== watchRevision) return;
  const item = result.watch;
  watchHistory.replaceChildren(el("h3", `${item.name} 的采集历史`));
  if (!result.history.length) watchHistory.append(empty("暂无快照。定时任务会通过已启用的适配连接查询商品详情。"));
  else {
    const body = [];
    for (const snapshot of result.history) {
      for (const [field, value] of Object.entries(snapshot.fields)) {
        const origin = { browser: "浏览器", kleardata: "MCP", mcp: "MCP" }[snapshot.source] || snapshot.source;
        const previous = snapshot.changes[field]?.before ?? (snapshot.compared_fields?.includes(field) ? value : null);
        body.push([snapshot.id, timestamp(snapshot.captured_at), origin,
          watchLabels[field] || field, previous == null ? "—" : changeText(field, previous),
          changeText(field, value)]);
      }
    }
    watchHistory.append(table(["快照", "采集时间", "来源", "字段", "上次值", "本次值"], body));
    const actions = el("div", null, { class: "form-actions" });
    const resultBox = el("div");
    const generate = button("生成变动报告", () => void busy(actions, generate, async () => {
      const result = await api(`/api/competitors/${id}/report`, "POST");
      resultBox.replaceChildren(output(result.report), button("导出报告", () => download("商品变动报告.md", result.report)));
    }));
    actions.append(generate, el("span", null, { class: "status" }));
    watchHistory.append(actions, resultBox);
  }
}

function renderWatches() {
  const { product_type } = fields(watchAnalysis);
  const items = watchItems.filter(item => !product_type || item.product_type === product_type);
  if (!items.some(item => item.id === selectedWatch)) {
    selectedWatch = null;
    ++watchRevision;
    watchHistory.replaceChildren();
  }
  if (!items.length) {
    watches.replaceChildren(empty(watchItems.length ? "当前筛选范围内没有关注商品。" : "还没有关注商品。"));
    return;
  }
  watches.replaceChildren(table(["商品类型", "商品", "平台", "状态", ""], items.map(item => {
    const actions = el("div", null, { class: "form-actions" });
    const history = button("查看变化", () => void busy(actions, history, () => showWatch(item.id)));
    const toggle = button(item.active ? "暂停" : "启用", () => void busy(actions, toggle, async () => {
      await api(`/api/competitors/${item.id}`, "PATCH", { active: !item.active });
      await loadWatches();
    }));
    actions.append(history, toggle, el("span", null, { class: "status" }));
    return [item.product_type, el("a", item.name, { href: item.url, target: "_blank", rel: "noopener noreferrer" }),
      platform(item.platform), item.last_error || (item.active ? "关注中" : "已暂停"), actions];
  })));
}

async function loadWatchAnalysis() {
  const revision = ++analysisRevision;
  analysisReady = false;
  generateWatchAnalysis.disabled = true;
  watchAnalysisReport.replaceChildren();
  watchAnalysisSummary.replaceChildren(empty("正在读取采集记录…"));
  status(watchAnalysis);
  const params = new URLSearchParams(fields(watchAnalysis));
  let data;
  try {
    data = await api(`/api/competitors/analysis?${params}`);
  } catch (error) {
    if (revision === analysisRevision) {
      watchAnalysisSummary.replaceChildren();
      status(watchAnalysis, error.message, true);
    }
    return;
  }
  if (revision !== analysisRevision) return;
  const { totals, groups } = data;
  analysisReady = totals.compared > 0;
  generateWatchAnalysis.disabled = !analysisReady;
  if (!totals.tracked) {
    watchAnalysisSummary.replaceChildren(empty(watchItems.length ? "当前筛选范围内没有可分析的关注商品。"
      : "添加关注商品后，可以按商品类型查看变化。"));
    return;
  }
  const metrics = el("div", null, { class: "watch-analysis-metrics" });
  for (const [label, key] of [["关注商品", "tracked"], ["周期内有快照", "observed"], ["可比较商品", "compared"], ["有变动商品", "changed"]]) {
    const metric = el("div");
    metric.append(el("span", label), el("strong", fmt(totals[key])));
    metrics.append(metric);
  }
  watchAnalysisSummary.replaceChildren(metrics);
  if (!analysisReady) {
    watchAnalysisSummary.append(empty(totals.observed
      ? "已有采集记录。定时任务再次采到同一商品的同一字段后，即可比较变化。"
      : "所选周期暂无快照。定时采集完成后，结果会显示在这里。"));
    return;
  }
  const changedFields = ["price", "promotion", "main_image", "selling_points", "title"];
  const analysisTable = table(
    ["商品类型", "关注数", "可比较", "有变动", ...changedFields.map(field => `${watchLabels[field]}变动`)],
    groups.map(row => [row.product_type, fmt(row.tracked), fmt(row.compared), fmt(row.changed),
      ...changedFields.map(field => fmt(row.fields[field]))]),
    { numericCols: [1, 2, 3, 4, 5, 6, 7, 8] },
  );
  analysisTable.classList.add("watch-analysis-table-wrap");
  watchAnalysisSummary.append(analysisTable);
  watchAnalysisSummary.append(empty("各列按发生该类变动的商品数统计。同一个商品可计入多个字段。"));
}

watchAnalysis.addEventListener("change", () => {
  renderWatches();
  void loadWatchAnalysis();
});
watchAnalysis.addEventListener("submit", event => {
  event.preventDefault();
  if (!analysisReady) return;
  const revision = analysisRevision;
  void busy(watchAnalysis, generateWatchAnalysis, async () => {
    const params = new URLSearchParams(fields(watchAnalysis));
    const result = await api(`/api/competitors/analysis/report?${params}`, "POST");
    if (revision !== analysisRevision) return;
    watchAnalysisReport.replaceChildren(output(result.report), button("导出分组报告", () => download("市场商品动态分析.md", result.report)));
  }).finally(() => { if (revision === analysisRevision) generateWatchAnalysis.disabled = !analysisReady; });
});

async function loadWatches() {
  const [items, connections] = await Promise.all([api("/api/competitors"), api("/api/settings/mcp")]);
  watchItems = items;
  const types = [...new Set(items.map(item => item.product_type))].sort((a, b) => a.localeCompare(b, "zh-CN"));
  options(watchAnalysis.elements.product_type, types.map(value => [value, value]), "全部类型");
  const selected = connections.find(connection => connection.market_source);
  options(watchAutomation.elements.connection_id, connections.filter(connection => connection.enabled || connection.market_source)
    .map(connection => [connection.id, connection.enabled ? connection.name : `${connection.name}（已停用）`]), "自动选择");
  watchAutomation.elements.connection_id.value = selected?.id ?? "";
  renderWatches();
  await Promise.all([loadWatchAnalysis(), selectedWatch ? showWatch(selectedWatch) : null]);
}

submit(watchAutomation, async form => {
  await api("/api/settings/mcp/automation", "PUT", {
    connection_id: Number(form.elements.connection_id.value) || null,
  });
  await Promise.all([loadRuntimeStatus(), loadWatches()]);
  return "已保存数据源";
});

submit(watchForm, async form => {
  const item = await api("/api/competitors", "POST", fields(form));
  form.reset();
  watchAnalysis.elements.product_type.value = "";
  selectedWatch = item.id;
  await loadWatches();
  return "已添加关注。已启用的适配连接会按计划查询该商品。";
});

function referToMcpResult(result) {
  const form = $("#chat-form");
  const materials = form.elements.materials;
  const title = `MCP 工具结果 · ${result.source} / ${result.tool}\n`;
  const prefix = materials.value ? "\n\n" + title : title;
  const room = materials.maxLength - materials.value.length - prefix.length;
  location.hash = "#assistant";
  $("details", form).open = true;
  if (room < 25) {
    $(".status", form).textContent = "附加资料已满，清理后可再引用工具结果。";
    return;
  }
  const content = JSON.stringify(result.data, null, 2);
  const input = content.length > room ? content.slice(0, room - 12) + "\n（已截取）" : content;
  materials.value += prefix + input;
}

const loadMcp = mountMcp(loadRuntimeStatus, referToMcpResult);
const loaders = { assistant: loadChat, market: loadMarket, consumer: loadConsumers, operations: loadDates,
  competitors: () => Promise.all([loadWatches(), loadWatchSearchPlatforms()]), settings: loadMcp };
const panelAliases = { chat: "assistant", overview: "operations", "product-dynamics": "competitors",
  "ai-selection": "consumer", "listing-optimization": "copy" };
const sidebar = $("#sidebar");
const menuButton = $("#sidebar-toggle");
const backdrop = $("#sidebar-dismiss");
const mobile = window.matchMedia("(max-width: 960px)");

function setSidebar(open) {
  const visible = mobile.matches && open;
  sidebar.classList.toggle("is-open", visible);
  sidebar.inert = mobile.matches && !visible;
  backdrop.hidden = !visible;
  menuButton.setAttribute("aria-expanded", String(visible));
}

menuButton.addEventListener("click", () => setSidebar(!sidebar.classList.contains("is-open")));
backdrop.addEventListener("click", () => setSidebar(false));
sidebar.addEventListener("click", event => {
  if (event.target.closest("a")) setSidebar(false);
});
mobile.addEventListener("change", () => {
  setSidebar(false);
  setChatHistory(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && sidebar.classList.contains("is-open")) {
    setSidebar(false);
    menuButton.focus();
  }
});
$$(".nav-section-header").forEach(buttonNode => {
  buttonNode.addEventListener("click", () => {
    const collapsed = buttonNode.closest(".nav-section").classList.toggle("collapsed");
    buttonNode.setAttribute("aria-expanded", String(!collapsed));
    $("#" + buttonNode.getAttribute("aria-controls")).inert = collapsed;
  });
});

function navigate() {
  const panels = $$("[data-panel]");
  const hash = location.hash.slice(1);
  if (hash === "knowledge") {
    location.replace("/rag");
    return;
  }
  const requested = panelAliases[hash] || hash;
  const region = panels.find(node => node.dataset.panel === requested) || panels[0];
  const page = region.dataset.panel;
  panels.forEach(node => {
    node.hidden = node !== region;
    node.classList.toggle("is-visible", node === region);
  });
  $$(".nav-item[data-page]").forEach(node => {
    const active = node.dataset.page === page;
    node.classList.toggle("is-active", active);
    if (active) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  setSidebar(false);
  window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  const label = region.getAttribute("aria-label");
  $("#page-title").textContent = label;
  $("#overview-date-control").hidden = page !== "operations";
  document.title = `${label} · 电商运营台`;
  $(".load-error", region)?.remove();
  if (loaders[page]) void loaders[page]().catch(error => {
    region.prepend(el("p", error.message, { class: "load-error error-text" }));
  });
}

window.addEventListener("hashchange", navigate);
navigate();
void loadRuntimeStatus();

async function loadRuntimeStatus() {
  try {
    const config = await api("/api/status");
    if (config.user) syncUserBadge(config.user);
    const dbDialect = String(config.database_dialect || config.database || "").trim().toLowerCase();
    const dbLabel = dbDialect === "postgresql"
      ? "PostgreSQL 已连接"
      : dbDialect === "sqlite"
        ? "SQLite 已连接"
        : dbDialect
          ? `${dbDialect.toUpperCase()} 已连接`
          : "SQLite 已连接";
    $("#connections").textContent = dbLabel;
    $(".workspace-status").classList.add("is-connected");
    $("#chat-status").textContent = config.model ? "模型已配置" : "模型待配置";
    $("#chat-status").classList.toggle("is-unconfigured", !config.model);
    if (Number.isInteger(config.mcp_enabled)) {
      const mcpStatus = $("#chat-mcp-status");
      mcpStatus.textContent = config.mcp_enabled ? `MCP 已启用 ${config.mcp_enabled} 个` : "MCP 未启用";
      mcpStatus.hidden = false;
    }
    if (config.scheduler) $("#schedule-info").textContent = `每天北京时间 ${config.daily_hour}:00 后生成上一经营日的日报，也可手动生成。`;
    const mode = $("#watch-mode");
    if (config.auto_competitor) {
      mode.textContent = `每天北京时间 ${config.daily_hour}:00 后，由已适配的 MCP 为每件启用的关注商品最多采集一条快照。`;
    } else if (config.scheduler) {
      mode.textContent = "启用已适配商品详情查询的 MCP 后，系统会按日自动采集。";
    } else {
      mode.textContent = "定时任务已关闭。启用后可自动采集关注商品。";
    }
  } catch (error) {
    $("#connections").textContent = error.message;
    $(".workspace-status").classList.remove("is-connected");
  }
}
