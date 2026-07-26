import type { ImportPreview, Snapshot, Stats, UserProfile } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const isForm = init.body instanceof FormData;
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      ...(isForm ? {} : { "Content-Type": "application/json" }),
      ...init.headers,
    },
  });
  if (!response.ok) {
    let message = await response.text();
    try {
      message = JSON.parse(message).detail ?? message;
    } catch {
      /* keep text */
    }
    throw new Error(message || `Sunucu hatası (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const fetchBootstrap = () => request<Snapshot>("/bootstrap");
export const fetchMe = () => request<UserProfile>("/me");
export const login = (email: string, password: string) =>
  request<UserProfile>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
export const acceptInvite = (token: string, email: string, password: string) =>
  request<UserProfile>("/auth/accept-invite", {
    method: "POST",
    body: JSON.stringify({ token, email, password }),
  });
export const logout = () => request<void>("/auth/logout", { method: "POST" });
export const updateProfile = (data: {
  anki_started_on?: string;
  timezone: string;
}) =>
  request<UserProfile>("/me", { method: "PATCH", body: JSON.stringify(data) });
export const createInvitation = (email: string) =>
  request<{ token: string; expires_at: string }>("/admin/invitations", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
export const pushChanges = (payload: Record<string, unknown>) =>
  request<Snapshot>("/sync", { method: "POST", body: JSON.stringify(payload) });
export const fetchStats = () => request<Stats>("/stats");
export const deleteCardApi = (id: string) =>
  request<void>(`/cards/${id}`, { method: "DELETE" });
export const deleteDeckApi = (id: string) =>
  request<void>(`/decks/${id}`, { method: "DELETE" });

export const uploadAsset = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return request<{
    id: string;
    filename: string;
    mime_type: string;
    size_bytes: number;
  }>("/assets", { method: "POST", body: form });
};

export async function fetchAsset(
  id: string,
): Promise<{ blob: Blob; mime_type: string }> {
  const response = await fetch(`${API_BASE}/assets/${id}`, {
    credentials: "same-origin",
  });
  if (!response.ok) throw new Error("Medya indirilemedi");
  return {
    blob: await response.blob(),
    mime_type:
      response.headers.get("Content-Type") || "application/octet-stream",
  };
}

async function preview(path: string, file: File): Promise<ImportPreview> {
  const form = new FormData();
  form.append("file", file);
  return request<ImportPreview>(path, { method: "POST", body: form });
}

export const previewCsv = (file: File) => preview("/imports/csv/preview", file);
export const previewApkg = (file: File) =>
  preview("/imports/apkg/preview", file);
export const createPdfImport = (file: File) => preview("/pdf-imports", file);
export const getPdfImport = (id: string) =>
  request<ImportPreview>(`/pdf-imports/${id}`);
export const commitImport = (id: string, payload: unknown) =>
  request<{ created: number }>(`/imports/${id}/commit`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
export const commitPdfImport = (id: string, payload: unknown) =>
  request<{ created: number }>(`/pdf-imports/${id}/commit`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
export const sourcePdfUrl = (documentId: string, page: number) =>
  `${API_BASE}/pdfs/${documentId}/pages/${page}#page=${page}`;
