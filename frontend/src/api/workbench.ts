import { settingsApi } from "./settings";
import { competitorsApi } from "./competitors";
import { aiWorkspaceApi } from "./aiWorkspace";
import type { TaskList } from "./taskCenter";
import { apiFetch, getToken } from "./client";

export type ModuleType =
  | "market_trend"
  | "watch_monitor"
  | "fetch"
  | "product_list"
  | "trend"
  | "market_insight"
  | "compare"
  | "review"
  | "product_design"
  | "advice"
  | "custom";

export interface ModuleDef {
  type: ModuleType;
  produces: string[];
  requires_any: string[];
  enhances_with: string[];
  category: "data" | "analysis" | "action";
  category_label: string;
  title: string;
  description: string;
  card_type: string;
  needs_approval: boolean;
  default_params: Record<string, unknown>;
}

export interface CustomParamDef {
  key: string;
  label: string;
  default_value: string;
}

export interface FeasibilityResult {
  verdict: "feasible" | "partial" | "infeasible";
  label: string;
  reason: string;
  suggestion: string;
  suggested_prompt: string;
  allow_network_recommended: boolean;
}

export interface CustomModuleDef {
  id: string;
  name: string;
  description: string;
  params_schema: CustomParamDef[];
  prompt_template: string;
  allow_network: boolean;
  feasibility: Partial<FeasibilityResult>;
}

export interface PlaybookBlock {
  stage: number;
  id: string;
  type: ModuleType;
  title: string;
  params: Record<string, unknown>;
  needs_approval?: boolean;
  custom_module_id?: string;
  param_labels?: Record<string, string>;
  prompt_template?: string;
  allow_network?: boolean;
}

export interface Clarification {
  title: string;
  options: { label: string; sub_keywords?: string[]; auto_enrich_top?: 0 | 2 }[];
}

export interface Vision {
  silhouette: string;
  craft_details: string;
  fabric_guess: string;
  color_palette: string;
  visual_pros_cons: string;
}

export interface PlaybookTarget {
  sub_keywords?: string[];
  preferences?: string[];
  auto_enrich_top?: number;
  keyword?: string;
  platform?: string;
  metric?: string;
  store?: string;
  sku?: string;
}

export interface PlaybookSchedule {
  enabled: boolean;
  interval_minutes: number;
  threshold_pct?: number;
}

export interface RunPermissions {
  paid_item_limit?: 1 | 2;
  force_refresh?: boolean;
  allow_paid_detail: boolean;
  allow_paid_reviews: boolean;
  use_knowledge_base?: boolean;
  allow_live_mcp: boolean;
  allow_vision: boolean;
}

export interface Playbook {
  permissions?: RunPermissions;
  last_outputs?: Record<string, BlockOutput>;
  chat_history?: Array<{ id: string; role: "user" | "assistant"; text: string; image_count?: number }>;
  is_new: boolean;
  id: string;
  name: string;
  target: PlaybookTarget;
  blocks: PlaybookBlock[];
  schedule: PlaybookSchedule;
}

export interface RunInstance {
  id: string;
  playbook_id: string;
  summary: string;
  snapshot: Pick<Playbook, "name" | "target" | "blocks" | "permissions" | "last_outputs">;
  created_at: string;
}

export interface StoreOption {
  store: string;
  platform: string;
  skus: string[];
}

export type ModelRole = "text_llm" | "vision_llm" | "asr_llm";

export interface ModelView {
  configured: boolean;
  source: "settings" | "env" | "none";
  base_url: string;
  model: string;
  api_key_masked: string;
}

export type ModelSettings = Record<ModelRole, ModelView> & { can_edit: boolean };

interface ModelInput {
  role: ModelRole;
  base_url: string;
  model: string;
  api_key?: string;
}

export type McpInput = Parameters<typeof settingsApi.createMcp>[0] & {
  headers?: Record<string, string>;
  market_source?: boolean;
};
export interface BootstrapResponse {
  presets: Playbook[];
  saved_playbooks: Playbook[];
  registry: ModuleDef[];
  modules: ModuleDef[];
  custom_modules: CustomModuleDef[];
  stores: StoreOption[];
  watches: Array<{
    product_id?: string;
    id: number;
    name: string;
    platform: string;
    product_type: string;
    url: string;
    active: boolean;
  }>;
  mcp_connected: boolean;
  mcp_name: string;
  mcp_count: number;
}

export interface BlockOutput {
  has_data?: boolean;
  concept_draft?: boolean;
  message?: string;
  status: "waiting" | "blocked_no_data" | "idle" | "running" | "done" | "error";
  card_type?: string;
  meta?: string;
  data?: Record<string, unknown>;
  source_detail?: Record<string, unknown>;
  error?: string;
}

