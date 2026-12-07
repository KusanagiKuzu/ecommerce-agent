import { $, $$, api, busy, el, fields, renderMarkdown, status, submit, timestamp } from "./ui.js";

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

const titles = {
  search: "智能问答与检索",
  upload: "上传与资料管理",
  import: "文件夹与公众号导入",
};
let queryMode = "chat";

function showPanel(view) {
  $$("[data-rag-panel]").forEach(node => { node.hidden = node.dataset.ragPanel !== view; });
  $$("[data-view][aria-pressed]").forEach(btn => {
    const active = btn.dataset.view === view;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
  $("#panel-title").textContent = titles[view] || "业务知识库";
}

$$("[data-view]").forEach(btn => btn.addEventListener("click", () => showPanel(btn.dataset.view)));

$$("[data-query-mode]").forEach(btn => {
  btn.addEventListener("click", () => {
    queryMode = btn.dataset.queryMode;
    $$("[data-query-mode]").forEach(item => {
      const active = item === btn;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    $("#question-input").placeholder = queryMode === "chat"
      ? "输入业务问题（AI 基于知识库资料归纳作答）…"
      : "输入关键词检索匹配的原始文档片段…";
  });
});

function renderEmptyState() {
  const target = $("#knowledge-results");
  target.replaceChildren();
  const wrap = el("div", null, { class: "chat-empty", id: "rag-empty-state" });
  const hero = el("div", null, { class: "hero" });
  const ns = "http://www.w3.org/2000/svg";
  const heroSvg = document.createElementNS(ns, "svg");
  heroSvg.setAttribute("class", "ui-icon");
  heroSvg.setAttribute("width", "30");
  heroSvg.setAttribute("height", "30");
  heroSvg.setAttribute("aria-hidden", "true");
  const heroUse = document.createElementNS(ns, "use");
  heroUse.setAttribute("href", "/static/icons.svg#library");
  heroSvg.append(heroUse);
  hero.append(heroSvg);
  wrap.append(
    hero,
    el("h3", "提问或检索你的业务知识库"),
    el("p", "严格依据已入库的商品手册、平台规范、SOP 或复盘资料回答，并自动标注出处片段。"),
  );
  target.append(wrap);
}

$("#clear-rag-chat").addEventListener("click", renderEmptyState);

async function loadDocuments() {
  const [docs, health] = await Promise.all([
    api("/api/rag/documents"),
    api("/api/rag/health").catch(() => null),
  ]);
  const totalChunks = health?.chunk_count ?? docs.reduce((sum, item) => sum + (item.chunk_count || 0), 0);
  $("#stat-badge").textContent = `${docs.length} 份资料`;
  $("#chunk-stat").textContent = `共 ${totalChunks} 个知识片段`;
  if (health?.mode) {
    $("#rag-mode-label").textContent = health.mode === "vector" ? "Qdrant 向量语义库" : "SQLite 混合知识库";
  }

  const listNode = $("#documents");
  const statusNode = $("#doc-list-status");
  if (!docs.length) {
    listNode.replaceChildren(el("li", "还没有知识库资料，请先上传文档或批量导入。"));
    return;
  }
  listNode.replaceChildren(...docs.map(item => {
    const li = el("li", null, { class: "rag-doc-row" });
    const meta = el("div", null, { class: "rag-doc-meta" });
    meta.append(
      el("strong", item.name),
      el("small", `${item.chunk_count ?? 0} 个片段 · 入库时间 ${timestamp(item.created_at)}`),
    );
    const delBtn = el("button", "删除", { type: "button", class: "btn btn-outline rag-delete-btn" });
    delBtn.addEventListener("click", () => {
      if (!window.confirm(`确定从知识库移除「${item.name}」吗？`)) return;
      void busy(statusNode, delBtn, async () => {
        await api(`/api/rag/documents/${item.id}`, "DELETE");
        await loadDocuments();
        return `已删除「${item.name}」`;
      });
    });
    li.append(meta, delBtn);
    return li;
  }));
}

submit($("#knowledge-upload"), async form => {
  const doc = await api("/api/rag/upload", "POST", new FormData(form));
  form.reset();
  await loadDocuments();
  return doc.existing ? `「${doc.name}」已在知识库中（跳过重复内容）。` : `已入库「${doc.name}」，切分 ${doc.chunks} 个片段。`;
});

submit($("#folder-import-form"), async form => {
  const { folder_path } = fields(form);
  const res = await api("/api/rag/import-folder", "POST", { folder_path });
  await loadDocuments();
  return `导入完成：新增 ${res.imported_files} 份文件（${res.total_chunks} 个片段），跳过已存在 ${res.skipped_existing || 0} 份。`;
});

submit($("#wechat-import-form"), async form => {
  const { url } = fields(form);
  const res = await api("/api/rag/import-wechat", "POST", { url });
  form.reset();
  await loadDocuments();
  return res.existing
    ? `公众号文章《${res.title}》已在知识库中。`
    : `已导入公众号文章《${res.title}》（${res.chunks} 个片段）。`;
});

function appendRagBubble(role, text, sources = []) {
  const target = $("#knowledge-results");
  $(".chat-empty", target)?.remove();
  const row = el("article", null, { class: `msg ${role}` });
  const avatar = el("div", role === "user" ? "你" : "AI", { class: `msg-avatar ${role}` });
  const bubble = el("div", null, { class: "msg-bubble" });
  if (role === "ai") bubble.append(renderMarkdown(text, "rag-markdown"));
  else bubble.append(el("div", text));
  if (sources.length) {
    const srcWrap = el("div", null, { class: "msg-sources" });
    for (const src of sources) {
      const label = `${src.source || "知识文档"} · 片段 ${(src.chunk_index ?? 0) + 1}`;
      srcWrap.append(el("span", label, { class: "src-tag", title: src.snippet || "" }));
    }
    bubble.append(srcWrap);
  }
  row.append(avatar, bubble);
  target.append(row);
  target.scrollTop = target.scrollHeight;
}

submit($("#knowledge-search"), async form => {
  const question = fields(form).q.trim();
  if (!question) return;
  const target = $("#knowledge-results");

  if (queryMode === "chunks") {
    const hits = await api(`/api/rag/search?q=${encodeURIComponent(question)}`);
    target.replaceChildren();
    if (!hits.length) {
      target.append(el("p", "没有找到匹配的知识片段。", { class: "chat-empty" }));
      return;
    }
    for (const item of hits) {
      const row = el("article", null, { class: "msg rag-hit" });
      const scoreText = item.score != null ? ` · 相关度 ${Math.round(item.score * 100)}%` : "";
      row.append(el("h3", `${item.name} · ${item.ref}${scoreText}`), el("p", item.text));
      target.append(row);
    }
    target.scrollTop = 0;
    return;
  }

  form.reset();
  appendRagBubble("user", question);
  const res = await api("/api/rag/chat", "POST", { question });
  appendRagBubble("ai", res.answer, res.sources || []);
});

$("#question-input").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    event.target.form.requestSubmit();
  }
});

void loadDocuments().catch(error => status($("#knowledge-search"), error.message, true));
