import { $, api, busy, button, el, empty, jsonObject, options, status, submit } from "./ui.js";

const BASE = "/api/settings/mcp";

export function mountMcp(onConnectionsChanged, onReference) {
  const list = $("#mcp-server-list");
  const listStatus = $("#mcp-list-status");
  const search = $("#mcp-search");
  const editor = $("#mcp-form");
  const add = $("#mcp-add-server");
  const toolsPanel = $("#mcp-tools");
  const toolsForm = $("#mcp-tool-form");
  const toolOutput = $("#mcp-tool-result");
  const referenceButton = $("#mcp-reference-tool-result");
  let connections = [];
  let editing = null;
  let inspecting = null;
  let catalog = [];
  let lastResult = null;
  let testRequest = 0;

  function openEditor(source) {
    editing = source;
    editor.reset();
    editor.hidden = false;
    $("#mcp-editor-title").textContent = source ? "编辑服务器" : "添加服务器";
    if (source) {
      for (const name of ["name", "transport", "endpoint", "priority"]) {
        editor.elements[name].value = source[name] ?? editor.elements[name].value;
      }
      editor.elements.enabled.checked = source.enabled;
      if (Object.keys(source.capabilities || {}).length) {
        editor.elements.capabilities.value = JSON.stringify(source.capabilities, null, 2);
      }
    }
    editor.elements.api_key.placeholder = source?.has_api_key ? "已保存，留空保留" : "服务签发的密钥，支持 Bearer 前缀";
    editor.elements.headers.placeholder = source?.has_headers ? "已保存，留空保留" : '{"X-API-Key":"..."}';
    status(editor);
    editor.elements.name.focus();
  }

  function closeEditor() {
    editor.hidden = true;
    editor.reset();
    editing = null;
  }

  function editorData() {
    const controls = editor.elements;
    const body = {
      name: controls.name.value.trim(), endpoint: controls.endpoint.value.trim(),
      transport: controls.transport.value, enabled: controls.enabled.checked,
      priority: Number(controls.priority.value),
      capabilities: jsonObject(controls.capabilities.value.trim(), "能力映射"),
    };
    if (controls.clear_credentials.checked || controls.api_key.value.trim()) body.api_key = controls.api_key.value.trim();
    if (controls.clear_credentials.checked || controls.headers.value.trim()) {
      body.headers = jsonObject(controls.headers.value.trim(), "请求头");
    }
    return body;
  }

  function renderConnections() {
    const term = search.value.trim().toLowerCase();
    const shown = connections.filter(item => `${item.name} ${item.endpoint}`.toLowerCase().includes(term));
    list.replaceChildren(...shown.map(item => {
      const card = el("article", null, { class: "mcp-server-card" });
      const identity = el("div", null, { class: "mcp-server-identity" });
      const meta = [item.transport === "sse" ? "SSE" : "Streamable HTTP", item.enabled ? "已启用" : "已停用",
        `优先级 ${item.priority ?? 10}`];
      identity.append(el("strong", item.name), el("small", item.endpoint, { title: item.endpoint }), el("small", meta.join(" · ")));
      const actions = el("div", null, { class: "mcp-server-actions" });
      const view = button("测试 / 工具", () => void busy(listStatus, view, async () => {
        const request = ++testRequest;
        const result = await api(`${BASE}/${item.id}/test`, "POST");
        if (request === testRequest) showTools(result, item);
      }));
      const edit = button("编辑", () => openEditor(item));
      const toggle = button(item.enabled ? "停用" : "启用", () => void busy(listStatus, toggle, async () => {
        const { name, endpoint, transport, enabled } = item;
        await api(`${BASE}/${item.id}`, "PUT", { name, endpoint, transport, enabled: !enabled });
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
      actions.append(view, edit, toggle, remove);
      card.append(identity, actions);
      return card;
    }));
    if (!shown.length) list.append(empty(connections.length ? "没有匹配的服务器。" : "还没有保存 MCP 服务器。"));
  }

  async function loadConnections() {
    connections = await api(BASE);
    renderConnections();
    if (inspecting) {
      inspecting = connections.find(item => item.id === inspecting.id) || null;
      toolsForm.hidden = !inspecting?.enabled || !catalog.length;
    }
  }

  async function refreshConnections() {
    await loadConnections();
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
  const draftTest = $("#mcp-test-draft");
  draftTest.addEventListener("click", () => {
    if (!editor.reportValidity()) return;
    void busy(editor, draftTest, async () => {
      const suffix = editing ? `?connection_id=${editing.id}` : "";
      const result = await api(`${BASE}/test${suffix}`, "POST", editorData());
      const names = result.tools.slice(0, 8).map(item => item.name);
      return [testMessage(result), names.join("、")].filter(Boolean).join(" ");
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

  return loadConnections;
}
