import { apiFetch, downloadWithAuth } from "./client";

export interface SystemStatus {
  jd_limited_ai?: boolean;
  live_demo?: boolean;
  ad_reports_enabled?: boolean;
  investigations_enabled?: boolean;
  investigation_stores?: string[];
  database: string;
  model: boolean;
  market_source: string | null;
  daily_hour: number;
  scheduler: boolean;
  mcp_enabled: number;
  auto_competitor: boolean;
  rag_mode: string;
  user: {
    username: string;
    display_name: string;
    role: string;
  };
}

export interface FinanceSummary {
  row_count: number;
  sales: number | null;
  product_cost: number | null;
  ad_spend: number | null;
  platform_fee: number | null;
  logistics_fee: number | null;
  refund_amount: number | null;
  gross_profit: number | null;
  gross_margin: number | null;
  net_profit: number | null;
  net_margin: number | null;
  ad_roi: number | null;
  breakeven_roi: number | null;
  loss_making_ad_warning: boolean;
  ad_roi_status: "loss_making" | "healthy" | "insufficient_data";
  /** @deprecated 本地历史字段，分母为总销售额。 */
  acos: number | null;
  spend_share?: number | null;
  refund_rate: number | null;
  missing_fields: string[];
  missing_row_counts: Record<string, number>;
  is_complete: boolean;
  missing_notice: string | null;
}

export interface FinanceDailyPoint {
  date: string;
  row_count: number;
  sales: number | null;
  gross_profit: number | null;
  net_profit: number | null;
  ad_spend: number | null;
  ad_roi: number | null;
  breakeven_roi: number | null;
  loss_making_ad_warning: boolean;
  ad_roi_status: string;
  is_complete: boolean;
}

export interface FinanceOverviewResponse {
  summary: FinanceSummary;
  daily: FinanceDailyPoint[];
  available_platforms: string[];
  filters: {
    days: number;
    platform: string | null;
    store: string | null;
    start: string | null;
    end: string | null;
  };
}

export interface DailyMetricRow {
  store: string;
  sku: string;
  units: number | null;
  units_change: number | null;
  sales: number | null;
  visitors: number | null;
  orders: number | null;
  conversion: number | null;
  refund_rate: number | null;
  stock: number | null;
  stock_days?: number | null;
  days_of_cover?: number | null;
}

export interface AlertItem {
  id: number;
  store: string;
  sku: string;
  code?: string;
  alert_type?: string;
  label?: string;
  severity: string;
  value?: number | null;
  reference?: number | null;
  stock?: number | null;
  reason?: string;
  status: "pending" | "processing" | "done" | "reviewed" | "ignored";
  agent_result?: { summary?: string };
}

export interface DailyReportResponse {
  day: string;
  baseline_start?: string;
  summary: {
    units: number | null;
    units_change: number | null;
    sales: number | null;
    sales_change: number | null;
    visitors: number | null;
    conversion: number | null;
    refund_rate: number | null;
    stock_alerts?: number;
  };
  alerts: AlertItem[];
  metrics: DailyMetricRow[];
  director_report?: { summary?: string };
  agent_analysis?: { report?: string };
}

export const operationsApi = {
  getStatus: () => apiFetch<SystemStatus>("/api/status"),
  getReportDates: async (): Promise<string[]> => {
    const res = await apiFetch<string[] | { dates: string[] }>("/reports/dates");
    return Array.isArray(res) ? res : res?.dates ?? [];
  },
  getFinanceOverview: (days: number, platform: string) => {
    const params = new URLSearchParams({ days: String(days) });
    if (platform) params.set("platform", platform);
    return apiFetch<FinanceOverviewResponse>(
      `/operations/finance/overview?${params.toString()}`,
    );
  },
  getDailyReport: (day: string) =>
    apiFetch<DailyReportResponse>(`/reports/daily?day=${encodeURIComponent(day)}`),
  getAlerts: (day: string) =>
    apiFetch<AlertItem[]>(`/alerts?day=${encodeURIComponent(day)}`),
  runDailyJob: (day: string) =>
    apiFetch<DailyReportResponse>(
      `/jobs/daily-run?day=${encodeURIComponent(day)}&auto_diagnose=false`,
      { method: "POST" },
    ),
  resetDailyJob: (day: string) =>
    apiFetch<{ ok: boolean }>(`/jobs/daily-run?day=${encodeURIComponent(day)}`, {
      method: "DELETE",
    }),
  diagnoseDaily: (day: string) =>
    apiFetch<DailyReportResponse>(
      `/reports/daily/diagnose?day=${encodeURIComponent(day)}`,
      { method: "POST" },
    ),
  patchAlertStatus: (alertId: number, status: AlertItem["status"]) =>
    apiFetch<AlertItem>(`/alerts/${alertId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  importOperations: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<{ rows: number; days: string[] }>("/imports/operations", {
      method: "POST",
      body: form,
    });
  },
  exportFinanceCsv: (days: number, platform: string) => {
    const params = new URLSearchParams({ days: String(days) });
    if (platform) params.set("platform", platform);
    return downloadWithAuth(
      `/operations/finance/export?${params.toString()}`,
      `finance-overview-${days}d.csv`,
    );
  },
  exportDailyReport: (day: string, format: "csv" | "markdown") =>
    downloadWithAuth(
      `/operations/daily-report/export?day=${encodeURIComponent(day)}&format=${format}`,
      `daily-report-${day}.${format === "markdown" ? "md" : "csv"}`,
    ),
  downloadTemplate: () =>
    downloadWithAuth("/imports/operations/template", "operations-template.csv"),
};
