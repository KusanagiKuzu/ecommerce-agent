import { apiFetch } from "./client";

export interface WatchItem {
  id: number;
  name: string;
  product_type: string;
  url: string;
  platform: string;
  product_id: string;
  active: boolean;
  last_error: string | null;
  read_progress?: string | null;
  review_id?: number | null;
}

export interface SearchPlatformOption {
  value: string;
  label: string;
}

export interface SearchProductResult {
  name?: string;
  title?: string;
  url?: string;
  price?: number | string | null;
  shop?: string;
  platform?: string;
  product_id?: string;
}

export interface AnalysisFieldCounts {
  price?: number;
  promotion?: number;
  main_image?: number;
  selling_points?: number;
  title?: number;
  sales?: number;
  good_ratio?: number;
  shop_name?: number;
  stock?: number;
  sku_summary?: number;
  delivery_from?: number;
}

export interface AnalysisGroupRow {
  product_type: string;
  tracked?: number;
  observed?: number;
  watches?: number;
  compared?: number;
  changed?: number;
  fields?: AnalysisFieldCounts;
  price_changes?: number;
  promo_changes?: number;
  title_changes?: number;
  image_changes?: number;
  bullet_changes?: number;
}

export interface CompetitorAnalysisResponse {
  days?: number;
  product_type?: string;
  totals: {
    tracked?: number;
    observed?: number;
    watches?: number;
    compared?: number;
    changed?: number;
    fields?: AnalysisFieldCounts;
    price_changes?: number;
    promo_changes?: number;
    title_changes?: number;
    image_changes?: number;
    bullet_changes?: number;
  };
  groups?: AnalysisGroupRow[];
}

export interface WatchHistorySnapshot {
  captured_at: string;
  price?: number | string | null;
  title?: string | null;
  promo?: string | null;
  changes?: string[];
  [key: string]: unknown;
}

export interface WatchHistoryResponse {
  watch: WatchItem;
  history: WatchHistorySnapshot[];
}

export const competitorsApi = {
  listWatches: () => apiFetch<WatchItem[]>("/api/competitors"),
  createWatch: (payload: { product_type: string; name: string; url: string }) =>
    apiFetch<WatchItem>("/api/competitors", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  toggleWatch: (watchId: number, active: boolean) =>
    apiFetch<WatchItem>(`/api/competitors/${watchId}`, {
      method: "PATCH",
      body: JSON.stringify({ active }),
    }),
  deleteWatch: (watchId: number) =>
    apiFetch<void>(`/api/competitors/${watchId}`, {
      method: "DELETE",
    }),
  getHistory: (watchId: number) =>
    apiFetch<WatchHistoryResponse>(`/api/competitors/${watchId}/history`),
  takeOver: (id: number) =>
    apiFetch<WatchItem>(`/api/competitors/${id}/reviews`, { method: "POST" }),
  closeReview: (id: number, review: number, outcome: string) =>
    apiFetch<WatchItem>(`/api/competitors/${id}/reviews/${review}/close`, {
      method: "POST", body: JSON.stringify({ outcome }),
    }),
  collectWatch: (watchId: number) =>
    apiFetch<{
      ok: boolean;
      status: "completed" | "pending" | "failed" | string;
      snapshot_id?: number;
      fields?: Record<string, unknown>;
      field_count?: number;
      snapshot?: WatchHistorySnapshot;
      detail?: string;
    }>(
      `/api/competitors/${watchId}/collect`,
      { method: "POST" },
    ),
  generateWatchReport: (watchId: number) =>
    apiFetch<{ report: string }>(`/api/competitors/${watchId}/report`, {
      method: "POST",
    }),
  getAnalysis: (days: number, productType: string) => {
    const params = new URLSearchParams({ days: String(days) });
    if (productType) params.set("product_type", productType);
    return apiFetch<CompetitorAnalysisResponse>(
      `/api/competitors/analysis?${params.toString()}`,
    );
  },
  generateGroupReport: (days: number, productType: string) => {
    const params = new URLSearchParams({ days: String(days) });
    if (productType) params.set("product_type", productType);
    return apiFetch<{ report: string }>(
      `/api/competitors/analysis/report?${params.toString()}`,
      { method: "POST" },
    );
  },
  getSearchPlatforms: () =>
    apiFetch<SearchPlatformOption[]>("/api/competitors/product-search/platforms"),
  searchProducts: (payload: {
    platform: string;
    keyword: string;
    request_id?: string;
  }) =>
    apiFetch<{ items?: SearchProductResult[]; search_id?: string; pending?: boolean }>(
      "/api/competitors/product-search",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),
  pollProductSearch: (searchId: string) =>
    apiFetch<{ items?: SearchProductResult[]; search_id?: string; pending?: boolean }>(
      `/api/competitors/product-search/${encodeURIComponent(searchId)}`,
    ),
};
