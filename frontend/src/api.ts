import type { Snapshot } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";
const TOKEN_STORAGE_KEY = "offline-flashcards-app-token";

export function getAuthToken(): string {
  return localStorage.getItem(TOKEN_STORAGE_KEY) ?? "";
}

export function saveAuthToken(token: string): void {
  localStorage.setItem(TOKEN_STORAGE_KEY, token.trim());
}

export function clearAuthToken(): void {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getAuthToken();
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers
    }
  });
  if (!response.ok) {
    let message = await response.text();
    try { message = JSON.parse(message).detail ?? message; } catch { /* non-JSON response */ }
    throw new Error(message || `Sunucu hatası (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export function fetchBootstrap(): Promise<Snapshot> {
  return json<Snapshot>("/bootstrap");
}

export function fetchAuthStatus(): Promise<{ authentication_enabled: boolean }> {
  return json<{ authentication_enabled: boolean }>("/auth/status");
}

export function pushChanges(payload: {
  decks: unknown[];
  cards: unknown[];
  reviews: unknown[];
}): Promise<Snapshot> {
  return json<Snapshot>("/sync", { method: "POST", body: JSON.stringify(payload) });
}
