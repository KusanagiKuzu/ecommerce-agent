import { apiFetch, downloadWithAuth, getStoredUser } from "./client";

export interface Definition {
  name: string;
  role: string;
  display_name: string;
  description: string;
  instructions: string;
  category: string;
  triggers: string[];
  examples: string[];
  tools: string[];
  version: string;
  auto_select: boolean;
}

export type Skill = Omit<Definition, "instructions"> & {
  id: string;
  revision: number;
  enabled: boolean;
  origin: "builtin" | "personal" | "imported";
};
export type SkillTrace = Pick<Skill, "id" | "display_name" | "revision" | "role" | "version"> & {
  selection: "auto" | "manual";
};
export type Revision = { revision: number; definition: Definition };
export type Preview = { draft: Partial<Definition>; warnings: string[] };

const base = "/api/skills";
const url = (id: string) => base + "/" + encodeURIComponent(id);
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });
export const skillKey = () => ["skills", getStoredUser()?.username] as const;

export const skillsApi = {
  list: () => apiFetch<Skill[]>(base),
  tools: () => apiFetch<Record<string, string>>(base + "/tools"),
  detail: (id: string) => apiFetch<Definition & Skill>(url(id)),
  preview: (markdown: string) => apiFetch<Preview>(base + "/import/preview", post({ markdown })),
  generate: (brief: string) => apiFetch<Definition>(base + "/generate", post({ brief })),
  match: (message: string) => apiFetch<{skill: Skill | null}>(base + "/match", post({ message })),
  save: (definition: Definition, existing?: Skill, imported = false) =>
    apiFetch<Skill>(existing ? url(existing.id) : base, {
      method: existing ? "PUT" : "POST",
      body: JSON.stringify({ definition, revision: existing?.revision, origin: imported ? "imported" : "personal" }),
    }),
  preferences: (skill: Skill, prefs: Partial<Pick<Skill, "enabled" | "auto_select">>) =>
    apiFetch<Skill>(url(skill.id) + "/preferences", {
      method: "PATCH",
      body: JSON.stringify({ enabled: skill.enabled, auto_select: skill.auto_select, ...prefs }),
    }),
  remove: (skill: Skill) => apiFetch<void>(url(skill.id) + "?revision=" + skill.revision, { method: "DELETE" }),
  versions: (id: string) => apiFetch<Revision[]>(url(id) + "/versions"),
  download: (skill: Skill) => downloadWithAuth(url(skill.id) + "/export", skill.name + ".md"),
};
