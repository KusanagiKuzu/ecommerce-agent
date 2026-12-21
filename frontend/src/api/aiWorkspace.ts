import { apiFetch, downloadWithAuth, getToken } from "./client";
import type { SkillTrace } from "./skills";

export interface ChatSession {
  conversation_id: string;
  title: string;
  updated_at?: string;
  message_count?: number;
}

export interface ChatMessage {
  trace?: TraceEvent[];
  skill?: SkillTrace;
  id?: number;
  role: "user" | "assistant" | "system";
  content: string;
  created_at?: string;
}

export type TraceEvent = {
  type: "model_start" | "model_end" | "tool_start" | "tool_end";
  call_id?: string;
  model?: string;
  stage?: string;
  tool?: string;
  elapsed_ms?: number;
  status?: "success" | "error" | "cancelled";
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
};

// SSE 工具事件还可能携带业务参数和原始结果。只保留展示过程所需的字段。
function traceEvent(value: unknown): TraceEvent | undefined {
  if (!value || typeof value !== "object") return;
  const row = value as Record<string, unknown>;
  const { type, status } = row;
  if (type !== "model_start" && type !== "model_end" && type !== "tool_start" && type !== "tool_end") return;
  const event: TraceEvent = { type };
  if (status === "success" || status === "error" || status === "cancelled") event.status = status;
  for (const key of ["call_id", "model", "stage", "tool"] as const) {
    if (typeof row[key] === "string") event[key] = row[key];
  }
  for (const key of ["elapsed_ms", "prompt_tokens", "completion_tokens", "total_tokens"] as const) {
    if (typeof row[key] === "number" && row[key] >= 0) event[key] = row[key];
  }
  return event;
}

export function parseTrace(value: unknown) {
  return Array.isArray(value) ? value.map(traceEvent).filter((e): e is TraceEvent => !!e) : undefined;
}

export interface CopyQualityDimension {
  key: string;
  label: string;
  score: number;
}

export interface CopyQualityScoreObject {
  overall_score?: number;
  total_score?: number;
  grade?: string;
  banned_hits?: string[];
  dimensions?: CopyQualityDimension[];
  suggestions?: string[];
}

export interface CopyKeywordCoverage {
  coverage_rate?: number;
  matched_count?: number;
  total_count?: number;
}

export interface CopyDraftResult {
  id?: number;
  platform?: string;
  keywords?: string;
  product?: string;
  title?: string;
  bullets?: string[] | string;
  description?: string;
  search_terms?: string[] | string;
  quality_score?: number | CopyQualityScoreObject;
  keyword_coverage?: CopyKeywordCoverage;
  score?: number;
  issues?: string[];
  suggestions?: string[];
  created_at?: string;
  [key: string]: unknown;
}

export interface ResearchListItem {
  id: number;
  topic: string;
  has_report: boolean;
  has_market_report?: boolean;
  has_dev_report?: boolean;
  report_updated_at?: string | null;
  created_at?: string | null;
}

export interface ResearchReportDistribution {
  group: string;
  label: string;
  count: number;
  sample: number;
  share: number;
  refs: string[];
}

export interface ResearchSavedReport {
  report: string;
  distribution?: ResearchReportDistribution[];
  updated_at?: string | null;
}

export interface ResearchSourceAck {
  id: number;
  cached?: boolean;
  state?: string | null;
  has_task?: boolean;
  can_approve?: boolean;
  error?: { code?: string; message?: string; upper_bound_credits?: number } | null;
  completion?: { kind?: string } | null;
  result?: Record<string, unknown>;
}

export interface ResearchSourceQueryPayload {
  kind: "categories" | "monthly" | "ranking" | "social" | "detail" | "reviews";
  platform: "tmall" | "taobao" | "jd" | "douyin" | "xhs";
  keyword: string;
  field?: "category_l1" | "category_l2" | "category_l3";
  scope?: string;
  product_id?: string;
  start?: string;
  end?: string;
  page?: number;
  include_details?: boolean;
}

