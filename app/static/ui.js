export const $ = (selector, parent = document) => parent.querySelector(selector);
export const $$ = (selector, parent = document) => [...parent.querySelectorAll(selector)];

export function el(tag, value, attributes = {}) {
  const element = document.createElement(tag);
  if (value != null) element.textContent = value;
  for (const [key, val] of Object.entries(attributes)) element.setAttribute(key, val);
  return element;
}

function authHeader() {
  const token = localStorage.getItem("access_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function handleUnauthorized(path, statusCode) {
  if (statusCode === 401 && !String(path).startsWith("/api/auth/login")) {
    for (const key of ["access_token", "username", "display_name", "role"]) {
      localStorage.removeItem(key);
    }
    if (window.location.pathname !== "/login") {
      const target = window.location.pathname + window.location.search + window.location.hash;
      window.location.replace(`/login?redirect=${encodeURIComponent(target || "/")}`);
    }
  }
}

export async function api(path, method = "GET", data) {
  const options = {
    method,
    headers: { Accept: "application/json", ...authHeader() },
  };
  if (data instanceof FormData) options.body = data;
  else if (data !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    handleUnauthorized(path, response.status);
    const detail = body?.detail;
    const message = Array.isArray(detail) ? detail.map(item => item.msg).join("；")
      : typeof detail === "string" ? detail : `请求失败（${response.status}）`;
    throw Object.assign(new Error(message), {
      status: response.status,
      detail,
      diagnostic: body?.diagnostic ?? null,
      body,
    });
  }
  return body;
}

function createAbortError(message = "已停止生成") {
  const error = new Error(message);
  error.name = "AbortError";
  return error;
}

async function consumeSseResponse(response, onEvent, signal) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result;
  let stoppedEvent;
  let doneEvent;
  try {
    while (true) {
      if (signal?.aborted) throw createAbortError();
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop();
      for (const frame of frames) {
        const dataLine = frame.split("\n").find(line => line.startsWith("data:"));
        if (!dataLine) continue;
        const event = JSON.parse(dataLine.slice(5).trim());
        if (event.type === "error") throw new Error(event.content);
        if (event.type === "result") result = event;
        if (event.type === "stopped") stoppedEvent = event;
        if (event.type === "done") doneEvent = event;
        if (onEvent) onEvent(event);
      }
    }
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    if (signal?.aborted) throw createAbortError();
    throw error;
  } finally {
    await reader.cancel().catch(() => {});
  }
  if (signal?.aborted) throw createAbortError();
  if (result) return result;
  if (stoppedEvent || doneEvent?.stopped) {
    return { ...(stoppedEvent || doneEvent), stopped: true };
  }
  if (doneEvent?.already_completed) return doneEvent;
  throw new Error("连接已结束，Agent 未返回完整的答复。");
}

export async function chatRequest(data, onEvent, options = {}) {
  const { signal } = options || {};
  const fetchOptions = {
    method: "POST",
    headers: {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
      ...authHeader(),
    },
    body: JSON.stringify(data),
  };
  if (signal) fetchOptions.signal = signal;

  const response = await fetch("/chat", fetchOptions);
  if (!response.ok || !response.headers.get("Content-Type")?.includes("text/event-stream")) {
    handleUnauthorized("/chat", response.status);
    const body = await response.json().catch(() => null);
    if (response.ok && body?.conversation_id) return body;
    throw new Error(typeof body?.detail === "string" ? body.detail : `聊天请求失败（${response.status}）`);
  }
  return consumeSseResponse(response, onEvent, signal);
}

export async function streamChatSession(conversationId, onEvent, options = {}) {
  const { signal } = options || {};
  const path = `/chat/sessions/${encodeURIComponent(conversationId)}/stream`;
  const fetchOptions = {
    method: "GET",
    headers: {
      Accept: "text/event-stream",
      ...authHeader(),
    },
  };
  if (signal) fetchOptions.signal = signal;

  const response = await fetch(path, fetchOptions);
  if (!response.ok || !response.headers.get("Content-Type")?.includes("text/event-stream")) {
    handleUnauthorized(path, response.status);
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `续流连接失败（${response.status}）`);
  }
  return consumeSseResponse(response, onEvent, signal);
}

export const fields = form => Object.fromEntries(new FormData(form));
export function jsonObject(text, name) {
  let value;
  try {
    value = JSON.parse(text || "{}");
  } catch {
    throw new Error(`${name}不是有效的 JSON`);
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`${name}必须填写 JSON 对象`);
  }
  return value;
}

export const fmt = value => value == null ? "—" : Number(value).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
export const pct = value => value == null ? "—" : `${fmt(Number(value) * 100)}%`;
export const empty = message => el("p", message, { class: "hint" });

