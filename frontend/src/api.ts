import {
  DashboardMetrics,
  RaceCardAnalysis,
  RaceEntry,
  UserProfile,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(
  /\/+$/,
  ""
);

export function getApiBaseUrl(): string {
  return API_BASE;
}

async function apiFetch<T>(
  path: string,
  token: string,
  init: RequestInit = {}
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) {
        detail = String(body.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  getMe: (token: string) => apiFetch<UserProfile>("/api/me", token),
  getDashboard: (token: string) => apiFetch<DashboardMetrics>("/api/dashboard", token),
  listRaces: (token: string) => apiFetch<{ races: RaceEntry[] }>("/api/races", token),
  seedRaces: (token: string) =>
    apiFetch<{ seeded: number; races: RaceEntry[] }>("/api/races/seed", token, {
      method: "POST",
    }),
  createRace: (token: string, payload: Omit<RaceEntry, "id" | "created_at" | "created_by">) =>
    apiFetch<{ race: RaceEntry }>("/api/races", token, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteRace: (token: string, raceId: string) =>
    apiFetch<{ deleted: boolean; id: string }>(
      `/api/races/${encodeURIComponent(raceId)}`,
      token,
      { method: "DELETE" }
    ),
  listAnalyses: (token: string) =>
    apiFetch<{ analyses: RaceCardAnalysis[] }>("/api/analyses", token),
  uploadRaceCard: (token: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<{ analysis: RaceCardAnalysis }>("/api/uploads", token, {
      method: "POST",
      body: form,
    });
  },
  getDownloadUrl: (token: string, uploadId: string) =>
    apiFetch<{ download_url: string; expires_in_seconds: number }>(
      `/api/analyses/${encodeURIComponent(uploadId)}/download-url`,
      token
    ),
};
