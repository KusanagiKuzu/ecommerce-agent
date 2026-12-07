import {
  $,
  api,
  busy,
  button,
  el,
  empty,
  fmt,
  jsonObject,
  options,
  platform,
  status,
  submit,
  table,
  timestamp,
} from "./ui.js";

const BASE = "/api/settings/mcp";

function isAdmin() {
  return (
    window.currentUser?.role === "admin"
    || document.documentElement.getAttribute("data-role") === "admin"
  );
}

function splitShellArgs(line) {
  const args = [];
  let current = "";
  let quote = null;
  let hasToken = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      hasToken = true;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
      hasToken = true;
    } else if (/\s/.test(ch)) {
      if (hasToken) {
        args.push(current);
        current = "";
        hasToken = false;
      }
    } else {
      current += ch;
      hasToken = true;
    }
  }
  if (quote) throw new Error("启动参数中存在未闭合的引号");
  if (hasToken) args.push(current);
  return args;
}

function parseArgsInput(raw) {
  const text = String(raw || "").trim();
  if (!text) return [];
  if (text.startsWith("[")) {
    let parsed;
    try {
      parsed = JSON.parse(text);
    } catch {
      throw new Error("启动参数 JSON 格式无效，应为字符串数组");
    }
    if (!Array.isArray(parsed)) {
      throw new Error("启动参数 JSON 必须为字符串数组");
    }
    return parsed.map(item => String(item ?? ""));
  }
  if (/[\r\n]/.test(text)) {
    return text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  }
  return splitShellArgs(text);
}

function emptyNotice(message) {
  const node = empty(message);
  node.classList.add("empty-state");
  return node;
}

function formatTransportLabel(transport) {
  if (transport === "sse") return "SSE";
  if (transport === "stdio") return "stdio（本地）";
  return "Streamable HTTP";
}

