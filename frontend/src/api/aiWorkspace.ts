import { apiFetch, downloadWithAuth } from "./client";

export interface ChatSession {
  conversation_id: string;
  title: string;
  updated_at?: string;
  message_count?: number;
}

export interface ChatMessage {
  id?: number;
  role: "user" | "assistant" | "system";
  content: string;
  created_at?: string;
}

export interface CopyDraftResult {
  title?: string;
  bullets?: string[] | string;
  description?: string;
  search_terms?: string[] | string;
  quality_score?: number;
  score?: number;
  issues?: string[];
  suggestions?: string[];
  [key: string]: unknown;
}

export interface ResearchListItem {
  id: number;
  topic: string;
  has_report: boolean;
  report_updated_at?: string | null;
  created_at?: string | null;
}

export interface ResearchDetail {
  id: number;
  topic: string;
  kind: "market" | "consumer";
  report: {
    report: string;
    distribution?: unknown[];
    updated_at?: string | null;
  } | null;
  sources: Array<Record<string, unknown>>;
  tasks: Array<{
    id: number;
    kind: string;
    platform: string;
    request?: Record<string, unknown>;
    state?: string | null;
    can_approve: boolean;
    has_task: boolean;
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

  // Research Workbench (market / consumer)
  listResearch: (kind: "market" | "consumer") =>
    apiFetch<ResearchListItem[]>(`/api/research?kind=${kind}`),
  createResearch: (payload: { topic: string; kind: "market" | "consumer" }) =>
    apiFetch<ResearchDetail>("/api/research", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getResearch: (id: number) => apiFetch<ResearchDetail>(`/api/research/${id}`),
  deleteResearch: (id: number) =>
    apiFetch<void>(`/api/research/${id}`, { method: "DELETE" }),
  generateResearchReport: (id: number) =>
    apiFetch<{ report: string }>(`/api/research/${id}/report`, { method: "POST" }),
  approveResearchSource: (researchId: number, evidenceId: number) =>
    apiFetch<ResearchDetail>(
      `/api/research/${researchId}/sources/${evidenceId}/approve`,
      { method: "POST" },
    ),
  refreshResearchSource: (researchId: number, evidenceId: number) =>
    apiFetch<ResearchDetail>(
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
