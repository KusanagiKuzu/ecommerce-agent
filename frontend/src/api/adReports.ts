import { apiFetch, downloadWithAuth } from "./client";

export interface AdReportRow {
  line: number;
  account: string;
  site: string;
  timezone: string;
  day: string;
  campaign: string;
  ad_type: string;
  window_days: number;
  currency: string;
  level: string;
  object_id: string;
  as_of: string;
  spend: string;
  attributed_sales: string;
  clicks: number;
  orders: number;
  revision: number;
  action: "new" | "revision" | "duplicate" | "stale";
  current?: boolean;
}

interface AdReportBatch {
  digest: string;
  store: string;
  rows: AdReportRow[];
  preview_id: string;
}

export interface AdScope extends Pick<AdReportRow,
  "account" | "site" | "timezone" | "campaign" | "ad_type" | "window_days" | "currency" | "level" | "object_id"
> {
  store: string;
  platform: string;
  first_day: string;
  last_day: string;
}

export interface AdPeriod {
  start: string;
  end: string;
  missing_days: string[];
  pending_days: string[];
  metrics: Record<"acos" | "cpc" | "conversion" | "aov", {
    value: string | null;
    numerator: string;
    denominator: string;
    reason: string | null;
  }>;
  sources: { day: string; as_of: string; revision: number; line: number; batch_id: string }[];
}

const base = "/api/ad-reports";

export const adReportsApi = {
  scopes: (store: string, sku?: string) => {
    const params = new URLSearchParams({ store });
    if (sku !== undefined) params.set("sku", sku);
    return apiFetch<AdScope[]>(`${base}/scopes?${params}`);
  },
  review: (scope: AdScope, start: string, end: string, sku?: string) =>
    apiFetch<{ current: AdPeriod; previous: AdPeriod }>(`${base}/review`, {
      method: "POST",
      body: JSON.stringify({ scope, start, end, sku }),
    }),
  download: () => downloadWithAuth(`${base}/template`, "demo.csv"),
  preview: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return apiFetch<AdReportBatch>(`${base}/preview`, { method: "POST", body });
  },
  confirm: (preview_id: string) =>
    apiFetch<AdReportBatch>(`${base}/confirm`, {
      method: "POST",
      body: JSON.stringify({ preview_id }),
    }),
  history: (store: string) =>
    apiFetch<AdReportRow[]>(`${base}/history?store=${encodeURIComponent(store)}`),
};