export interface ComposeResponse {
  reply: string;
  playbook: Playbook;
  needs_approval: boolean;
}

export interface CacheMeta {
  from_cache?: boolean;
  cache_updated_at?: string | null;
  cache_age_label?: string | null;
  cache_invalidated_reason?: string | null;
}

export interface WorkbenchItem extends CacheMeta {
  list_title?: string | null;
  list_price?: number | null;
  review_cache?: CacheMeta;
  vision_cache?: CacheMeta;
  reviews?: string[];
  review_source?: string;
  review_credits?: number | null;
  vision?: Vision;
  pending_task?: string;
  detail_message?: string;
  detail_source?: string;
  image_url?: string | null;
  sales_text?: string | null;
  vision_message?: string;
  platform: string;
  name: string;
  product_id?: string;
  url?: string | null;
  image?: string | null;
  shop_name?: string | null;
  price?: number | null;
  sales_volume?: number | null;
  sales?: number | null;
  platform_label?: string;
  monthly_sales?: number | null;
  promo?: string | null;
}

export type RunStep =
  | { type: "thinking"; stage: number; text: string }
  | { type: "tool_start"; stage: number; block_id: string; tool: string; text: string }
  | { type: "tool_done"; stage: number; block_id: string; tool: string; ok: boolean; text: string };

type RunEvent = RunStep
  | { type: "block_done"; stage: number; block_id: string; output: BlockOutput }
  | { type: "done"; playbook_id: string; outputs: Record<string, BlockOutput> }
  | { type: "error"; text: string };

type RunRequest = RunPermissions & { playbook: Playbook; block_ids?: string[]; allow_concept_draft?: boolean };

