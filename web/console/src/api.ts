import type { BootstrapResponse, ClassificationBanner, LoginResponse, SessionResponse } from "./types";

const API_PREFIX = "/api/v1";

async function parseJson<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as T;
  if (!response.ok) {
    throw payload;
  }
  return payload;
}

export async function fetchBootstrap(): Promise<BootstrapResponse> {
  return parseJson<BootstrapResponse>(await fetch(`${API_PREFIX}/bootstrap`, { credentials: "same-origin" }));
}

export async function fetchClassificationBanner(): Promise<ClassificationBanner> {
  return parseJson<ClassificationBanner>(
    await fetch(`${API_PREFIX}/classification/banner`, { credentials: "same-origin" })
  );
}

export async function fetchSession(): Promise<SessionResponse> {
  return parseJson<SessionResponse>(await fetch(`${API_PREFIX}/session`, { credentials: "same-origin" }));
}

export async function login(username: string, password: string): Promise<LoginResponse> {
  return parseJson<LoginResponse>(
    await fetch(`${API_PREFIX}/auth/login`, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ username, password })
    })
  );
}

export async function logout(csrfToken: string | null): Promise<void> {
  await fetch(`${API_PREFIX}/auth/logout`, {
    method: "POST",
    credentials: "same-origin",
    headers: csrfToken ? { "x-csrf-token": csrfToken } : undefined
  });
}

export async function fetchEndpoint<T>(endpoint: string): Promise<T> {
  return parseJson<T>(await fetch(`${API_PREFIX}${endpoint}`, { credentials: "same-origin" }));
}

export async function postEndpoint<T>(
  endpoint: string,
  csrfToken: string | null,
  body: Record<string, unknown>
): Promise<T> {
  return parseJson<T>(
    await fetch(`${API_PREFIX}${endpoint}`, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        ...(csrfToken ? { "x-csrf-token": csrfToken } : {})
      },
      body: JSON.stringify(body)
    })
  );
}

const SECRET_MARKERS = [
  "SECRET_SENTINEL_PASSWORD",
  "SECRET_SENTINEL_TOKEN",
  "SECRET_SENTINEL_PRIVATE_KEY",
  "SECRET_SENTINEL_PAYLOAD",
  "SECRET_SENTINEL_DSN",
  "SECRET_SENTINEL_RAW_SUBJECT"
];

export function redactForDisplay(value: unknown): unknown {
  if (typeof value === "string") {
    return SECRET_MARKERS.some((marker) => value.includes(marker)) ? "<redacted>" : value;
  }
  if (Array.isArray(value)) {
    return value.map((item) => redactForDisplay(item));
  }
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([key, item]) => [
        key,
        redactForDisplay(item)
      ])
    );
  }
  return value;
}
