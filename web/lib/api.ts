import type {
  AgentCandidate,
  AgentPayload,
  Campaign,
  CampaignBuild,
  CampaignDayStatus,
  CampaignSettings,
  CopyResult,
  Job,
  ListingDetail,
  MetricDelta,
  MetricRow,
  PlacementStatus,
  PreviewLookup,
  ProposalApply,
  RecentListing,
  Reel,
  SkillCampaign,
  SkillGeneratedAsset,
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

  /** Live durable updates for any long-running job. */
  jobStreamUrl(jobId: string) {
    return `/api/jobs/${encodeURIComponent(jobId)}/stream`;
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

  currentAgent(agentId?: string) {
    return request<{
      agent: AgentPayload | null;
      /** A still-running enrichment, so the page can reattach after a reload. */
      job?: { jobId: string; status: string; sources: string[] } | null;
      /** Same, for the public-record dossier. */
      dossierJob?: { jobId: string; status: string } | null;
    }>(`/api/agents/${agentId ? encodeURIComponent(agentId) : "current"}`);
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

  // --- 14-day campaign (docs/CAMPAIGN-CONTRACT.md) -------------------------

  /**
   * `jobId` is set when a generation is already running for this agent, so a
   * reload can reattach instead of starting a second build.
   */
  campaign(agentId: string) {
    return request<{ campaign: Campaign | null; jobId: string | null; proposalJobId: string | null }>(
      campaignBase(agentId),
    );
  },

  /** Either `{jobId, status}` to poll, or the cached `{campaign, cached:true}`. */
  makeCampaign(
    agentId: string,
    body: { refresh?: boolean; settings?: Partial<CampaignSettings> } = {},
  ) {
    return request<CampaignBuild>(campaignBase(agentId), {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  saveDay(
    agentId: string,
    dayId: string,
    patch: Record<string, unknown>,
    expectedRevision: number,
  ) {
    return request<{ campaign: Campaign }>(
      `${campaignBase(agentId)}/days/${encodeURIComponent(dayId)}`,
      {
        method: "PUT",
        body: JSON.stringify({ ...patch, expectedRevision }),
      },
    );
  },

  /**
   * One route carries both records: no `placementId` sets the day's own
   * planned/done/skipped, a `placementId` sets that channel's manual post
   * status. They are the same kind of edit, so the contract keeps one route.
   */
  setDayStatus(
    agentId: string,
    dayId: string,
    status: CampaignDayStatus | PlacementStatus,
    placementId?: string,
  ) {
    return request<{ campaign: Campaign }>(
      `${campaignBase(agentId)}/days/${encodeURIComponent(dayId)}/status`,
      {
        method: "POST",
        body: JSON.stringify(
          placementId ? { status, placementId } : { status },
        ),
      },
    );
  },

  startPreview(agentId: string, dayId: string) {
    return request<{ jobId: string; status: string }>(
      `${campaignBase(agentId)}/days/${encodeURIComponent(dayId)}/preview`,
      { method: "POST", body: JSON.stringify({}) },
    );
  },

  preview(agentId: string, dayId: string) {
    return request<PreviewLookup>(
      `${campaignBase(agentId)}/days/${encodeURIComponent(dayId)}/preview`,
    );
  },

  addCheckpoint(
    agentId: string,
    body: { day: number; metrics: MetricRow[]; observations: string },
  ) {
    return request<{ campaign: Campaign; deltas: MetricDelta[] }>(
      `${campaignBase(agentId)}/checkpoints`,
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  makeProposal(agentId: string, day: number) {
    return request<CampaignBuild>(`${campaignBase(agentId)}/proposal`, {
      method: "POST",
      body: JSON.stringify({ day }),
    });
  },

  applyProposal(agentId: string, accepted: string[]) {
    return request<ProposalApply>(`${campaignBase(agentId)}/proposal/apply`, {
      method: "POST",
      body: JSON.stringify({ accepted }),
    });
  },

  dismissProposal(agentId: string) {
    return request<{ campaign: Campaign }>(`${campaignBase(agentId)}/proposal`, {
      method: "DELETE",
    });
  },

  /**
   * Change the schedule without regenerating: only settings and the derived
   * dates move, so saved day copy is kept. A rebuild would replace it.
   */
  saveSettings(agentId: string, settings: Partial<CampaignSettings>) {
    return request<{ campaign: Campaign }>(`${campaignBase(agentId)}/settings`, {
      method: "POST",
      body: JSON.stringify(settings),
    });
  },

  /** The campaign as a self-contained HTML page. */
  campaignExportUrl(agentId: string, download = false) {
    return `${campaignBase(agentId)}/export${download ? "?download=true" : ""}`;
  },

  // --- seven-day skill plan (docs/SKILLS-ORCHESTRATOR.md, ADR-006) ----------

  /** The stored plan, plus any generation running now so a reload can reattach. */
  skillCampaign(agentId: string) {
    return request<{
      campaign: SkillCampaign | null;
      jobId: string | null;
      jobStatus: string | null;
      imageJobId: string | null;
      imageJobStatus: string | null;
      imageDay: number | null;
      imagePieceId: string | null;
    }>(skillBase(agentId));
  },

  /**
   * Server-sent events for one run: `stage`, `context`, `outline`, `day`, `saved`,
   * `done`, `failed`. Everything before `saved` is a draft shown as it is written.
   */
  skillCampaignStreamUrl(agentId: string, jobId: string) {
    return `${skillBase(agentId)}/stream?jobId=${encodeURIComponent(jobId)}`;
  },

  /**
   * Either `{jobId, status}` to poll, or the cached `{campaign, cached:true}`.
   * Six to twelve model calls behind the job: minutes, not seconds.
   */
  makeSkillCampaign(
    agentId: string,
    body: { refresh?: boolean; channels?: string[]; objective?: string; startDate?: string } = {},
  ) {
    return request<
      | { jobId: string; status: string; mode?: string }
      | { campaign: SkillCampaign; status: string; cached: true }
    >(skillBase(agentId), { method: "POST", body: JSON.stringify(body) });
  },

  /** The plan as one self-contained HTML page. */
  skillCampaignExportUrl(agentId: string, download = false) {
    return `${skillBase(agentId)}/export${download ? "?download=true" : ""}`;
  },

  /** ZIP with calendar, day folders, captions, prompts, emails and generated assets. */
  skillCampaignKitUrl(agentId: string) {
    return `${skillBase(agentId)}/export?format=zip`;
  },

  /** Model-neutral image/video prompts, reel scripts, overlays and manifest. */
  skillCampaignPromptPackUrl(agentId: string) {
    return `${skillBase(agentId)}/export?format=prompts`;
  },

  makeSkillCampaignImage(
    agentId: string,
    day: number,
    body: { pieceId: string; refresh?: boolean; quality?: "low" | "medium" | "high" },
  ) {
    return request<
      | { jobId: string; status: string; reused?: boolean }
      | { campaign: SkillCampaign; asset: SkillGeneratedAsset; status: "done"; cached: true }
    >(`${skillBase(agentId)}/days/${day}/image`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  /**
   * Fill missing plan visuals. `leadOnly` asks for one visual per day, which is what the
   * automatic pass after a build does; the remaining pieces are generated one at a time.
   */
  makeSkillCampaignImages(
    agentId: string,
    body: { refresh?: boolean; leadOnly?: boolean; quality?: "low" | "medium" | "high" } = {},
  ) {
    return request<
      | { jobId: string; status: string; reused?: boolean }
      | { campaign: SkillCampaign; status: "done"; cached: true }
    >(`${skillBase(agentId)}/images`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
};

function campaignBase(agentId: string): string {
  return `/api/agents/${encodeURIComponent(agentId)}/campaign`;
}

function skillBase(agentId: string): string {
  return `/api/agents/${encodeURIComponent(agentId)}/skill-campaign`;
}

export { ApiError };
