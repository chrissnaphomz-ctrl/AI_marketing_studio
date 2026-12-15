import type {
  AgentCandidate,
  AgentPayload,
  CopyResult,
  Job,
  ListingDetail,
  RecentListing,
  Reel,
} from "./types";
// In the browser, relative URLs hit the Next rewrites. On the server (server
// components render in Node) fetch requires an absolute URL, so talk to the
// Python service directly — same process the rewrite points at.
const SERVER_API_ORIGIN =
  process.env.API_ORIGIN ??
  (process.env.API_EXTERNAL_HOSTNAME
    ? `https://${process.env.API_EXTERNAL_HOSTNAME}`
    : undefined) ??
  (process.env.API_HOSTPORT
    ? `http://${process.env.API_HOSTPORT}`
    : "http://127.0.0.1:8000");

const BASE = typeof window === "undefined" ? SERVER_API_ORIGIN : "";

class ApiError extends Error {}

/**
 * One retry, and only for failures that never reached the app.
 *
 * The API always answers errors as JSON `{"detail": ...}`. A 5xx whose body is
 * not JSON is Next's own proxy page — "Internal Server Error", plain text —
 * written when the upstream socket dropped. `uvicorn --reload` restarts the
 * child process on every edit under `api/`, which resets live connections
 * mid-request, so in dev this is a transient, not a real failure.
 */
function isProxyFailure(status: number, parsed: boolean): boolean {
  return status >= 500 && !parsed;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  for (let attempt = 0; ; attempt += 1) {
    let response: Response;
    try {
      response = await fetch(`${BASE}${path}`, {
        ...init,
        headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
        cache: "no-store",
      });
    } catch (err) {
      if (attempt === 0) {
        await new Promise((r) => setTimeout(r, 600));
        continue;
      }
      throw new ApiError(
        `the app server is unreachable (${(err as Error).message})`,
      );
    }

    const text = await response.text();
    let payload: unknown = null;
    let parsed = false;
    try {
      payload = text ? JSON.parse(text) : null;
      parsed = text.length > 0;
    } catch {
      payload = { detail: text.slice(0, 300) };
    }

    if (!response.ok) {
      if (attempt === 0 && isProxyFailure(response.status, parsed)) {
        await new Promise((r) => setTimeout(r, 600));
        continue;
      }
      const detail =
        (payload as { detail?: string } | null)?.detail ??
        `request failed (${response.status})`;
      throw new ApiError(
        typeof detail === "string" ? detail : JSON.stringify(detail),
      );
    }
    return payload as T;
  }
}

export const api = {
  lookup(query: string, maxPhotos = 20) {
    return request<{
      listingId: string;
      property: ListingDetail["property"];
      photos: ListingDetail["photos"];
      meta: ListingDetail["meta"];
    }>("/api/lookup", {
      method: "POST",
      body: JSON.stringify({ query, max_photos: maxPhotos }),
    });
  },

  listing(listingId: string) {
    return request<ListingDetail>(`/api/listings/${listingId}`);
  },

  recent() {
    return request<{ listings: RecentListing[] }>("/api/listings");
  },

  describe(
    listingId: string,
    body: {
      tone: string;
      agent_notes: string;
      focus: string[];
      word_target: number;
    },
  ) {
    return request<CopyResult>(`/api/listings/${listingId}/describe`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  editPhoto(
    photoId: string,
    body: { prompt: string; preset?: string; quality: string },
  ) {
    return request<{ jobId: string; status: string }>(
      `/api/photos/${photoId}/edit`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  job(jobId: string) {
    return request<Job>(`/api/jobs/${jobId}`);
  },

  makeReel(
    listingId: string,
    body: { photoIds: string[]; format: string; music: string },
  ) {
    return request<{ jobId: string; status: string }>(
      `/api/listings/${listingId}/reel`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  reel(listingId: string) {
    return request<{ reel: Reel | null }>(`/api/listings/${listingId}/reel`);
  },

  retryJob(jobId: string) {
    return request<{ jobId: string; status: string }>(
      `/api/jobs/${jobId}/reset`,
      { method: "POST" },
    );
  },

  // --- agent profile ------------------------------------------------------

  searchAgent(body: { name: string; zip?: string; brokerage?: string }) {
    return request<{
      searchId: string;
      candidates: AgentCandidate[];
      mlsError: string | null;
    }>("/api/agents/search", { method: "POST", body: JSON.stringify(body) });
  },

  confirmAgent(searchId: string, index: number) {
    return request<{ agentId: string; agent: AgentPayload }>(
      "/api/agents/confirm",
      { method: "POST", body: JSON.stringify({ searchId, index }) },
    );
  },

  currentAgent() {
    return request<{
      agent: AgentPayload | null;
      /** A still-running enrichment, so the page can reattach after a reload. */
      job?: { jobId: string; status: string; sources: string[] } | null;
      /** Same, for the public-record dossier. */
      dossierJob?: { jobId: string; status: string } | null;
    }>("/api/agents/current");
  },

  makeDossier(agentId: string, refresh = false) {
    return request<{
      jobId: string | null;
      status: string;
      cached?: boolean;
      reused?: boolean;
    }>(`/api/agents/${agentId}/dossier`, {
      method: "POST",
      body: JSON.stringify({ refresh }),
    });
  },

  enrichAgent(agentId: string, sources = ["mls", "social"]) {
    return request<{ jobId: string; status: string }>(
      `/api/agents/${agentId}/enrich`,
      { method: "POST", body: JSON.stringify({ sources }) },
    );
  },

  clearAgent() {
    return request<{ ok: boolean }>("/api/agents/current", { method: "DELETE" });
  },
};

export { ApiError };