async function runStream(
  payload: RunRequest,
  onEvent: (event: RunEvent) => void,
  signal?: AbortSignal,
) {
  try {
    const token = getToken();
    const response = await fetch("/api/workbench/run-stream", {
      signal,
      method: "POST",
      headers: {
        "Content-Type": "application/json", Accept: "text/event-stream",
        ...(token ? { Authorization: "Bearer " + token } : {}),
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok || !response.body) throw new Error("暂时无法连接执行服务");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    try {
      while (true) {
        const { value, done } = await reader.read();
        const lines = (buffer + (value ?? "")).split(/\r?\n/);
        buffer = done ? "" : lines.pop() ?? "";
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const event: RunEvent = JSON.parse(line.slice(5));
          if (event.type === "error") throw new Error(event.text);
          onEvent(event);
          if (event.type === "done") return event.outputs;
        }
        if (done) throw new Error("执行连接已中断");
      }
    } finally {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
  } catch (error) {
    if (signal?.aborted || (error instanceof Error && error.name === "AbortError")) return;
    throw error;
  }
}

export interface RagHealth {
  status: string;
  status_label: string;
  degraded_reason: string;
  mode: string;
  document_count: number;
  chunk_count: number;
}

export interface RagDocument {
  id: number;
  name: string;
  chunk_count: number;
  file_type: string;
  namespace?: "system" | "domain" | "user";
  readonly?: boolean;
  index_status?: string;
  created_at?: string;
}

export interface RagDocumentDetail extends RagDocument {
  chunks: Array<{ position: number; content: string }>;
}

export interface ImportedStore {
  store: string;
  platforms: string[];
  product_count: number;
  row_count: number;
  latest_day: string;
}

export interface CompositionIssue {
  block_id: string | null;
  severity: "error";
  code: "missing_prerequisite" | "wrong_stage_order";
  message: string;
  suggested_modules: ModuleType[];
  suggested_stage: number;
}

export function validateWorkbenchPlaybook(playbook: Playbook) {
  return apiFetch<{ ok: boolean; issues: CompositionIssue[] }>("/api/workbench/validate", {
    method: "POST", body: JSON.stringify({ playbook }),
  });
}

export interface WatchSnapshot {
  id: number;
  captured_at: string;
  source?: string;
  fields: Record<string, string | number | undefined>;
  changes?: Record<string, { before?: unknown; after?: unknown }>;
}

export interface MonitorItem {
  watch_id: number;
  name: string;
  platform: string;
  url?: string;
  active: boolean;
  history: WatchSnapshot[];
}

export interface ProductCopy {
  title: string;
  bullets: string[];
  description: string;
}

export const workbenchApi = {
  listWatches: competitorsApi.listWatches,
  deleteWatch: competitorsApi.deleteWatch,
  watchHistory: (id: number, signal: AbortSignal) =>
    apiFetch<{ history: WatchSnapshot[] }>("/api/competitors/" + id + "/history", { signal }),
  listBusinessTasks: (page: number, signal: AbortSignal) =>
    apiFetch<TaskList>(`/api/workbench/tasks?status=all&page=${page}&page_size=20`, { signal }),
  actBusinessTask: (
    caseId: number,
    payload: { version: number; action: "approve" | "renew" | "deny" | "pause" | "resume" | "cancel" | "retry" },
  ) =>
    apiFetch<{ status: string; version: number; message?: string }>(`/api/workbench/tasks/${caseId}/action`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listCopyHistory: aiWorkspaceApi.listCopyHistory,
  deleteCopyHistory: aiWorkspaceApi.deleteCopyHistory,
  createTask: (payload: {
    title: string; summary: string; store: string; sku: string; platform: string; action_type: string;
  }) => apiFetch<{ task_id: number; status: string; path: "/tasks" }>("/api/workbench/create-task", {
    method: "POST", body: JSON.stringify(payload),
  }),
  addWatch: (payload: {
    name: string;
    platform: string;
    product_id: string;
    url: string;
    product_type: string;
    initial_snapshot?: Record<string, unknown>;
  }) =>
    apiFetch<{ watch_id: number; already_watched: boolean }>("/api/workbench/watches", {
      method: "POST", body: JSON.stringify(payload),
    }),
  collectWatch: (id: number) =>
    apiFetch<{ status: string; detail: string; history?: WatchSnapshot[] }>(
      "/api/workbench/watches/" + id + "/collect", { method: "POST" }),
  watchReport: (id: number) =>
    apiFetch<{ report: string }>("/api/workbench/watches/" + id + "/report", { method: "POST" }),
  generateCopy: (payload: { product_name: string; platform: string; highlights: string[]; target_audience: string; tone: string }) =>
    apiFetch<ProductCopy>("/api/workbench/generate-copy", { method: "POST", body: JSON.stringify(payload) }),
  validateWorkbenchPlaybook,
  listStores: () => apiFetch<ImportedStore[]>("/api/workbench/stores"),
  deleteStore: (storeName: string) =>
    apiFetch<{ deleted_rows: number; store: string }>(
      "/api/workbench/stores/" + encodeURIComponent(storeName), { method: "DELETE" },
    ),
  importOperationsCsv: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return apiFetch<{ rows: number; days: string[] }>("/api/imports/operations", { method: "POST", body });
  },
  downloadOperationsTemplate: async () => {
    const token = getToken();
    if (!token) throw new Error("请先登录");
    const response = await fetch("/api/imports/operations/template", {
      headers: { Authorization: "Bearer " + token }, redirect: "error",
    });
    if (!response.ok || !response.headers.get("content-type")?.includes("text/csv")) {
      throw new Error("模板下载失败，请检查登录状态后重试");
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = "经营日报模板.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  },
  runStream,
  runPlaybook: (payload: RunRequest) =>
    apiFetch<{ outputs: Record<string, BlockOutput>; playbook_id: string }>("/api/workbench/run", {
      method: "POST", body: JSON.stringify(payload),
    }),
  getModelSettings: () => apiFetch<ModelSettings>("/api/workbench/settings/models"),
  saveModelSettings: (payload: ModelInput & { clear_key?: boolean }) =>
    apiFetch<ModelSettings>("/api/workbench/settings/models", {
      method: "PUT", body: JSON.stringify(payload),
    }),
  testModelSettings: (payload: ModelInput) =>
    apiFetch<{ ok: boolean; message: string }>("/api/workbench/settings/models/test", {
      method: "POST", body: JSON.stringify(payload),
    }),
  getCacheStats: () => apiFetch<{ count: number }>("/api/workbench/cache/stats"),
  clearCache: () => apiFetch<{ cleared: number }>("/api/workbench/cache", { method: "DELETE" }),
  getRagHealth: () => apiFetch<RagHealth>("/api/rag/health"),
  listRagDocuments: (includeBuiltin = true) =>
    apiFetch<RagDocument[]>(`/api/rag/documents?include_builtin=${includeBuiltin ? "true" : "false"}`),
  getRagDocument: (docId: number) =>
    apiFetch<RagDocumentDetail>(`/api/rag/documents/${docId}`),
  uploadRagDocument: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return apiFetch<{ id: number; name: string; chunks: number; existing?: boolean }>("/api/rag/upload", {
      method: "POST", body,
    });
  },
  deleteRagDocument: (docId: number) =>
    apiFetch<{ deleted: boolean; id: number }>(`/api/rag/documents/${docId}`, { method: "DELETE" }),
  listMcp: settingsApi.listMcp,
  createMcp: (payload: McpInput) => settingsApi.createMcp(payload),
  updateMcp: (id: number, payload: McpInput) => settingsApi.updateMcp(id, payload),
  deleteMcp: settingsApi.deleteMcp,
  testMcp: settingsApi.testMcp,
  clarify: (playbook: Playbook) =>
    apiFetch<{ questions: Clarification[]; recommended_keyword?: string; stripped_model?: boolean }>("/api/workbench/clarify", {
      method: "POST", body: JSON.stringify({ playbook }),
    }),

  listAllRunInstances: () => apiFetch<RunInstance[]>("/api/workbench/runs"),

  listRunInstances: (playbookId: string) =>
    apiFetch<RunInstance[]>(`/api/workbench/playbooks/${encodeURIComponent(playbookId)}/runs`),

  saveRunInstance: (playbookId: string, snapshot: RunInstance["snapshot"], summary?: string) =>
    apiFetch<RunInstance>(`/api/workbench/playbooks/${encodeURIComponent(playbookId)}/runs`, {
      method: "POST", body: JSON.stringify({ snapshot, summary }),
    }),

  deleteRunInstance: (instanceId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/workbench/runs/${encodeURIComponent(instanceId)}`, { method: "DELETE" }),

  deletePlaybook: (id: string) =>
    apiFetch<{ ok: boolean }>(`/api/workbench/playbooks/${encodeURIComponent(id)}`, { method: "DELETE" }),

  visionAnalyze: (name: string, image_url: string, platform: string, price?: number | null, product_id = "", force_refresh = false) =>
    apiFetch<CacheMeta & { status: "done" | "error"; data?: Vision; message?: string }>("/api/workbench/vision-analyze", {
      method: "POST", body: JSON.stringify({ name, image_url, platform, price, product_id, force_refresh }),
    }),

  fetchItemReviews: (payload: { platform: string; product_id: string; title?: string; force_refresh?: boolean }) =>
    apiFetch<CacheMeta & { status: "done" | "error"; reviews: string[]; credits_used: number | null; message: string }>(
      "/api/workbench/item-reviews", { method: "POST", body: JSON.stringify(payload) },
    ),

  fetchItemDetail: (payload: {
    platform: string; product_id?: string; url?: string | null; name?: string; pending_task?: string;
    force_refresh?: boolean; list_title?: string | null; list_price?: number | null;
    prefer_official?: boolean;
  }) =>
    apiFetch<CacheMeta & { status: "done" | "error" | "pending"; pending_task?: string; data?: WorkbenchItem; message?: string }>("/api/workbench/item-detail", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  bootstrap: () => apiFetch<BootstrapResponse>("/api/workbench/bootstrap"),

  compose: (message: string, playbook: Playbook, chat_mode?: "auto" | "plan" | "chat", images?: string[]) =>
    apiFetch<ComposeResponse>("/api/workbench/compose", {
      method: "POST",
      body: JSON.stringify(
        images && images.length > 0
          ? { message, playbook, chat_mode, images }
          : { message, playbook, chat_mode },
      ),
    }),

  transcribeAudio: (audio: Blob, filename = "voice.webm") => {
    const body = new FormData();
    body.append("file", audio, filename);
    return apiFetch<{ text: string; model: string }>("/api/workbench/transcribe", {
      method: "POST",
      body,
    });
  },

  runBlock: (payload: Partial<RunPermissions> & {
    block: PlaybookBlock;
    target: PlaybookTarget;
    allow_live_mcp: boolean;
    allow_concept_draft?: boolean;
    context_outputs: Record<string, unknown>;
  }) =>
    apiFetch<BlockOutput>("/api/workbench/run-block", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  savePlaybook: (playbook: Playbook) =>
    apiFetch<Playbook>(`/api/workbench/playbooks/${encodeURIComponent(playbook.id)}`, {
      method: "PUT",
      body: JSON.stringify({ playbook }),
    }),

  checkCustomModule: (payload: {
    name: string;
    description: string;
    params_schema: CustomParamDef[];
    prompt_template: string;
    allow_network: boolean;
  }) =>
    apiFetch<FeasibilityResult>("/api/workbench/custom-modules/check", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  saveCustomModule: (payload: {
    id?: string;
    name: string;
    description: string;
    params_schema: CustomParamDef[];
    prompt_template: string;
    allow_network: boolean;
    feasibility: Partial<FeasibilityResult>;
  }) =>
    apiFetch<CustomModuleDef>("/api/workbench/custom-modules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteCustomModule: (id: string) =>
    apiFetch<{ ok: boolean }>(`/api/workbench/custom-modules/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
};
