import { apiFetch } from "./client";
import type { AdPeriod, AdScope } from "./adReports";

export type PlanAction = "approve" | "renew" | "deny" | "pause" | "resume" | "cancel" | "retry";
export type PlanCommand =
  | { goal: string; days: number; version?: number }
  | { version: number; action: PlanAction }
  | { version: number; candidate_id: string }
  | { version: number; days: number };

export type PlanScope = Omit<AdScope, "first_day" | "last_day">;

interface SalesPeriod {
  orders: number;
  ad_spend: string;
  sales: string;
  spend_share: string | null;
}

export interface PlanEvidence {
  orders?: {
    baseline?: SalesPeriod;
    current?: SalesPeriod;
    reason?: string;
    missing_days?: string[];
    captured_day: string;
    sources: { id: number; day: string; orders: number | null; sales: string | null; ad_spend: string | null }[];
  };
  attribution?: { previous?: AdPeriod; current?: AdPeriod; scope?: PlanScope | null; reason?: string };
}

type PlanStep = { status: string; attempts: number } & (
  | { tool: "orders"; result: PlanEvidence["orders"] | null }
  | { tool: "attribution"; result: PlanEvidence["attribution"] | null }
  | { tool: "assess" | "review"; result: (PlanEvidence & { summary: string }) | null }
);

export interface PlanRound {
  round: number;
  days: number;
  steps: PlanStep[];
  ad_scope: PlanScope | null;
}

export interface BusinessPlan extends PlanRound {
  goal: string;
  objective: string;
  candidates: { id: string; scope: PlanScope }[];
  history: PlanRound[];
  can_extend: boolean;
  version: number;
  owner: string;
  status: "ready" | "running" | "waiting_scope" | "waiting_approval" | "waiting_review" | "paused" | "cancelled" | "denied" | "blocked" | "completed";
  wake_at: string | null;
  events: { version: number; actor: string; message: string; created_at: string }[];
  actions: PlanAction[];
}

const path = (id: number) => `/api/investigations/${id}/plan`;

function endpoint(command: PlanCommand) {
  if ("action" in command) return "/action";
  if ("candidate_id" in command) return "/select";
  if ("goal" in command) return command.version ? "/revise" : "";
  return "/extend";
}

export const plansApi = {
  read: (id: number, signal: AbortSignal) => apiFetch<BusinessPlan | null>(path(id), { signal }),
  submit: (id: number, command: PlanCommand) => apiFetch<BusinessPlan>(
    path(id) + endpoint(command),
    { method: "POST", body: JSON.stringify(command) },
  ),
};