export interface ResearchMcpSourcePayload {
  connection_id: number;
  tool: string;
  arguments: Record<string, unknown>;
}

export interface ResearchDetail {
  id: number;
  topic: string;
  kind: "market" | "consumer";
  report: ResearchSavedReport | null;
  market_report?: ResearchSavedReport | null;
  dev_report?: ResearchSavedReport | null;
  sources: Array<Record<string, unknown>>;
  tasks: Array<{
    id: number;
    kind: string;
    platform: string;
    request?: Record<string, unknown>;
    state?: string | null;
    can_approve: boolean;
    has_task: boolean;
    task_ref?: string | null;
    has_result: boolean;
  }>;
}

export interface RagHealth {
  status: string;
  mode: string;
  document_count: number;
  chunk_count: number;
}

export interface RagDocument {
  id: number;
  filename?: string;
  title?: string;
  file_type?: string;
  chunk_count?: number;
  created_at?: string;
}

export interface RagSourceItem {
  ref?: string;
  source: string;
  chunk_index: number;
  file_type?: string;
  score: number;
  snippet: string;
}

export interface RagChatResponse {
  answer: string;
  sources: RagSourceItem[];
  mode: string;
}

export const aiWorkspaceApi = {
  // Chat Assistant
  listSessions: async (): Promise<ChatSession[]> => {
    const res = await apiFetch<Array<Record<string, unknown>> | { sessions: Array<Record<string, unknown>> }>("/chat/sessions");
    const raw = Array.isArray(res) ? res : res?.sessions ?? [];
    return raw.map((item) => ({
      conversation_id: String(item.id ?? item.conversation_id ?? ""),
      title: String(item.title ?? "未命名会话"),
      updated_at: item.updated_at ? String(item.updated_at) : undefined,
      message_count: typeof item.message_count === "number" ? item.message_count : undefined,
    }));
  },
  searchSessions: async (q: string): Promise<ChatSession[]> => {
    const res = await apiFetch<Array<Record<string, unknown>> | { sessions: Array<Record<string, unknown>> }>(
      `/chat/sessions/search?q=${encodeURIComponent(q)}`,
    );
    const raw = Array.isArray(res) ? res : res?.sessions ?? [];
    return raw.map((item) => ({
      conversation_id: String(item.id ?? item.conversation_id ?? ""),
      title: String(item.title ?? "未命名会话"),
      updated_at: item.updated_at ? String(item.updated_at) : undefined,
      message_count: typeof item.message_count === "number" ? item.message_count : undefined,
    }));
  },
  getHistory: async (conversationId: string): Promise<ChatMessage[]> => {
    const res = await apiFetch<Array<Record<string, unknown>> | { messages: Array<Record<string, unknown>> }>(
      `/chat/history?conversation_id=${encodeURIComponent(conversationId)}`,
    );
    const raw = Array.isArray(res) ? res : res?.messages ?? [];
    return raw.map((m) => ({
      id: typeof m.id === "number" ? m.id : undefined,
      role: (m.role === "user" || m.role === "assistant" || m.role === "system" ? m.role : "assistant") as ChatMessage["role"],
      content: String(m.content ?? m.answer ?? m.text ?? ""),
      skill: m.skill as SkillTrace | undefined,
      trace: parseTrace(m.trace),
      created_at: m.created_at ? String(m.created_at) : undefined,
    }));
  },
  sendChat: (payload: {
    message: string;
    conversation_id?: string | null;
    materials?: string;
    report_date?: string | null;
    watch_id?: number | null;
  }) =>
    apiFetch<{
      conversation_id: string;
      answer?: string;
      reply?: string;
      message?: string;
      content?: string;
    }>("/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteSession: (conversationId: string) =>
    apiFetch<void>(`/chat/sessions/${encodeURIComponent(conversationId)}`, {
      method: "DELETE",
    }),
  renameSession: (conversationId: string, title: string) =>
    apiFetch<ChatSession>(`/chat/sessions/${encodeURIComponent(conversationId)}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  stopSession: (conversationId: string) =>
    apiFetch<{ ok: boolean; stopped: boolean }>(
      `/chat/sessions/${encodeURIComponent(conversationId)}/stop`,
      { method: "POST" },
    ),
  truncateSession: (conversationId: string, messageId: number, inclusive = true) =>
    apiFetch<Record<string, unknown>>(
      `/chat/sessions/${encodeURIComponent(conversationId)}/truncate`,
      {
        method: "POST",
        body: JSON.stringify({ message_id: messageId, inclusive }),
      },
    ),
  withdrawMessage: (messageId: number) =>
    apiFetch<Record<string, unknown>>(`/chat/messages/${messageId}`, {
      method: "DELETE",
    }),
  streamChat: async (
    payload: {
      skill_mode?: "manual" | "auto" | "off";
      skill_id?: string;
      message: string;
      conversation_id?: string | null;
      materials?: string;
      report_date?: string | null;
      watch_id?: number | null;
    },
    handlers: {
      onMeta?: (convId: string) => void;
      onSkill?: (skill: SkillTrace) => void;
      onStatus?: (text: string) => void;
      onTrace?: (event: TraceEvent) => void;
      onToken?: (delta: string) => void;
      onResult?: (data: Record<string, unknown>) => void;
      onStopped?: () => void;
      onError?: (message: string) => void;
      onDone?: () => void;
    },
    signal?: AbortSignal,
  ) => {
    const token = getToken();
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    };
    if (token) headers.Authorization = `Bearer ${token}`;

    const res = await fetch("/chat", {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal,
    });

    if (!res.ok) {
      const data = await res.json().catch(() => null);
      const detail =
        typeof data?.detail === "string" ? data.detail : `请求失败 (${res.status})`;
      throw new Error(detail);
    }

    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("text/event-stream") || !res.body) {
      const json = (await res.json()) as Record<string, unknown>;
      if (typeof json.conversation_id === "string") {
        handlers.onMeta?.(json.conversation_id);
      }
      const answer = String(json.answer ?? json.reply ?? json.content ?? "");
      if (answer) handlers.onToken?.(answer);
      handlers.onResult?.(json);
      handlers.onDone?.();
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchBlock = (block: string) => {
      if (signal?.aborted) return;
      let eventType = "message";
      const dataLines: string[] = [];
      for (const rawLine of block.split(/\r?\n/)) {
        if (rawLine.startsWith("event:")) {
          eventType = rawLine.slice(6).trim();
        } else if (rawLine.startsWith("data:")) {
          dataLines.push(rawLine.slice(5).trimStart());
        }
      }
      if (!dataLines.length) return;
      let parsed: Record<string, unknown> = {};
      try {
        parsed = JSON.parse(dataLines.join("\n"));
      } catch {
        return;
      }
      const kind = String(parsed.type ?? eventType);
      if (typeof parsed.conversation_id === "string") {
        handlers.onMeta?.(parsed.conversation_id);
      }
      const trace = traceEvent({ ...parsed, type: kind });
      if (trace) {
        handlers.onTrace?.(trace);
      } else if (kind === "skill" && parsed.skill) {
        handlers.onSkill?.(parsed.skill as SkillTrace);
      } else if (kind === "token" && typeof parsed.content === "string") {
        handlers.onToken?.(parsed.content);
      } else if (kind === "result") {
        handlers.onResult?.(parsed);
      } else if (kind === "stopped") {
        handlers.onStopped?.();
      } else if (kind === "error") {
        handlers.onError?.(String(parsed.content ?? parsed.message ?? "生成出错"));
      } else if (kind === "done") {
        handlers.onDone?.();
      } else if (typeof parsed.content === "string" || typeof parsed.message === "string") {
        handlers.onStatus?.(String(parsed.content ?? parsed.message));
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        if (part.trim()) dispatchBlock(part);
      }
    }
    if (buffer.trim()) dispatchBlock(buffer);
    handlers.onDone?.();
  },
  exportSessionMarkdown: (conversationId: string) =>
    downloadWithAuth(
      `/chat/sessions/${encodeURIComponent(conversationId)}/export`,
      `chat-${conversationId.slice(0, 8)}.md`,
    ),

  // Copy / Listing Optimizer
  generateCopy: (payload: {
    product: string;
    keywords: string;
    platform: string;
  }) =>
    apiFetch<CopyDraftResult>("/api/copy", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listCopyHistory: () => apiFetch<CopyDraftResult[]>("/api/copy/history"),
  deleteCopyHistory: (draftId: number) =>
    apiFetch<void>(`/api/copy/history/${draftId}`, { method: "DELETE" }),

  // Research Workbench (unified data acquisition + dual reports: market & consumer)
  listResearch: (kind?: "market" | "consumer" | "all") =>
    apiFetch<ResearchListItem[]>(kind && kind !== "all" ? `/api/research?kind=${kind}` : "/api/research"),
  createResearch: (payload: { topic: string; kind?: "market" | "consumer" }) =>
    apiFetch<ResearchDetail>("/api/research", {
      method: "POST",
      body: JSON.stringify({ kind: "market", ...payload }),
    }),
  getResearch: (id: number) => apiFetch<ResearchDetail>(`/api/research/${id}`),
  deleteResearch: (id: number) =>
    apiFetch<void>(`/api/research/${id}`, { method: "DELETE" }),
  generateResearchReport: (id: number, reportType: "market" | "consumer" = "market") =>
    apiFetch<{
      report_type?: "market" | "consumer";
      report: string;
      distribution?: ResearchReportDistribution[];
      updated_at?: string | null;
    }>(`/api/research/${id}/report`, {
      method: "POST",
      body: JSON.stringify({ report_type: reportType }),
    }),
  queryResearchSource: (researchId: number, payload: ResearchSourceQueryPayload) =>
    apiFetch<ResearchSourceAck>(`/api/research/${researchId}/sources`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  queryResearchMcpSource: (researchId: number, payload: ResearchMcpSourcePayload) =>
    apiFetch<{ id: number }>(`/api/research/${researchId}/sources/mcp`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteResearchSource: (researchId: number, evidenceId: number) =>
    apiFetch<void>(`/api/research/${researchId}/sources/${evidenceId}`, {
      method: "DELETE",
    }),
  approveResearchSource: (researchId: number, evidenceId: number) =>
    apiFetch<ResearchSourceAck>(
      `/api/research/${researchId}/sources/${evidenceId}/approve`,
      { method: "POST" },
    ),
  refreshResearchSource: (researchId: number, evidenceId: number) =>
    apiFetch<ResearchSourceAck>(
      `/api/research/${researchId}/sources/${evidenceId}/refresh`,
      { method: "POST" },
    ),

  // Knowledge Base (RAG)
  getRagHealth: () => apiFetch<RagHealth>("/api/rag/health"),
  listRagDocuments: () => apiFetch<RagDocument[]>("/api/rag/documents"),
  deleteRagDocument: (docId: number) =>
    apiFetch<{ deleted: boolean }>(`/api/rag/documents/${docId}`, {
      method: "DELETE",
    }),
  uploadRagDocument: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<Record<string, unknown>>("/api/rag/upload", {
      method: "POST",
      body: form,
    });
  },
  importWechatArticle: (url: string) =>
    apiFetch<Record<string, unknown>>("/api/rag/import-wechat", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  searchRag: (q: string) =>
    apiFetch<RagSourceItem[]>(`/api/rag/search?q=${encodeURIComponent(q)}`),
  chatRag: (question: string) =>
    apiFetch<RagChatResponse>("/api/rag/chat", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
};
