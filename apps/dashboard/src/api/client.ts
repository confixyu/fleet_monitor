import type { Operator } from "./types";

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

// F4: only same-origin relative /v1/* paths ever get credentials.
const isSameOriginApiPath = (path: string): boolean =>
  path.startsWith("/v1/") && !path.startsWith("//");

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  if (!isSameOriginApiPath(path)) {
    throw new Error("apiFetch only accepts relative /v1/* paths");
  }
  return fetch(path, { ...init, credentials: "include" });
}

export async function login(email: string, password: string): Promise<void> {
  const response = await apiFetch("/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) throw new ApiError(response.status);
}

export async function logout(): Promise<void> {
  await apiFetch("/v1/auth/logout", { method: "POST" });
}

/** Returns the current operator, or null when there is no valid session. */
export async function fetchMe(): Promise<Operator | null> {
  const response = await apiFetch("/v1/auth/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new ApiError(response.status);
  return (await response.json()) as Operator;
}
