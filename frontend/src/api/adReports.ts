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

const base = "/api/ad-reports";

export const adReportsApi = {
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