function escapeHtml(raw) {
  return String(raw ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderInlineMarkdown(raw) {
  const codeSpans = [];
  let text = escapeHtml(raw).replace(/`([^`\n]+)`/g, (_, code) => {
    const idx = codeSpans.push(`<code>${code}</code>`) - 1;
    return `\u0000CODE${idx}\u0000`;
  });
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  text = text.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^\w*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
  return text.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeSpans[Number(idx)]);
}

function splitTableRow(line) {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map(cell => cell.trim());
}

function isTableDivider(line) {
  const trimmed = line.trim();
  if (!trimmed.includes("|") || !trimmed.includes("-")) return false;
  return /^\|?[\s:|-]+\|?$/.test(trimmed) && splitTableRow(trimmed).every(cell => /^:?-{2,}:?$/.test(cell));
}

export function markdownToHtml(source) {
  const lines = String(source ?? "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) {
      i++;
      continue;
    }

    if (trimmed.startsWith("```")) {
      const codeLines = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      blocks.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
      continue;
    }

    if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
      blocks.push("<hr />");
      i++;
      continue;
    }

    const heading = trimmed.match(/^(#{1,6})\s+(.+?)\s*#*$/);
    if (heading) {
      const level = heading[1].length;
      blocks.push(`<h${level}>${renderInlineMarkdown(heading[2])}</h${level}>`);
      i++;
      continue;
    }

    if (trimmed.includes("|") && i + 1 < lines.length && isTableDivider(lines[i + 1])) {
      const headers = splitTableRow(trimmed);
      const alignments = splitTableRow(lines[i + 1]).map(cell => {
        if (cell.startsWith(":") && cell.endsWith(":")) return "center";
        if (cell.endsWith(":")) return "right";
        return "left";
      });
      i += 2;
      const bodyRows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        bodyRows.push(splitTableRow(lines[i]));
        i++;
      }
      const thHtml = headers
        .map((cell, idx) => `<th style="text-align:${alignments[idx] || "left"}">${renderInlineMarkdown(cell)}</th>`)
        .join("");
      const trHtml = bodyRows
        .map(row => `<tr>${headers.map((_, idx) => `<td style="text-align:${alignments[idx] || "left"}">${renderInlineMarkdown(row[idx] ?? "")}</td>`).join("")}</tr>`)
        .join("");
      blocks.push(`<div class="chat-table-scroll"><table><thead><tr>${thHtml}</tr></thead><tbody>${trHtml}</tbody></table></div>`);
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      blocks.push(`<blockquote>${markdownToHtml(quoteLines.join("\n"))}</blockquote>`);
      continue;
    }

    if (/^[-*•]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
        items.push(`<li>${renderInlineMarkdown(lines[i].trim().replace(/^[-*•]\s+/, ""))}</li>`);
        i++;
      }
      blocks.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) {
        items.push(`<li>${renderInlineMarkdown(lines[i].trim().replace(/^\d+[.)]\s+/, ""))}</li>`);
        i++;
      }
      blocks.push(`<ol>${items.join("")}</ol>`);
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length
      && lines[i].trim()
      && !lines[i].trim().startsWith("```")
      && !/^(#{1,6})\s+/.test(lines[i].trim())
      && !/^(?:---+|\*\*\*+|___+)$/.test(lines[i].trim())
      && !lines[i].trim().startsWith(">")
      && !/^[-*•]\s+/.test(lines[i].trim())
      && !/^\d+[.)]\s+/.test(lines[i].trim())
      && !(lines[i].includes("|") && i + 1 < lines.length && isTableDivider(lines[i + 1]))
    ) {
      paraLines.push(renderInlineMarkdown(lines[i].trim()));
      i++;
    }
    blocks.push(`<p>${paraLines.join("<br />")}</p>`);
  }
  return blocks.join("");
}

export function renderMarkdown(text, className = "chat-markdown") {
  const box = el("div", null, { class: className });
  box.innerHTML = markdownToHtml(text);
  return box;
}

export const output = text => renderMarkdown(text, "output chat-markdown");
export const platform = key => ({ tmall: "天猫", jd: "京东", douyin: "抖音", xhs: "小红书", taobao: "淘宝" })[key] || key;

export function status(region, message = "", error = false) {
  const target = region?.matches(".status") ? region : region?.querySelector(".status");
  if (target) {
    target.textContent = message;
    target.toggleAttribute("data-error", error);
    target.setAttribute("role", "status");
  }
}

export async function busy(region, buttonNode, action) {
  if (buttonNode?.disabled) return;
  if (buttonNode) buttonNode.disabled = true;
  status(region, "处理中…");
  try {
    status(region, (await action()) || "");
  } catch (error) {
    status(region, error.message, true);
  } finally {
    if (buttonNode) buttonNode.disabled = false;
  }
}

export function submit(form, action) {
  form.addEventListener("submit", event => {
    event.preventDefault();
    const trigger = event.submitter || $("button:not([type]), button[type='submit'], input[type='submit']", form);
    void busy(form, trigger, () => action(form));
  });
}

export function button(label, action, type = "ghost-button") {
  const node = el("button", label, { type: "button", class: type });
  node.addEventListener("click", action);
  return node;
}

export function table(columns, rows, { numericCols = [] } = {}) {
  const numericSet = new Set(numericCols);
  const wrap = el("div", null, { class: "table-wrap" });
  const grid = el("table");
  const head = el("tr");
  columns.forEach((column, idx) => {
    const th = el("th", column, { scope: "col" });
    if (numericSet.has(idx)) th.classList.add("num-cell");
    head.append(th);
  });
  const thead = el("thead");
  thead.append(head);
  const tbody = el("tbody");
  for (const row of rows) {
    const tr = el("tr");
    row.forEach((value, idx) => {
      const cell = el("td");
      if (numericSet.has(idx)) cell.classList.add("num-cell");
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? "—";
      tr.append(cell);
    });
    tbody.append(tr);
  }
  grid.append(thead, tbody);
  wrap.append(grid);
  return wrap;
}

export function options(select, values, first) {
  const current = select.value;
  select.replaceChildren(...(first ? [new Option(first, "")] : []),
    ...values.map(([key, label]) => new Option(label, key)));
  if ([...select.options].some(item => item.value === current)) select.value = current;
}

export function download(name, content, mime = "text/plain;charset=utf-8") {
  const href = URL.createObjectURL(new Blob([content], { type: mime }));
  const link = el("a", null, { href, download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}

export function timestamp(value) {
  if (!value) return "—";
  const normalized = typeof value === "string" && !value.endsWith("Z") && !/[+-]\d{2}:?\d{2}$/.test(value)
    ? `${value}Z` : value;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}