export function mountMcp(onConnectionsChanged, onReference) {
  const list = $("#mcp-server-list");
  const listStatus = $("#mcp-list-status");
  const search = $("#mcp-search");
  const editor = $("#mcp-form");
  const add = $("#mcp-add-server");
  const draftTest = $("#mcp-test-draft");
  const saveButton = editor.querySelector('button[type="submit"]');
  const endpointField = $("#mcp-endpoint-field");
  const stdioFields = $("#mcp-stdio-fields");
  const stdioAdminNotice = $("#mcp-stdio-admin-notice");
  const envHint = $("#mcp-env-hint");
  const diagnosticPanel = $("#mcp-diagnostic");
  const toolsPanel = $("#mcp-tools");
  const toolsForm = $("#mcp-tool-form");
  const toolOutput = $("#mcp-tool-result");
  const referenceButton = $("#mcp-reference-tool-result");

  const cacheDataset = $("#mcp-cache-dataset");
  const cacheRefresh = $("#mcp-cache-refresh");
  const cacheClear = $("#mcp-cache-clear");
  const cacheStatus = $("#mcp-cache-status");
  const cacheSummary = $("#mcp-cache-summary");

  const aliasPlatform = $("#mcp-alias-platform");
  const aliasSearch = $("#mcp-alias-search");
  const aliasStatus = $("#mcp-alias-status");
  const aliasList = $("#mcp-alias-list");

  let connections = [];
  let editing = null;
  let inspecting = null;
  let catalog = [];
  let lastResult = null;
  let testRequest = 0;
  let aliasSearchTimer;

  function syncTransportFields() {
    const isStdio = editor.elements.transport.value === "stdio";
    if (endpointField) endpointField.hidden = isStdio;
    if (stdioFields) stdioFields.hidden = !isStdio;
    editor.elements.endpoint.required = !isStdio;
    if (editor.elements.command) editor.elements.command.required = isStdio;

    const blockedForUser = isStdio && !isAdmin();
    if (stdioAdminNotice) stdioAdminNotice.hidden = !blockedForUser;
    if (draftTest) draftTest.disabled = blockedForUser;
    if (saveButton) saveButton.disabled = blockedForUser;
  }

  function clearDiagnostic() {
    if (!diagnosticPanel) return;
    diagnosticPanel.hidden = true;
    diagnosticPanel.replaceChildren();
  }

  function renderDiagnostic(targetName, { ok, result = null, error = null }) {
    if (!diagnosticPanel) return;
    diagnosticPanel.replaceChildren();
    diagnosticPanel.hidden = false;
    diagnosticPanel.classList.toggle("is-ok", Boolean(ok));
    diagnosticPanel.classList.toggle("is-error", !ok);

    const header = el("header", null, { class: "mcp-editor-heading" });
    const titleWrap = el("div");
    const badge = el("span", ok ? "连通正常" : "连接失败", {
      class: `badge-pill ${ok ? "ok" : "high"}`,
    });
    const heading = el("h3");
    heading.append(badge, document.createTextNode(` ${targetName || "MCP 连接"} · 连通性诊断`));
    titleWrap.append(heading);
    const closeBtn = button("×", clearDiagnostic, "mcp-close-button");
    closeBtn.setAttribute("aria-label", "关闭诊断结果");
    header.append(titleWrap, closeBtn);
    diagnosticPanel.append(header);

    const grid = el("div", null, { class: "mcp-diagnostic-grid" });
    const addItem = (label, value) => {
      const card = el("div", null, { class: "mcp-diagnostic-item" });
      card.append(el("span", label, { class: "mcp-diagnostic-label" }), el("strong", value));
      grid.append(card);
    };

    if (ok && result) {
      const diag = result.diagnostic || {};
      addItem("状态（ok）", "true");
      addItem("发现工具数", String((result.tools || []).length));
      addItem("阶段（stage）", diag.stage || "listed_tools");
      if (result.elapsed_ms != null) addItem("耗时", `${result.elapsed_ms} ms`);
      diagnosticPanel.append(grid);
      const missing = result.missing_mappings || [];
      if (missing.length) {
        diagnosticPanel.append(
          el("p", `未找到映射工具：${missing.join("、")}`, { class: "mcp-diagnostic-hint is-warn" })
        );
      }
      return;
    }

    const diag = error?.diagnostic || {};
    addItem("状态（ok）", "false");
    addItem("错误码（error_code）", diag.error_code || "mcp_connection_error");
    addItem("失败阶段（stage）", diag.stage || "unknown");
    addItem("HTTP 状态码", diag.http_status != null ? String(diag.http_status) : "—");
    addItem("重试次数（retry_count）", diag.retry_count != null ? String(diag.retry_count) : "0");
    if (diag.transport) addItem("传输方式", diag.transport);
    diagnosticPanel.append(grid);

    const hintText = diag.hint || error?.message || "连接失败，请核对配置后重试。";
    diagnosticPanel.append(
      el("p", `诊断详情：${error?.message || hintText}`, { class: "hint" }),
      el("p", `修复建议：${hintText}`, { class: "mcp-diagnostic-hint" })
    );
  }

  function openEditor(source) {
    editing = source;
    editor.reset();
    editor.hidden = false;
    $("#mcp-editor-title").textContent = source ? "编辑服务器" : "添加服务器";
    if (source) {
      for (const name of ["name", "transport", "endpoint", "priority"]) {
        editor.elements[name].value = source[name] ?? editor.elements[name].value;
      }
      if (editor.elements.command) editor.elements.command.value = source.command || "";
      if (editor.elements.args) {
        const args = Array.isArray(source.args) ? source.args : [];
        editor.elements.args.value = args.some(item => /[\r\n]/.test(String(item)))
          ? JSON.stringify(args)
          : args.join("\n");
      }
      editor.elements.enabled.checked = source.enabled;
      if (Object.keys(source.capabilities || {}).length) {
        editor.elements.capabilities.value = JSON.stringify(source.capabilities, null, 2);
      }
    }
    editor.elements.api_key.placeholder = source?.has_api_key ? "已保存，留空保留" : "服务签发的密钥，支持 Bearer 前缀";
    editor.elements.headers.placeholder = source?.has_headers ? "已保存，留空保留" : '{"X-API-Key":"..."}';
    if (editor.elements.env) {
      editor.elements.env.placeholder = source?.has_env
        ? `已保存 ${source.env_keys?.length || 0} 个变量，留空保留`
        : '{"API_KEY":"..."}';
    }
    if (envHint) {
      envHint.textContent = source?.has_env && source.env_keys?.length
        ? `已脱敏保存环境变量键名：${source.env_keys.join("、")}（仅显示键名，不回显值；留空保留，填写新 JSON 将覆盖）。`
        : "环境变量仅在服务端保存与注入，前端只展示键名。";
    }
    syncTransportFields();
    status(editor);
    editor.elements.name.focus();
  }

  function closeEditor() {
    editor.hidden = true;
    editor.reset();
    editing = null;
    if (envHint) envHint.textContent = "";
    syncTransportFields();
  }

  function editorData() {
    const controls = editor.elements;
    const transport = controls.transport.value;
    const body = {
      name: controls.name.value.trim(),
      transport,
      endpoint: transport === "stdio" ? "" : controls.endpoint.value.trim(),
      enabled: controls.enabled.checked,
      priority: Number(controls.priority.value),
      capabilities: jsonObject(controls.capabilities.value.trim(), "能力映射"),
    };
    if (transport === "stdio") {
      body.command = controls.command.value.trim();
      body.args = parseArgsInput(controls.args.value);
      const rawEnv = controls.env.value.trim();
      if (rawEnv) {
        body.env = jsonObject(rawEnv, "环境变量");
      } else if (controls.clear_credentials.checked) {
        body.env = {};
      }
    } else {
      if (controls.clear_credentials.checked || controls.api_key.value.trim()) {
        body.api_key = controls.api_key.value.trim();
      }
      if (controls.clear_credentials.checked || controls.headers.value.trim()) {
        body.headers = jsonObject(controls.headers.value.trim(), "请求头");
      }
    }
    return body;
  }

  function renderConnections() {
    const term = search.value.trim().toLowerCase();
    const admin = isAdmin();
    const shown = connections.filter(item =>
      `${item.name} ${item.endpoint || ""} ${item.command || ""} ${(item.args || []).join(" ")}`
        .toLowerCase()
        .includes(term)
    );
    list.replaceChildren(...shown.map(item => {
      const card = el("article", null, { class: "mcp-server-card" });
      const identity = el("div", null, { class: "mcp-server-identity" });
      const targetDisplay = item.transport === "stdio"
        ? [item.command, ...(item.args || [])].filter(Boolean).join(" ")
        : item.endpoint;
      const titleRow = el("div", null, { class: "mcp-server-title-row" });
      const badges = el("div", null, { class: "mcp-server-badges" });
      badges.append(
        el("span", item.enabled ? "已启用" : "已停用", {
          class: `badge-pill mcp-status-badge ${item.enabled ? "ok" : "off"}`,
        }),
        el("span", formatTransportLabel(item.transport), {
          class: `badge-pill mcp-transport-badge ${item.transport === "stdio" ? "warn" : "info"}`,
        }),
      );
      titleRow.append(el("strong", item.name), badges);
      const meta = [`优先级 ${item.priority ?? 10}`];
      if (item.transport === "stdio" && item.has_env && item.env_keys?.length) {
        meta.push(`环境变量 ${item.env_keys.join(" / ")}`);
      }
      if (item.transport === "stdio" && !admin) {
        meta.push("仅管理员可操作");
      }
      identity.append(
        titleRow,
        el("small", targetDisplay || "—", { title: targetDisplay || "" }),
        el("small", meta.join(" · "), { class: "mcp-server-meta" })
      );
      const actions = el("div", null, { class: "mcp-server-actions" });
      const stdioLocked = item.transport === "stdio" && !admin;

      const view = button("测试 / 工具", () => void busy(listStatus, view, async () => {
        const request = ++testRequest;
        try {
          const result = await api(`${BASE}/${item.id}/test`, "POST");
          if (request === testRequest) {
            renderDiagnostic(item.name, { ok: true, result });
            showTools(result, item);
          }
        } catch (error) {
          if (request === testRequest) {
            renderDiagnostic(item.name, { ok: false, error });
          }
          throw error;
        }
      }));
      const edit = button("编辑", () => openEditor(item));
      const toggle = button(item.enabled ? "停用" : "启用", () => void busy(listStatus, toggle, async () => {
        const payload = {
          name: item.name,
          endpoint: item.endpoint || "",
          transport: item.transport,
          enabled: !item.enabled,
        };
        if (item.transport === "stdio") {
          payload.command = item.command || "";
          payload.args = item.args || [];
        }
        await api(`${BASE}/${item.id}`, "PUT", payload);
        await refreshConnections();
        return item.enabled ? "已停用连接" : "已启用连接";
      }));
      const remove = button("删除", () => {
        if (!window.confirm(`删除连接“${item.name}”？`)) return;
        void busy(listStatus, remove, async () => {
          await api(`${BASE}/${item.id}`, "DELETE");
          if (editing?.id === item.id) closeEditor();
          if (inspecting?.id === item.id) toolsPanel.hidden = true;
          await refreshConnections();
          return "已删除连接";
        });
      }, "ghost-button mcp-delete-button");

      if (stdioLocked) {
        for (const btn of [view, toggle, remove]) {
          btn.disabled = true;
          btn.title = "stdio 连接仅限管理员配置与测试";
        }
      }
      actions.append(view, edit, toggle, remove);
      card.append(identity, actions);
      return card;
    }));
    if (!shown.length) list.append(emptyNotice(connections.length ? "没有匹配的服务器。" : "还没有保存 MCP 服务器。"));
  }

  async function loadConnectionsOnly() {
    connections = await api(BASE);
    renderConnections();
    if (inspecting) {
      inspecting = connections.find(item => item.id === inspecting.id) || null;
      toolsForm.hidden = !inspecting?.enabled || !catalog.length;
    }
  }

  function renderCacheSummary(data) {
    if (!cacheSummary) return;
    cacheSummary.replaceChildren();
    const admin = isAdmin();
    if (cacheClear) {
      cacheClear.disabled = !admin || !data.total_entries;
      cacheClear.title = admin ? "清理缓存（可按平台筛选）" : "仅管理员可清理缓存";
    }

    if (cacheDataset) {
      const datasetKeys = Object.keys(data.by_dataset || {});
      options(
        cacheDataset,
        datasetKeys.map(ds => [ds, `${platform(ds)} (${ds})`]),
        "全部平台"
      );
    }

    const metrics = el("div", null, { class: "mcp-cache-metrics" });
    const addMetric = (label, value) => {
      const box = el("div", null, { class: "mcp-diagnostic-item" });
      box.append(el("span", label, { class: "mcp-diagnostic-label" }), el("strong", value));
      metrics.append(box);
    };
    addMetric("总缓存条数", fmt(data.total_entries ?? 0));
    addMetric("涉及平台数", fmt(Object.keys(data.by_dataset || {}).length));
    addMetric("最新数据月份", data.latest_data_through || "—");
    addMetric("最近更新时间", timestamp(data.latest_updated_at));
    if (typeof data.hit_count === "number") {
      addMetric("累计命中次数", fmt(data.hit_count));
    }
    cacheSummary.append(metrics);

    const dsEntries = Object.entries(data.by_dataset || {});
    const opEntries = Object.entries(data.by_operation || {});
    if (dsEntries.length || opEntries.length) {
      const breakdown = el("div", null, { class: "mcp-cache-breakdown" });
      for (const [ds, cnt] of dsEntries) {
        breakdown.append(el("span", `平台 ${platform(ds)}: ${cnt}`, { class: "badge-pill info" }));
      }
      for (const [op, cnt] of opEntries) {
        breakdown.append(el("span", `操作 ${op}: ${cnt}`, { class: "badge-pill ok" }));
      }
      cacheSummary.append(breakdown);
    }

    const items = Array.isArray(data.items) ? data.items : [];
    if (!items.length) {
      cacheSummary.append(emptyNotice("暂无本地查询缓存记录。"));
      return;
    }
    const rows = items.map(item => [
      `${platform(item.dataset)} (${item.dataset})`,
      item.operation,
      item.data_through,
      timestamp(item.updated_at),
    ]);
    cacheSummary.append(table(["平台", "操作", "数据截至", "更新时间"], rows, { numericCols: [2, 3] }));
  }

  async function loadCacheSummary() {
    if (!cacheSummary) return;
    try {
      const data = await api(`${BASE}/cache`);
      renderCacheSummary(data);
      status(cacheStatus, isAdmin() ? "" : "当前为普通成员只读视图，清理缓存需管理员权限。");
    } catch (error) {
      status(cacheStatus, error.message, true);
    }
  }

  function renderAliases(items) {
    if (!aliasList) return;
    aliasList.replaceChildren();
    if (!items.length) {
      aliasList.append(emptyNotice("暂无匹配的类目同义词别名。"));
      return;
    }
    const admin = isAdmin();
    const rows = items.map(item => {
      const confirmBadge = el("span", item.confirmed ? "已确认" : "待确认", {
        class: `badge-pill ${item.confirmed ? "ok" : "warn"}`,
      });
      const delButton = button("删除", () => {
        if (!window.confirm(`删除类目别名“${item.user_term} → ${item.canonical_value}”？`)) return;
        void busy(aliasStatus, delButton, async () => {
          await api(`${BASE}/aliases/${item.id}`, "DELETE");
          await loadAliases();
          return "已删除类目别名";
        });
      }, "ghost-button mcp-delete-button");
      if (!admin) {
        delButton.disabled = true;
        delButton.title = "仅管理员可删除别名";
      }
      return [
        `${platform(item.platform)} (${item.platform})`,
        item.user_term,
        item.field,
        item.canonical_value,
        confirmBadge,
        timestamp(item.created_at),
        delButton,
      ];
    });
    aliasList.append(table(["平台", "用户词", "字段", "标准类目", "状态", "创建时间", "操作"], rows, { numericCols: [5] }));
  }

  async function loadAliases() {
    if (!aliasList) return;
    const params = new URLSearchParams();
    const plat = aliasPlatform?.value?.trim();
    const q = aliasSearch?.value?.trim();
    if (plat) params.set("platform", plat);
    if (q) params.set("q", q);
    const query = params.toString() ? `?${params.toString()}` : "";
    try {
      const items = await api(`${BASE}/aliases${query}`);
      renderAliases(items);
      status(aliasStatus, isAdmin() ? "" : "当前为普通成员只读视图，删除别名需管理员权限。");
    } catch (error) {
      status(aliasStatus, error.message, true);
    }
  }

  async function loadAll() {
    await loadConnectionsOnly();
    await Promise.allSettled([loadCacheSummary(), loadAliases()]);
  }

  async function refreshConnections() {
    await loadConnectionsOnly();
    onConnectionsChanged();
  }

  function testMessage(result) {
    const missing = result.missing_mappings || [];
    return `已连接，发现 ${result.tools.length} 个工具。${missing.length ? `未找到映射工具：${missing.join("、")}` : ""}`;
  }

  function updateTool() {
    const tool = catalog.find(item => item.name === toolsForm.elements.tool.value);
    $("#mcp-tool-description").textContent = tool?.description || "";
    $("#mcp-tool-schema").textContent = JSON.stringify(tool?.inputSchema || {}, null, 2);
    toolsForm.elements.arguments.value = "{}";
    toolOutput.hidden = true;
    lastResult = null;
    status(toolsForm);
  }

  function showTools(result, source) {
    inspecting = source;
    catalog = result.tools;
    $("#mcp-tools-title").textContent = `${source.name} · 工具`;
    $("#mcp-tools-status").textContent = testMessage(result);
    options(toolsForm.elements.tool, catalog.map(tool => [tool.name, tool.name]));
    toolsForm.hidden = !source.enabled || !catalog.length;
    toolsPanel.hidden = false;
    updateTool();
  }

  editor.elements.transport.addEventListener("change", syncTransportFields);
  add.addEventListener("click", () => openEditor(null));
  $("#mcp-close-editor").addEventListener("click", closeEditor);
  $("#mcp-close-tools").addEventListener("click", () => {
    ++testRequest;
    toolsPanel.hidden = true;
  });
  search.addEventListener("input", renderConnections);
  submit(editor, async () => {
    const id = editing?.id;
    await api(id ? `${BASE}/${id}` : BASE, id ? "PUT" : "POST", editorData());
    closeEditor();
    await refreshConnections();
    status(listStatus, "已保存连接");
  });

  draftTest.addEventListener("click", () => {
    if (!editor.reportValidity()) return;
    void busy(editor, draftTest, async () => {
      const suffix = editing ? `?connection_id=${editing.id}` : "";
      const payload = editorData();
      try {
        const result = await api(`${BASE}/test${suffix}`, "POST", payload);
        renderDiagnostic(payload.name || "草稿连接", { ok: true, result });
        const names = result.tools.slice(0, 8).map(item => item.name);
        return [testMessage(result), names.join("、")].filter(Boolean).join(" ");
      } catch (error) {
        renderDiagnostic(payload.name || "草稿连接", { ok: false, error });
        throw error;
      }
    });
  });

  toolsForm.elements.tool.addEventListener("change", updateTool);
  submit(toolsForm, async () => {
    if (!inspecting?.enabled) return;
    const source = inspecting;
    const tool = toolsForm.elements.tool.value;
    const args = jsonObject(toolsForm.elements.arguments.value.trim(), "调用参数");
    const result = await api(`${BASE}/${source.id}/tools/call`, "POST", { tool, arguments: args });
    if (inspecting !== source || toolsForm.elements.tool.value !== tool) return;
    $("#mcp-result-json").textContent = JSON.stringify(result, null, 2);
    toolOutput.hidden = false;
    referenceButton.hidden = Boolean(result.isError);
    lastResult = result.isError ? null : { source: source.name, tool, data: result.structuredContent ?? result.content };
    return result.isError ? "工具返回错误，详见响应。" : "已取得工具结果";
  });
  referenceButton.addEventListener("click", () => {
    if (lastResult) onReference(lastResult);
  });

  cacheRefresh?.addEventListener("click", () => {
    void busy(cacheStatus, cacheRefresh, async () => {
      await loadCacheSummary();
      return "已刷新缓存统计";
    });
  });

  cacheClear?.addEventListener("click", () => {
    if (!isAdmin()) return;
    const selectedDataset = cacheDataset?.value?.trim() || "";
    const targetText = selectedDataset ? `平台 ${platform(selectedDataset)} (${selectedDataset}) 的` : "全部";
    if (!window.confirm(`确认清理${targetText}本地查询缓存？清理后下次查询将重新调用数据源。`)) return;
    void busy(cacheStatus, cacheClear, async () => {
      const query = selectedDataset ? `?dataset=${encodeURIComponent(selectedDataset)}` : "";
      const res = await api(`${BASE}/cache${query}`, "DELETE");
      await loadCacheSummary();
      return `已清理 ${res.deleted ?? 0} 条缓存`;
    });
  });

  aliasPlatform?.addEventListener("change", () => {
    void loadAliases();
  });

  aliasSearch?.addEventListener("input", () => {
    clearTimeout(aliasSearchTimer);
    aliasSearchTimer = setTimeout(() => {
      void loadAliases();
    }, 220);
  });

  syncTransportFields();
  return loadAll;
}
