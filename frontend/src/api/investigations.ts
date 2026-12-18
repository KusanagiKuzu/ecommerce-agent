import { apiFetch } from "./client";
import type { AlertItem } from "./operations";

export type InvestigationStatus = "processing" | "needs_data" | "completed" | "ignored";

export interface Investigation {
  id: number;
  store: string;
  sku: string;
  date: string;
  alert_type: string;
  status: InvestigationStatus;
  version: number;
  owner: string;
  created_at: string;
  updated_at: string;
}

export interface InvestigationDetail extends Investigation {
  evidence: {
    severity: string;
    reason: string;
    rule_context: Record<string, unknown>;
    captured_at: string;
    source: string;
    source_id: number;
  };
  events: {
    version: number;
    status: InvestigationStatus;
    actor: string;
    created_at: string;
  }[];
}

const base = "/api/investigations";

export const investigationsApi = {
  list: () => apiFetch<Investigation[]>(base),
  get: (id: number) => apiFetch<InvestigationDetail>(`${base}/${id}`),
  create: ({ item, date }: { item: AlertItem; date: string }) =>
    apiFetch<InvestigationDetail>(base, {
      method: "POST",
      body: JSON.stringify({
        alert_id: item.id,
        store: item.store,
        sku: item.sku,
        date,
        alert_type: item.alert_type || item.code,
      }),
    }),
  update: ({ id, version }: Investigation, status: InvestigationStatus) =>
    apiFetch<InvestigationDetail>(`${base}/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ version, status }),
    }),
};
