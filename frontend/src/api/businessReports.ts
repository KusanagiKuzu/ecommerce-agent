import { apiFetch } from "./client";

export interface BusinessReport {
  plan_id: number;
  version: number;
  case_id: number;
  store: string;
  platform: string;
  sku: string;
  round: number;
  days: number;
  summary: string;
  risk: boolean;
  recommendation: string;
  created_at: string;
  read_at: string | null;
  current: boolean;
}

interface ReportList {
  items: BusinessReport[];
  total: number;
  unread: number;
  page: number;
  page_size: number;
  as_of: string;
}

export function listReports(unread: boolean, page: number, size: number, signal: AbortSignal) {
  return apiFetch<ReportList>(
    `/api/business-reports?unread_only=${unread}&page=${page}&page_size=${size}`,
    { signal, cache: "no-store" },
  );
}

export function markRead(report: BusinessReport) {
  return apiFetch<{ read_at: string }>(
    `/api/business-reports/${report.plan_id}/${report.version}/read`,
    { method: "POST" },
  );
}
