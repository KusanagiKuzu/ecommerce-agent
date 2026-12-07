export interface AuthUser {
  username: string;
  display_name: string;
  role: string;
}

const AUTH_KEYS = ["access_token", "username", "display_name", "role"] as const;

export function getToken(): string | null {
  try {
    return localStorage.getItem("access_token");
  } catch {
    return null;
  }
}

export function getStoredUser(): AuthUser | null {
  try {
    const token = localStorage.getItem("access_token");
    if (!token) return null;
    const parts = token.split(".");
    if (parts.length >= 2) {
      const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
      const payload = JSON.parse(atob(padded));
      if (payload?.exp && payload.exp * 1000 < Date.now()) {
        clearAuth();
        return null;
      }
    }
    return {
      username: localStorage.getItem("username") || "user",
      display_name: localStorage.getItem("display_name") || localStorage.getItem("username") || "用户",
      role: localStorage.getItem("role") || "user",
    };
  } catch {
    return null;
  }
}

export function saveAuth(data: {
  access_token: string;
  username: string;
  display_name: string;
  role: string;
}) {
  localStorage.setItem("access_token", data.access_token);
  localStorage.setItem("username", data.username);
  localStorage.setItem("display_name", data.display_name || data.username);
  localStorage.setItem("role", data.role || "user");
}

export function clearAuth() {
  for (const key of AUTH_KEYS) {
    localStorage.removeItem(key);
  }
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function apiFetch<T>(
  url: string,
  init: RequestInit = {},
): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (
    init.body &&
    !(init.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(url, { ...init, headers });
  if (res.status === 401) {
    clearAuth();
    if (window.location.pathname !== "/login") {
      const target = window.location.pathname + window.location.search;
      window.location.replace(`/login?redirect=${encodeURIComponent(target)}`);
    }
    throw new ApiError("登录已过期，请重新登录", 401);
  }

  const contentType = res.headers.get("content-type") || "";
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`;
    if (contentType.includes("application/json")) {
      const data = await res.json().catch(() => null);
      if (data?.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    }
    throw new ApiError(detail, res.status);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  if (contentType.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

export async function downloadWithAuth(url: string, fallbackFilename: string) {
  const token = getToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(url, { headers });
  if (!res.ok) {
    throw new ApiError(`导出失败 (${res.status})`, res.status);
  }
  const blob = await res.blob();
  const disposition = res.headers.get("content-disposition") || "";
  const match = disposition.match(/filename\*?=(?:UTF-8'')?"?([^";\n]+)"?/i);
  const filename = match ? decodeURIComponent(match[1]) : fallbackFilename;
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(href);
}
