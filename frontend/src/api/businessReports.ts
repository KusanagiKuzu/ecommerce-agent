import { apiFetch } from "./client";

export interface BusinessEvent {
  plan_id: number;
  version: number;
  case_id: number;
  store: string;
  platform: string;
  sku: string;
  round: number;
  created_at: string;
}

export interface BusinessReport extends BusinessEvent {
  days: number;
  summary: string;
  risk: boolean;
  recommendation: string;
  read_at: string | null;
  current: boolean;
}

export interface Intervention extends BusinessEvent {
  kind: string;
  title: string;
  reason: string;
  action: string;
}

interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  as_of: string;
}

export function listReports(unread: boolean, page: number, size: number, signal: AbortSignal) {
  return apiFetch<Page<BusinessReport> & { unread: number }>(
    `/api/business-reports?unread_only=${unread}&page=${page}&page_size=${size}`,
    { signal, cache: "no-store" },
  );
}

export function listInterventions(page: number, size: number, signal: AbortSignal) {
  return apiFetch<Page<Intervention>>(
    `/api/business-interventions?page=${page}&page_size=${size}`,
    { signal, cache: "no-store" },
  );
}

export function markRead(report: BusinessReport) {
  return apiFetch<{ read_at: string }>(
    `/api/business-reports/${report.plan_id}/${report.version}/read`,
    { method: "POST" },
  );
}
