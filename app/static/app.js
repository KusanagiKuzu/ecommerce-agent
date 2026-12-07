import { $, $$, api, busy, button, chatRequest, download, el, empty, fields, fmt, markdownToHtml, options, output, pct, platform, status, submit, table, timestamp } from "./ui.js";
import { mountResearch } from "./selection-workbench.js?v=3";
import { mountMcp } from "./mcp-settings.js?v=2";

const loadMarket = mountResearch($(".research[data-kind='market']"));
const loadConsumers = mountResearch($(".research[data-kind='consumer']"));
let conversation = "";
let historyRequest = 0;
let sessionListRequest = 0;
let pendingTimer;
let activeChatAbort = null;
let sessionSearchTimer;
let currentChatHistory = [];
let chatSessionsCache = [];
const recentTurnTraces = new Map();
const chatWorkspace = $(".chat-workspace");
const chatHistoryToggle = $("#chat-history-toggle");
const chatHistoryBackdrop = $("#chat-history-backdrop");
const chatHistoryPanel = $("#chat-history-drawer");
const watchLabels = { price: "价格", promotion: "促销", main_image: "主图", selling_points: "卖点与服务保障", title: "标题", sales: "累计销量", good_ratio: "好评率", shop_name: "所属店铺" };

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

function appendStreamingTurn(userText) {
  const target = $("#chat-messages");
  $(".chat-welcome", target)?.remove();
  const userBubble = el("article", null, { class: "chat-message user" });
  userBubble.append(
    el("span", "你", { class: "message-avatar", "aria-hidden": "true" }),
    el("div", userText, { class: "message-content" }),
  );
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
  target.append(userBubble, aiBubble);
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
    meta.append(
      el("small", timestamp(item.updated_at)),
      item.message_count ? el("small", `${item.message_count} 条`) : el("small", ""),
    );
    entry.append(el("span", item.title), meta);
    const rename = button("重命名", () => {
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
    rename.setAttribute("aria-label", `重命名会话 ${item.title}`);

    const remove = button("删除", () => {
      if (conversation === item.id && isChatStreaming()) {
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
    remove.setAttribute("aria-label", `删除会话 ${item.title}`);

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
}

async function switchConversation(id) {
  if (activeChatAbort) {
    activeChatAbort.abort();
    status($("#chat-form"), "");
  }
  conversation = id;
  setChatHistory(false);
  updateActiveSession();
  const revision = ++historyRequest;
  clearTimeout(pendingTimer);
  renderMessages([]);
  if (id) {
    const history = await api(`/chat/history?conversation_id=${id}`);
    if (revision === historyRequest) {
      renderMessages(history);
      pollPending(history, id, revision);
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

async function runChatTurn(data, { resetInput = false } = {}) {
  if (activeChatAbort) return;
  const form = $("#chat-form");
  const revision = historyRequest;
  const abortController = new AbortController();
  activeChatAbort = abortController;
  setChatSendMode(true);
  status(form, "处理中…");

  const liveTurn = appendStreamingTurn(data.message);
  if (resetInput) form.elements.message.value = "";
  try {
    const result = await chatRequest(data, event => {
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
    }, { signal: abortController.signal });

    if (activeChatAbort === abortController) {
      activeChatAbort = null;
      setChatSendMode(false);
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
      if (revision === historyRequest) {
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
      setChatSendMode(false);
    }
  }
}

$("#chat-send").addEventListener("click", event => {
  if (!activeChatAbort) return;
  event.preventDefault();
  status($("#chat-form"), "正在停止生成…");
  activeChatAbort.abort();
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
const reportDateFilter = $("#report-date-filter");
const overviewPage = $("#page-overview");
const reportModal = $("#report-viewer-modal");
const reportModalTitle = $("#report-viewer-title");
const reportModalMeta = $("#report-viewer-meta");
const reportModalBody = $("#report-viewer-body");
const reportModalFooter = $("#report-viewer-footer");
const reportModalClose = $("#report-viewer-close");

function renderStructuredDiagnosis(text) {
  const container = el("div", null, { class: "diag-report-layout" });
  const raw = String(text || "")
    .replace(/\r\n/g, "\n")
    .replace(/\s*\[\s*(?:\d+|日报[^\]]*)\s*\]/g, "")
    .trim();
  if (!raw) {
    container.append(empty("暂无诊断内容。"));
    return container;
  }

  // 解析【标题】区块以及「原因线索 / 排查项 / 建议动作」结构
  const lines = raw.split("\n").map(line => line.trim()).filter(Boolean);
  const blocks = [];
  let currentBlock = null;
  let currentSub = null;
  let docHeading = "";

  const subHeadingRe = /^(?:#{1,4}\s*)?(?:\*\*)?(原因线索|根因分析|排查项|核查项|建议动作|优化建议|处理建议)(?:\*\*)?[：:]?$/;
  const sectionTitleRe = /^【([^】]+)】(.*)$/;

  for (const line of lines) {
    const secMatch = line.match(sectionTitleRe);
    if (secMatch) {
      const label = secMatch[1].trim();
      const rest = secMatch[2].trim();
      if (!currentBlock && !rest && /经营诊断|诊断报告/.test(label)) {
        docHeading = label;
        continue;
      }
      currentBlock = { title: label, summary: rest, sections: [] };
      blocks.push(currentBlock);
      currentSub = null;
      continue;
    }

    const subMatch = line.match(subHeadingRe);
    if (subMatch) {
      if (!currentBlock) {
        currentBlock = { title: docHeading || "诊断结论", summary: "", sections: [] };
        blocks.push(currentBlock);
      }
      currentSub = { name: subMatch[1], items: [] };
      currentBlock.sections.push(currentSub);
      continue;
    }

    const bullet = line.replace(/^(?:[-*•]|\d+[.)、])\s*/, "").trim();
    if (currentSub) {
      currentSub.items.push(bullet);
    } else if (currentBlock) {
      currentBlock.summary = currentBlock.summary ? `${currentBlock.summary}\n${line}` : line;
    } else {
      currentBlock = { title: docHeading || "经营诊断", summary: line, sections: [] };
      blocks.push(currentBlock);
    }
  }

  const hasStructuredSections = blocks.some(b => b.sections.some(s => s.items.length));
  if (!hasStructuredSections) {
    const fallback = output(raw);
    fallback.classList.add("chat-markdown", "report-markdown-body");
    container.append(fallback);
    return container;
  }

  const toneFor = (name) => {
    if (/原因|根因/.test(name)) return "is-cause";
    if (/排查|核查/.test(name)) return "is-check";
    if (/建议|动作|优化|处理/.test(name)) return "is-action";
    return "is-info";
  };

  for (const block of blocks) {
    const section = el("section", null, { class: "diag-block" });
    const summaryBanner = el("div", null, { class: "diag-summary-banner" });
    const badge = el("span", block.title, { class: "badge-pill high diag-block-badge" });
    const summaryWrap = el("div", null, { class: "diag-summary-text" });
    summaryWrap.append(badge);
    if (block.summary) {
      summaryWrap.append(el("p", block.summary));
    }
    summaryBanner.append(summaryWrap);
    section.append(summaryBanner);

    if (block.sections.length) {
      const grid = el("div", null, { class: "diag-columns-grid" });
      for (const sub of block.sections) {
        if (!sub.items.length) continue;
        const card = el("article", null, { class: `diag-column-card ${toneFor(sub.name)}` });
        const head = el("header", null, { class: "diag-column-head" });
        head.append(el("h4", sub.name), el("span", `${sub.items.length} 项`, { class: "diag-column-count" }));
        const ul = el("ul", null, { class: "diag-item-list" });
        for (const itemText of sub.items) {
          const li = el("li");
          const skuMatch = itemText.match(/^([\u4e00-\u9fa5A-Za-z0-9_-]{2,24})[：:]\s*(.+)$/);
          if (skuMatch) {
            li.append(el("strong", skuMatch[1], { class: "diag-sku-tag" }), document.createTextNode(skuMatch[2]));
          } else {
            li.textContent = itemText;
          }
          ul.append(li);
        }
        card.append(head, ul);
        grid.append(card);
      }
      section.append(grid);
    }
    container.append(section);
  }
  return container;
}

function closeReportModal() {
  if (reportModal) reportModal.hidden = true;
  overviewPage?.classList.remove("is-viewing-report");
}

function openReportModal({ title, meta = "", nodes = [], actions = [] }) {
  if (!reportModal || !reportModalBody) return;
  if (reportModalTitle) reportModalTitle.textContent = title || "报告详情";
  if (reportModalMeta) {
    reportModalMeta.textContent = meta;
    reportModalMeta.hidden = !meta;
  }
  reportModalBody.replaceChildren(...nodes);
  if (reportModalFooter) {
    reportModalFooter.replaceChildren(...actions);
    reportModalFooter.hidden = !actions.length;
  }
  overviewPage?.classList.add("is-viewing-report");
  reportModal.hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

reportModalClose?.addEventListener("click", closeReportModal);
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && reportModal && !reportModal.hidden) closeReportModal();
});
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
    lines.push("| 店铺 | 商品 | 级别 | 异常 | 当前 | 基准 | 处理状态 | AI 归因 / 评价 |");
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
    lines.push("| 店铺 | 商品 | 销量 | 销量较前日 | 销售额 | 访客 | 订单 | 转化率 | 退款率 | 库存 | 可售天数 |");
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

let openCurrentAlertsView = null;

function renderDaily(report, alertTasks = []) {
  dailyOutput.replaceChildren();
  diagnosisOutput.replaceChildren();
  openCurrentAlertsView = null;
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

  // 构建「已生成报告列表」：点击后居中弹窗阅读，不再把长篇正文直接堆在页面上
  const reportList = el("div", null, { class: "daily-report-list" });
  const addReportRow = ({ title, meta, badgeText, badgeClass, buttonText = "查看报告", kind = "", onOpen }) => {
    const row = el("div", null, { class: "daily-report-row", ...(kind ? { "data-report-kind": kind } : {}) });
    const info = el("div", null, { class: "daily-report-row-info" });
    const titleLine = el("div", null, { class: "daily-report-row-title" });
    titleLine.append(el("strong", title));
    if (badgeText) titleLine.append(el("span", badgeText, { class: `badge-pill ${badgeClass || "info"}` }));
    info.append(titleLine, el("small", meta));
    const openBtn = button(buttonText, onOpen, "ghost-button");
    row.append(info, openBtn);
    reportList.append(row);
  };

  addReportRow({
    kind: "daily",
    title: `${report.day} 运营日报`,
    meta: `共 ${fmt(report.metrics.length)} 款商品 · ${fmt(report.alerts.length)} 条异常 · 基准期 ${report.baseline_start} 起前七日`,
    badgeText: report.alerts.length ? `${report.alerts.length} 条异常` : "正常",
    badgeClass: report.alerts.length ? "warn" : "ok",
    onOpen: () => {
      const nodes = [
        brief.cloneNode(true),
        el("h4", "商品经营明细", { class: "report-modal-subtitle" }),
        table(
          ["店铺", "商品", "销量", "销量较前日", "销售额", "访客", "订单", "转化率", "退款率", "库存", "可售天数"],
          report.metrics.map(item => [
            item.store, item.sku, fmt(item.units), pct(item.units_change), fmt(item.sales),
            fmt(item.visitors), fmt(item.orders), pct(item.conversion), pct(item.refund_rate),
            fmt(item.stock), fmt(item.stock_days),
          ]),
        ),
      ];
      if (report.competitor_changes.length) {
        nodes.push(
          el("h4", "同期相关商品变动", { class: "report-modal-subtitle" }),
          table(
            ["商品类型", "商品", "快照", "变动字段"],
            report.competitor_changes.map(item => [
              item.product_type, item.name, item.snapshot_id,
              Object.keys(item.changes).map(field => watchLabels[field]).join("、"),
            ]),
          ),
        );
      }
      openReportModal({
        title: `${report.day} 运营日报`,
        meta: `基准期 ${report.baseline_start} 起前七日 · 共 ${report.metrics.length} 款商品`,
        nodes,
        actions: [
          button(
            "导出 Markdown (.md)",
            () => download(`运营日报-${report.day}.md`, buildDailyReportMarkdown(report, alertTasks), "text/markdown;charset=utf-8"),
            "ghost-button",
          ),
          button("打印报告", () => window.print(), "ghost-button"),
        ],
      });
    },
  });

  const taskMap = new Map(
    alertTasks.map(task => [`${task.store}::${task.sku}::${task.alert_type}`, task])
  );
  const pendingAlerts = alertTasks.filter(t => (t.status || "pending") === "pending").length;
  const openAlertsPage = () => {
    const nodes = [
      el("p", `基准期为 ${report.baseline_start} 起的前七日，触发销量、访客、转化率、退款率或库存阈值时自动生成异常任务。`, { class: "hint" }),
    ];
    if (report.alerts.length) {
      nodes.push(table(
        ["店铺", "商品", "级别", "异常", "当前", "基准", "AI 归因 / 评价", "处理状态"],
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
                task.status = sel.value;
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
      nodes.push(empty("当前数据未触发异常。"));
    }
    openReportModal({
      title: `${report.day} 异常提醒与闭环跟进`,
      meta: `共 ${fmt(report.alerts.length)} 条异常${pendingAlerts ? ` · 待处理 ${fmt(pendingAlerts)} 条` : ""}`,
      nodes,
      actions: [
        button(
          "导出日报 Markdown (.md)",
          () => download(`运营日报-${report.day}.md`, buildDailyReportMarkdown(report, alertTasks), "text/markdown;charset=utf-8"),
          "ghost-button",
        ),
        button("打印报告", () => window.print(), "ghost-button"),
      ],
    });
  };
  openCurrentAlertsView = openAlertsPage;

  addReportRow({
    kind: "alerts",
    title: `${report.day} 异常提醒与闭环跟进`,
    meta: report.alerts.length
      ? `共 ${fmt(report.alerts.length)} 条异常${pendingAlerts ? ` · 待处理 ${fmt(pendingAlerts)} 条` : ""}，点击查看明细并更新处理状态`
      : "当日经营指标正常，未触发异常",
    badgeText: report.alerts.length ? `${report.alerts.length} 条异常` : "无异常",
    badgeClass: report.alerts.length ? "high" : "ok",
    buttonText: "查看明细",
    onOpen: openAlertsPage,
  });

  if (report.agent_analysis?.report) {
    const diagText = report.agent_analysis.report;
    addReportRow({
      kind: "diagnosis",
      title: `${report.day} AI 异常深度诊断报告`,
      meta: "由智能诊断完成归因分析与优化建议，点击查看结构化报告",
      badgeText: "AI 诊断",
      badgeClass: "ok",
      onOpen: () => {
        openReportModal({
          title: `${report.day} AI 异常深度诊断报告`,
          meta: `诊断日期：${report.day} · 异常 ${report.alerts.length} 条 · 覆盖 ${report.metrics.length} 款商品`,
          nodes: [renderStructuredDiagnosis(diagText)],
          actions: [
            button(
              "导出诊断 Markdown (.md)",
              () => download(`AI异常诊断-${report.day}.md`, diagText, "text/markdown;charset=utf-8"),
              "ghost-button",
            ),
            button("打印报告", () => window.print(), "ghost-button"),
          ],
        });
      },
    });
  }
  diagnosisOutput.append(reportList);
  if (report.agent_error) diagnosisOutput.append(el("p", report.agent_error, { class: "error-text" }));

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
const financeDaysFilter = $("#finance-days-filter");
const financeRangeSubtitle = $("#finance-range-subtitle");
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
  const subNode = el("small", subText, { class: "finance-kpi-sub" });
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
      el("span", "反幻觉校验提示", { class: "badge-pill warn" }),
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

function smoothSplinePath(points) {
  if (!points.length) return "";
  if (points.length === 1) return `M ${points[0][0].toFixed(2)} ${points[0][1].toFixed(2)}`;
  let d = `M ${points[0][0].toFixed(2)} ${points[0][1].toFixed(2)}`;
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[Math.max(0, i - 1)];
    const p1 = points[i];
    const p2 = points[i + 1];
    const p3 = points[Math.min(points.length - 1, i + 2)];
    const tension = 0.18;
    const cp1x = p1[0] + (p2[0] - p0[0]) * tension;
    const cp1y = p1[1] + (p2[1] - p0[1]) * tension;
    const cp2x = p2[0] - (p3[0] - p1[0]) * tension;
    const cp2y = p2[1] - (p3[1] - p1[1]) * tension;
    d += ` C ${cp1x.toFixed(2)} ${cp1y.toFixed(2)}, ${cp2x.toFixed(2)} ${cp2y.toFixed(2)}, ${p2[0].toFixed(2)} ${p2[1].toFixed(2)}`;
  }
  return d;
}

function topRoundedBarPath(x, y, w, h, radius) {
  const r = Math.min(radius, w / 2, h);
  const right = x + w;
  const bottom = y + h;
  return [
    `M ${x.toFixed(2)} ${bottom.toFixed(2)}`,
    `L ${x.toFixed(2)} ${(y + r).toFixed(2)}`,
    `Q ${x.toFixed(2)} ${y.toFixed(2)} ${(x + r).toFixed(2)} ${y.toFixed(2)}`,
    `L ${(right - r).toFixed(2)} ${y.toFixed(2)}`,
    `Q ${right.toFixed(2)} ${y.toFixed(2)} ${right.toFixed(2)} ${(y + r).toFixed(2)}`,
    `L ${right.toFixed(2)} ${bottom.toFixed(2)}`,
    "Z",
  ].join(" ");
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
  const minVal = rawMin < 0 ? rawMin - span * 0.08 : 0;
  const maxVal = rawMax + span * 0.12;
  const valueRange = Math.max(maxVal - minVal, 1);

  const width = 1120;
  const height = 270;
  const pad = { top: 24, right: 26, bottom: 36, left: 64 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const yOf = val => pad.top + ((maxVal - val) / valueRange) * plotH;
  const zeroY = yOf(0);

  const stage = el("div", null, { class: "finance-chart-stage" });
  const svg = createSvgElement("svg", {
    class: "finance-chart-svg",
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": "营收、毛利、净利与广告费日趋势图",
  });

  // 现代 SaaS 渐变定义
  const defs = createSvgElement("defs");
  const makeVertGrad = (id, stops) => {
    const grad = createSvgElement("linearGradient", { id, x1: "0", y1: "0", x2: "0", y2: "1" });
    for (const [offset, color, opacity] of stops) {
      grad.append(createSvgElement("stop", { offset, "stop-color": color, "stop-opacity": String(opacity) }));
    }
    return grad;
  };
  defs.append(
    makeVertGrad("fin-bar-grad", [["0%", "rgb(59, 130, 246)", 0.28], ["100%", "rgb(59, 130, 246)", 0.04]]),
    makeVertGrad("fin-bar-grad-active", [["0%", "rgb(37, 99, 235)", 0.44], ["100%", "rgb(59, 130, 246)", 0.1]]),
    makeVertGrad("fin-net-area", [["0%", "rgb(37, 99, 235)", 0.14], ["100%", "rgb(37, 99, 235)", 0.0]]),
  );
  svg.append(defs);

  // 极简水平参考线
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
        "stroke-opacity": t === 0 ? "0.9" : "0.55",
        "stroke-dasharray": t === 0 ? "none" : "3 4",
      }),
      createSvgElement(
        "text",
        {
          x: pad.left - 10,
          y: (y + 3.5).toFixed(2),
          "text-anchor": "end",
          fill: "var(--app-muted)",
          "font-size": "11",
          class: "finance-axis-text",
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
  const barW = Math.min(28, Math.max(6, slotW * 0.36));
  const xPoints = daily.map((_, idx) => pad.left + slotW * (idx + 0.5));

  // 悬停垂直参考线（初始隐藏）
  const crosshair = createSvgElement("line", {
    x1: "0",
    y1: pad.top,
    x2: "0",
    y2: height - pad.bottom,
    stroke: "rgb(148, 163, 184)",
    "stroke-width": "1",
    "stroke-dasharray": "3 3",
    opacity: "0",
    class: "finance-chart-crosshair",
  });
  svg.append(crosshair);

  // 渐变无边框顶部圆角柱（销售额）+ 柱顶数据标注
  const barsGroup = createSvgElement("g", { class: "finance-chart-bars" });
  const barNodes = new Map();
  const labelStep = daily.length <= 14 ? 1 : Math.ceil(daily.length / 10);
  daily.forEach((day, idx) => {
    if (day.sales == null || !Number.isFinite(Number(day.sales))) return;
    const val = Number(day.sales);
    const valY = yOf(val);
    const topY = Math.min(zeroY, valY);
    const rectH = Math.max(3, Math.abs(zeroY - valY));
    const barPath = createSvgElement("path", {
      d: topRoundedBarPath(xPoints[idx] - barW / 2, topY, barW, rectH, 6),
      fill: "url(#fin-bar-grad)",
      class: "finance-chart-bar",
    });
    barNodes.set(idx, barPath);
    barsGroup.append(barPath);
    if (idx % labelStep === 0 || idx === daily.length - 1) {
      barsGroup.append(
        createSvgElement(
          "text",
          {
            x: xPoints[idx].toFixed(2),
            y: Math.max(pad.top - 4, topY - 7).toFixed(2),
            "text-anchor": "middle",
            fill: "rgb(37, 99, 235)",
            "font-size": "11.5",
            class: "finance-point-label is-bar",
          },
          formatAxisMoney(val),
        ),
      );
    }
  });
  svg.append(barsGroup);

  // 平滑曲线 + 净利柔和渐变面积
  const lineConfigs = [
    { key: "gross_profit", color: "rgb(16, 185, 129)", label: "毛利", area: false },
    { key: "net_profit", color: "rgb(37, 99, 235)", label: "净利", area: true },
    { key: "ad_spend", color: "rgb(245, 158, 11)", label: "广告费", area: false },
  ];

  const areasGroup = createSvgElement("g", { class: "finance-chart-areas" });
  const linesGroup = createSvgElement("g", { class: "finance-chart-lines" });
  const dotsByIndex = daily.map(() => []);

  for (const series of lineConfigs) {
    let segment = [];
    const flushSegment = () => {
      if (segment.length >= 2) {
        const pathD = smoothSplinePath(segment);
        if (series.area) {
          const last = segment[segment.length - 1];
          const first = segment[0];
          const areaD = `${pathD} L ${last[0].toFixed(2)} ${zeroY.toFixed(2)} L ${first[0].toFixed(2)} ${zeroY.toFixed(2)} Z`;
          areasGroup.append(createSvgElement("path", { d: areaD, fill: "url(#fin-net-area)" }));
        }
        linesGroup.append(
          createSvgElement("path", {
            d: pathD,
            fill: "none",
            stroke: series.color,
            "stroke-width": "2.4",
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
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
      segment.push([xPoints[idx], yOf(Number(raw))]);
    });
    flushSegment();

    daily.forEach((day, idx) => {
      const raw = day[series.key];
      if (raw == null || !Number.isFinite(Number(raw))) return;
      const cx = xPoints[idx].toFixed(2);
      const cy = yOf(Number(raw)).toFixed(2);
      const halo = createSvgElement("circle", {
        cx,
        cy,
        r: "8",
        fill: series.color,
        "fill-opacity": "0",
        class: "finance-dot-halo",
      });
      const restRadius = daily.length > 20 ? "1.8" : "2.6";
      const dot = createSvgElement("circle", {
        cx,
        cy,
        r: restRadius,
        fill: "var(--surface)",
        stroke: series.color,
        "stroke-width": daily.length > 20 ? "1.6" : "2",
        class: "finance-dot",
      });
      dotsByIndex[idx].push({ dot, halo, color: series.color, restRadius });
      linesGroup.append(halo, dot);
      if (daily.length <= 12 || idx === 0 || idx === daily.length - 1 || idx % labelStep === 0) {
        const yOffset = series.key === "ad_spend" ? 16 : -9;
        linesGroup.append(
          createSvgElement(
            "text",
            {
              x: cx,
              y: (Number(cy) + yOffset).toFixed(2),
              "text-anchor": "middle",
              fill: series.color,
              "font-size": "11",
              class: "finance-point-label",
            },
            formatAxisMoney(Number(raw)),
          ),
        );
      }
    });
  }
  svg.append(areasGroup, linesGroup);

  // X 轴日期刻度（支持更长时间跨度）
  const xStep = Math.max(1, Math.ceil(daily.length / 10));
  const labelsGroup = createSvgElement("g", { class: "finance-chart-labels" });
  daily.forEach((day, idx) => {
    if (idx % xStep !== 0 && idx !== daily.length - 1) return;
    labelsGroup.append(
      createSvgElement(
        "text",
        {
          x: xPoints[idx].toFixed(2),
          y: height - 11,
          "text-anchor": "middle",
          fill: "var(--app-muted)",
          "font-size": "11",
          class: "finance-axis-text",
        },
        day.date.slice(5),
      ),
    );
  });
  svg.append(labelsGroup);

  // 现代悬浮 Tooltip 卡片 + 底部结构化分色指标条
  const tooltip = el("div", null, { class: "finance-chart-tooltip", hidden: "true" });
  const readout = el("div", null, {
    class: "finance-chart-readout",
    "aria-live": "polite",
  });

  const renderReadout = (day) => {
    readout.replaceChildren();
    if (!day) return;
    readout.append(el("span", day.date, { class: "finance-readout-date" }));
    const items = [
      ["rgb(59, 130, 246)", "销售额", formatFinanceMoney(day.sales) || "—"],
      ["rgb(16, 185, 129)", "毛利", formatFinanceMoney(day.gross_profit) || "—"],
      ["rgb(37, 99, 235)", "净利", formatFinanceMoney(day.net_profit) || "—"],
      ["rgb(245, 158, 11)", "广告费", formatFinanceMoney(day.ad_spend) || "—"],
    ];
    for (const [color, label, value] of items) {
      const chip = el("span", null, { class: "finance-readout-chip" });
      const dot = el("i", null, { class: "finance-tooltip-dot" });
      dot.style.background = color;
      chip.append(dot, el("span", label, { class: "finance-readout-label" }), el("strong", value));
      readout.append(chip);
    }
    const adRoi = day.ad_roi != null ? Number(day.ad_roi) : null;
    const beRoi = day.breakeven_roi != null ? Number(day.breakeven_roi) : null;
    const isLoss = adRoi != null && beRoi != null && adRoi < beRoi;
    const roiChip = el("span", null, {
      class: `finance-readout-chip is-roi ${isLoss ? "is-loss" : "is-ok"}`,
    });
    roiChip.append(
      el("span", "推广 / 保本 ROI", { class: "finance-readout-label" }),
      el("strong", `${formatFinanceRoi(day.ad_roi) || "—"} / ${formatFinanceRoi(day.breakeven_roi) || "—"}`),
    );
    readout.append(roiChip);
  };
  renderReadout(daily[daily.length - 1]);

  let activeIdx = -1;
  const clearActive = () => {
    if (activeIdx >= 0) {
      const prevBar = barNodes.get(activeIdx);
      if (prevBar) prevBar.setAttribute("fill", "url(#fin-bar-grad)");
      for (const item of dotsByIndex[activeIdx] || []) {
        item.dot.setAttribute("r", item.restRadius || "2.6");
        item.dot.setAttribute("fill", "var(--surface)");
        item.halo.setAttribute("fill-opacity", "0");
      }
    }
    activeIdx = -1;
    crosshair.setAttribute("opacity", "0");
    tooltip.hidden = true;
  };

  const activate = (idx) => {
    if (activeIdx === idx) return;
    clearActive();
    activeIdx = idx;
    const day = daily[idx];
    const x = xPoints[idx];
    crosshair.setAttribute("x1", x.toFixed(2));
    crosshair.setAttribute("x2", x.toFixed(2));
    crosshair.setAttribute("opacity", "1");

    const bar = barNodes.get(idx);
    if (bar) bar.setAttribute("fill", "url(#fin-bar-grad-active)");
    for (const item of dotsByIndex[idx] || []) {
      item.dot.setAttribute("r", "4.5");
      item.dot.setAttribute("fill", item.color);
      item.halo.setAttribute("fill-opacity", "0.22");
    }

    renderReadout(day);

    tooltip.replaceChildren();
    tooltip.append(el("div", day.date, { class: "finance-tooltip-date" }));
    const rows = [
      ["rgb(59, 130, 246)", "销售额", formatFinanceMoney(day.sales)],
      ["rgb(16, 185, 129)", "毛利", formatFinanceMoney(day.gross_profit)],
      ["rgb(37, 99, 235)", "净利", formatFinanceMoney(day.net_profit)],
      ["rgb(245, 158, 11)", "广告费", formatFinanceMoney(day.ad_spend)],
    ];
    for (const [color, label, value] of rows) {
      const r = el("div", null, { class: "finance-tooltip-row" });
      const left = el("span", null, { class: "finance-tooltip-label" });
      const swatch = el("i", null, { class: "finance-tooltip-dot" });
      swatch.style.background = color;
      left.append(swatch, document.createTextNode(label));
      r.append(left, el("strong", value));
      tooltip.append(r);
    }
    const roiFooter = el("div", `推广 ROI ${formatFinanceRoi(day.ad_roi)} · 保本 ${formatFinanceRoi(day.breakeven_roi)}`, {
      class: "finance-tooltip-foot",
    });
    tooltip.append(roiFooter);
    tooltip.hidden = false;

    const pctX = (x / width) * 100;
    tooltip.style.left = `${pctX.toFixed(2)}%`;
    tooltip.classList.toggle("is-right", pctX < 62);
    tooltip.classList.toggle("is-left", pctX >= 62);
  };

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
    hit.addEventListener("mouseenter", () => activate(idx));
    hit.addEventListener("focus", () => activate(idx));
    hitGroup.append(hit);
  });
  svg.append(hitGroup);
  stage.addEventListener("mouseleave", clearActive);

  stage.append(svg, tooltip);
  financeTrendChart.replaceChildren(stage, readout);
}

async function loadFinanceOverview() {
  if (!financeKpiGrid) return;
  const ticket = ++financeRevision;
  const selectedPlatform = financePlatformFilter?.value || "";
  const selectedDays = financeDaysFilter?.value || "30";
  if (financeRangeSubtitle) {
    financeRangeSubtitle.textContent = `按平台汇总最近 ${selectedDays} 天利润与推广 ROI。`;
  }
  const params = new URLSearchParams({ days: selectedDays });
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
  const datePairs = days.map(day => [day, day]);
  const placeholder = days.length ? undefined : "暂无经营日期";
  options(daySelect, datePairs, placeholder);
  if (reportDateFilter) {
    options(reportDateFilter, datePairs, placeholder);
    reportDateFilter.value = daySelect.value;
  }
  await Promise.all([loadDaily(), loadFinanceOverview()]);
}

financePlatformFilter?.addEventListener("change", () => void loadFinanceOverview());
financeDaysFilter?.addEventListener("change", () => void loadFinanceOverview());
$("#finance-export-csv")?.addEventListener("click", () => {
  const trigger = $("#finance-export-csv");
  const statusRegion = $("#finance-export-status");
  void busy(statusRegion, trigger, async () => {
    const selectedPlatform = financePlatformFilter?.value || "";
    const selectedDays = financeDaysFilter?.value || "30";
    const params = new URLSearchParams({ days: selectedDays });
    if (selectedPlatform) params.set("platform", selectedPlatform);
    await downloadAuthedFile(
      `/operations/finance/export?${params.toString()}`,
      "finance_overview_export.csv",
      "财务导出失败",
    );
    return "已导出财务数据表格";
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
daySelect.addEventListener("change", () => {
  if (reportDateFilter && reportDateFilter.value !== daySelect.value) {
    reportDateFilter.value = daySelect.value;
  }
  void loadDaily();
});
reportDateFilter?.addEventListener("change", () => {
  if (daySelect.value !== reportDateFilter.value) {
    daySelect.value = reportDateFilter.value;
  }
  void loadDaily();
});
submit($("#daily-form"), async () => {
  const day = daySelect.value;
  if (!day) throw new Error("请先导入经营数据");
  const report = await api(`/jobs/daily-run?day=${day}`, "POST");
  const tasks = await api(`/alerts?day=${day}`).catch(() => []);
  if (daySelect.value === day) {
    ++dailyRevision;
    renderDaily(report, tasks);
  }
  const count = Array.isArray(report?.alerts) ? report.alerts.length : 0;
  return count
    ? `已生成 ${day} 日报，发现 ${count} 条异常，已展示在下方「运营日报」中。`
    : `已生成 ${day} 日报，当日未触发异常。`;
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
dailyDiagnose.addEventListener("click", () => {
  const day = daySelect.value;
  if (!day) {
    status($("#daily-form"), "请先选择经营日期并生成日报", true);
    return;
  }
  const prevLabel = dailyDiagnose.textContent;
  void busy($("#daily-form"), dailyDiagnose, async () => {
    dailyDiagnose.textContent = "AI 排查中...";
    try {
      const result = await api(`/reports/daily/diagnose?day=${day}`, "POST");
      if (day === daySelect.value) {
        await loadDaily();
        if (result?.report && !diagnosisOutput.querySelector('[data-report-kind="diagnosis"]')) {
          const row = el("div", null, { class: "daily-report-row", "data-report-kind": "diagnosis" });
          const info = el("div", null, { class: "daily-report-row-info" });
          const titleLine = el("div", null, { class: "daily-report-row-title" });
          titleLine.append(el("strong", `${day} AI 异常深度诊断报告`), el("span", "AI 诊断", { class: "badge-pill ok" }));
          info.append(titleLine, el("small", "点击弹窗阅读完整诊断内容"));
          const openBtn = button("查看报告", () => {
            openReportModal({
              title: `${day} AI 异常深度诊断报告`,
              meta: `诊断日期：${day}`,
              nodes: [renderStructuredDiagnosis(result.report)],
              actions: [
                button("导出诊断 Markdown (.md)", () => download(`AI异常诊断-${day}.md`, result.report, "text/markdown;charset=utf-8"), "ghost-button"),
                button("打印报告", () => window.print(), "ghost-button"),
              ],
            });
          }, "ghost-button");
          row.append(info, openBtn);
          const list = diagnosisOutput.querySelector(".daily-report-list") || diagnosisOutput;
          list.append(row);
        }
        diagnosisOutput.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      return "AI 异常排查已完成，已加入下方报告列表，点击「查看报告」即可弹窗阅读。";
    } finally {
      dailyDiagnose.textContent = prevLabel;
      if (day === daySelect.value) dailyDiagnose.disabled = false;
    }
  });
});
for (const tile of $$('[data-jump-alerts="true"]')) {
  tile.addEventListener("click", () => {
    if (openCurrentAlertsView) {
      openCurrentAlertsView();
    } else {
      diagnosisOutput?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
}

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
const watchPagination = $("#watch-pagination");
const watchSearchInput = $("#watch-search-input");
const watchStatusFilter = $("#watch-status-filter");
const watchAddModal = $("#watch-add-modal");
const watchOpenAdd = $("#watch-open-add");
const watchCloseAdd = $("#watch-close-add");
const competitorsPage = $("#page-competitors");
const watchHistoryModal = $("#watch-history-modal");
const watchHistoryTitle = $("#watch-history-title");
const watchCloseHistory = $("#watch-close-history");
const WATCH_PAGE_SIZE = 8;
let watchCurrentPage = 1;

function openWatchAddModal() {
  if (watchAddModal) watchAddModal.hidden = false;
  watchForm?.elements?.name?.focus();
}
function closeWatchAddModal() {
  if (watchAddModal) watchAddModal.hidden = true;
}
function openWatchHistoryModal(title) {
  if (watchHistoryTitle && title) watchHistoryTitle.textContent = title;
  competitorsPage?.classList.add("is-viewing-watch");
  if (watchHistoryModal) watchHistoryModal.hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function closeWatchHistoryModal() {
  if (watchHistoryModal) watchHistoryModal.hidden = true;
  competitorsPage?.classList.remove("is-viewing-watch");
}
watchOpenAdd?.addEventListener("click", openWatchAddModal);
watchCloseAdd?.addEventListener("click", closeWatchAddModal);
watchCloseHistory?.addEventListener("click", closeWatchHistoryModal);
watchAddModal?.addEventListener("click", e => { if (e.target === watchAddModal) closeWatchAddModal(); });
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (watchHistoryModal && !watchHistoryModal.hidden) closeWatchHistoryModal();
  else if (watchAddModal && !watchAddModal.hidden) closeWatchAddModal();
});
watchSearchInput?.addEventListener("input", () => { watchCurrentPage = 1; renderWatches(); });
watchStatusFilter?.addEventListener("change", () => { watchCurrentPage = 1; renderWatches(); });
const watchAutomation = $("#watch-automation-form");
const watchForm = $("#watch-form");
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

async function showWatch(id, { openModal = true } = {}) {
  selectedWatch = id;
  const revision = ++watchRevision;
  const result = await api(`/api/competitors/${id}/history`);
  if (revision !== watchRevision) return;
  const item = result.watch;
  watchHistory.replaceChildren();
  const topActions = el("div", null, { class: "form-actions" });
  const collectNowBtn = button("立即采集最新内容", () => void busy(topActions, collectNowBtn, async () => {
    const res = await api(`/api/competitors/${id}/collect`, "POST");
    await Promise.all([loadWatches(), showWatch(id, { openModal: true })]);
    return `采集成功，已获取 ${res.field_count ?? 0} 项商品信息`;
  }), "ghost-button");
  topActions.append(collectNowBtn, el("span", null, { class: "status" }));
  watchHistory.append(topActions);
  if (!result.history.length) watchHistory.append(empty("暂无快照。点击上方「立即采集最新内容」或等待定时采集。"));
  else {
    const body = [];
    for (const snapshot of result.history) {
      for (const [field, value] of Object.entries(snapshot.fields)) {
        const origin = { browser: "浏览器", kleardata: "数据源", mcp: "数据源" }[snapshot.source] || snapshot.source;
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
      const reportRes = await api(`/api/competitors/${id}/report`, "POST");
      const md = output(reportRes.report);
      md.classList.add("chat-markdown", "report-markdown-body");
      resultBox.replaceChildren(md, button("导出报告", () => download(`${item.name}-变动报告.md`, reportRes.report)));
    }));
    actions.append(generate, el("span", null, { class: "status" }));
    watchHistory.append(actions, resultBox);
  }
  if (openModal) openWatchHistoryModal(`${item.name} · 采集历史与变化`);
}

function renderWatches() {
  const { product_type } = fields(watchAnalysis);
  const keyword = (watchSearchInput?.value || "").trim().toLowerCase();
  const statusVal = watchStatusFilter?.value || "";
  const items = watchItems.filter(item => {
    if (product_type && item.product_type !== product_type) return false;
    if (statusVal === "active" && !item.active) return false;
    if (statusVal === "paused" && item.active) return false;
    if (keyword) {
      const hay = `${item.name || ""} ${item.product_type || ""} ${platform(item.platform)} ${item.url || ""}`.toLowerCase();
      if (!hay.includes(keyword)) return false;
    }
    return true;
  });
  if (!items.some(item => item.id === selectedWatch)) {
    selectedWatch = null;
    ++watchRevision;
  }
  if (!items.length) {
    watches.replaceChildren(empty(watchItems.length ? "没有匹配当前搜索或筛选条件的关注商品。" : "还没有关注商品，点击右上角「+ 添加关注商品」即可开始。"));
    if (watchPagination) { watchPagination.hidden = true; watchPagination.replaceChildren(); }
    return;
  }

  const totalPages = Math.max(1, Math.ceil(items.length / WATCH_PAGE_SIZE));
  if (watchCurrentPage > totalPages) watchCurrentPage = totalPages;
  const start = (watchCurrentPage - 1) * WATCH_PAGE_SIZE;
  const pageItems = items.slice(start, start + WATCH_PAGE_SIZE);

  watches.replaceChildren(table(["商品类型", "自定义商品名称", "平台", "状态", "操作"], pageItems.map(item => {
    const actions = el("div", null, { class: "form-actions" });
    const history = button("查看变化", () => void busy(actions, history, () => showWatch(item.id, { openModal: true })));
    const collectBtn = button("立即采集", () => void busy(actions, collectBtn, async () => {
      const res = await api(`/api/competitors/${item.id}/collect`, "POST");
      await loadWatches();
      return `已采集 ${res.field_count ?? 0} 项字段`;
    }));
    const toggle = button(item.active ? "暂停" : "启用", () => void busy(actions, toggle, async () => {
      await api(`/api/competitors/${item.id}`, "PATCH", { active: !item.active });
      await loadWatches();
    }));
    actions.append(history, collectBtn, toggle, el("span", null, { class: "status" }));
    const statusLabel = item.last_error
      ? (/insufficient_credits|402/i.test(item.last_error) ? "数据源暂不可用" : "采集异常")
      : (item.active ? "关注中" : "已暂停");
    return [item.product_type, el("a", item.name, { href: item.url, target: "_blank", rel: "noopener noreferrer" }),
      platform(item.platform), statusLabel, actions];
  })));

  if (watchPagination) {
    watchPagination.replaceChildren();
    watchPagination.hidden = items.length <= WATCH_PAGE_SIZE;
    if (!watchPagination.hidden) {
      const prevBtn = button("上一页", () => { watchCurrentPage = Math.max(1, watchCurrentPage - 1); renderWatches(); }, "ghost-button");
      const nextBtn = button("下一页", () => { watchCurrentPage = Math.min(totalPages, watchCurrentPage + 1); renderWatches(); }, "ghost-button");
      prevBtn.disabled = watchCurrentPage <= 1;
      nextBtn.disabled = watchCurrentPage >= totalPages;
      watchPagination.append(
        el("span", `共 ${fmt(items.length)} 个关注商品 · 第 ${watchCurrentPage} / ${totalPages} 页`, { class: "hint" }),
        el("div", null, { class: "form-actions" }),
      );
      watchPagination.lastElementChild.append(prevBtn, nextBtn);
    }
  }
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
  watchAnalysisSummary.append(table(
    ["商品类型", "关注数", "可比较", "有变动", ...changedFields.map(field => `${watchLabels[field]}变动`)],
    groups.map(row => [row.product_type, row.tracked, row.compared, row.changed,
      ...changedFields.map(field => row.fields[field])]),
  ));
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
    const openGroupReport = () => {
      const md = output(result.report);
      md.classList.add("chat-markdown", "report-markdown-body");
      watchHistory.replaceChildren(
        md,
        el("div", null, { class: "form-actions" }),
      );
      watchHistory.lastElementChild.append(
        button("导出分组报告 (.md)", () => download("市场商品动态分析.md", result.report, "text/markdown;charset=utf-8"), "ghost-button"),
      );
      openWatchHistoryModal("商品分组变动分析报告");
    };
    const row = el("div", null, { class: "daily-report-row" });
    const info = el("div", null, { class: "daily-report-row-info" });
    info.append(el("strong", "商品分组变动分析报告"), el("small", "报告已生成，点击在弹窗中阅读或导出"));
    row.append(info, button("查看报告", openGroupReport, "ghost-button"));
    watchAnalysisReport.replaceChildren(row);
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
  await loadWatchAnalysis();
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
  watchCurrentPage = 1;
  closeWatchAddModal();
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
