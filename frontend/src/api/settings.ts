import { apiFetch } from "./client";

export interface McpConnectionItem {
  id: number;
  name: string;
  transport: "streamable_http" | "sse" | "stdio";
  endpoint: string;
  command?: string;
  args?: string[];
  priority: number;
  enabled: boolean;
  market_source?: boolean;
  has_api_key?: boolean;
  has_headers?: boolean;
}

export interface McpToolInfo {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
}

export interface McpTestResult {
  ok: boolean;
  tools?: Array<McpToolInfo | string>;
  tool_count?: number;
  latency_ms?: number;
  detail?: string;
  diagnostic?: {
    error_code?: string;
    stage?: string;
    hint?: string;
  };
}

export interface McpCacheStats {
  total?: number;
  active?: number;
  expired?: number;
  items?: unknown[];
}

export interface AdminUserItem {
  username: string;
  display_name: string;
  role: "admin" | "user";
  is_active: boolean;
  last_login: string | null;
  created_at: string | null;
}

export const settingsApi = {
  // MCP Connections
  listMcp: async (): Promise<McpConnectionItem[]> => {
    const res = await apiFetch<McpConnectionItem[] | { connections: McpConnectionItem[] }>(
      "/api/settings/mcp",
    );
    return Array.isArray(res) ? res : res?.connections ?? [];
  },
  createMcp: (payload: {
    name: string;
    transport: "streamable_http" | "sse" | "stdio";
    endpoint?: string;
    command?: string;
    args?: string[];
    api_key?: string | null;
    priority?: number;
    enabled?: boolean;
  }) =>
    apiFetch<McpConnectionItem>("/api/settings/mcp", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateMcp: (
    id: number,
    payload: {
      name: string;
      transport: "streamable_http" | "sse" | "stdio";
      endpoint?: string;
      command?: string;
      args?: string[];
      api_key?: string | null;
      priority?: number;
      enabled?: boolean;
    },
  ) =>
    apiFetch<McpConnectionItem>(`/api/settings/mcp/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteMcp: (id: number) =>
    apiFetch<void>(`/api/settings/mcp/${id}`, { method: "DELETE" }),
  testMcp: (id: number) =>
    apiFetch<McpTestResult>(`/api/settings/mcp/${id}/test`, { method: "POST" }),
  callMcpTool: (id: number, tool: string, args: Record<string, unknown>) =>
    apiFetch<Record<string, unknown>>(`/api/settings/mcp/${id}/tools/call`, {
      method: "POST",
      body: JSON.stringify({ tool, arguments: args }),
    }),
  getMcpCache: () => apiFetch<McpCacheStats>("/api/settings/mcp/cache"),
  clearMcpCache: () =>
    apiFetch<Record<string, unknown>>("/api/settings/mcp/cache", {
      method: "DELETE",
    }),

  // Admin User Management
  listUsers: () => apiFetch<AdminUserItem[]>("/api/auth/admin/users"),
  createUser: (payload: {
    username: string;
    password: string;
    display_name: string;
    role: "admin" | "user";
  }) =>
    apiFetch<AdminUserItem>("/api/auth/admin/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateUser: (
    username: string,
    payload: {
      display_name?: string;
      role?: "admin" | "user";
      is_active?: boolean;
      password?: string;
    },
  ) =>
    apiFetch<AdminUserItem>(
      `/api/auth/admin/users/${encodeURIComponent(username)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    ),
};
