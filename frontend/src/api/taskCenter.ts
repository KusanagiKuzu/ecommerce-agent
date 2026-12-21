import { apiFetch } from "./client";
import type { BusinessPlan } from "./businessPlans";
import type { InvestigationStatus } from "./investigations";

export type TaskFilter = BusinessPlan["status"] | "all" | "attention" | "active" | "stopped";

export interface TaskSummary {
  approval_expired: boolean;
  case_id: number;
  store: string;
  sku: string;
  platform: string;
  date: string;
  case_status: InvestigationStatus;
  goal: string;
  status: BusinessPlan["status"];
  round: number;
  days: number;
  completed_steps: number;
  current_tool: string | null;
  summary: string | null;
  message: string;
  updated_at: string;
  wake_at: string | null;
  account: string | null;
  campaign: string | null;
  version: number;
  attention: boolean;
}

export interface TaskList {
  items: TaskSummary[];
  counts: Record<string, number>;
  stores: string[];
  page: number;
  page_size: number;
  total: number;
  as_of: string;
}

export function listTasks(filters: { status: TaskFilter; store: string; q: string; page: number }, signal: AbortSignal) {
  const { status, store, q, page } = filters;
  const params = new URLSearchParams({ status, page: String(page), page_size: "20" });
  if (q) params.set("q", q);
  if (store) params.set("store", store);
  return apiFetch<TaskList>(`/api/business-tasks?${params}`, { signal });
}
