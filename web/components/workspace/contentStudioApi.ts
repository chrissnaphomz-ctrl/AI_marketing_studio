/**
 * Typed client for `/api/workspace/content` — the property, copy and website
 * tools owned by this studio.
 *
 * JSON calls go through `request` from `lib/api` so they inherit the one
 * proxy-retry rule in there. A photo upload is multipart, which that wrapper
 * forces onto `Content-Type: application/json`, so the upload is a plain
 * `fetch` and keeps the same retry for a non-JSON 5xx (uvicorn --reload drops
 * in-flight sockets and Next answers its own plain-text error page).
 *
 * Nothing here writes workspace records: the components save through
 * `useWorkspace().save`, which is the single path the foundation owns.
 */

import { request } from "@/lib/api";
import type { WorkspaceMode, WorkspacePhoto } from "@/lib/workspace-types";

export type ContentChannel = {
  id: string;
  label: string;
  limit: number;
  format: string;
};

export type ContentCatalog = {
  channels: ContentChannel[];
  languages: Array<{ id: "en" | "es"; label: string }>;
  themes: Array<{ id: string; label: string; blurb: string }>;
};

export type CopyValidation = {
  ok: boolean;
  issues: Array<{
    level: "error" | "warn" | "info";
    message: string;
    category?: string;
    phrase?: string;
    excerpt?: string;
  }>;
};

export type CopyItem = {
  channel: string;
  language: "en" | "es";
  headline: string;
  body: string;
  source: "template" | "ai" | "edited";
  notes: string[];
  model: string | null;
  edits: Array<{ original: string; replacement: string; category: string; reason: string }>;
  characterCount: number;
  characterLimit: number | null;
  overLimit: boolean;
  validation: CopyValidation;
  /** AI only: the unaudited draft, kept for the audit diff. */
  draft?: string;
  audited?: boolean;
};

export type FactsResult = {
  propertyId: string;
  profile: {
    address: string;
    city: string;
    state: string;
    status: string;
    price: number | null;
    priceText: string;
    beds: number | null;
    baths: number | null;
    sqft: number | null;
    pricePerSqft: number | null;
    photos: number;
    isDemo: boolean;
  };
  verified: Array<{ label: string; value: string; source: string; note?: string | null }>;
  missing: Array<{ field: string; label: string; why: string; blocks: string[] }>;
  warnings: Array<{ level: string; message: string }>;
  recommendations: Array<{ title: string; detail: string; unblocks: string[] }>;
  comparisons: Array<{
    kind: string;
    sampleSize: number;
    median?: number;
    deltaPct?: number;
    message: string;
  }>;
  channels: Record<string, { label: string; ready: boolean; warnings: string[] }>;
  announcement: {
    ok: boolean;
    hasTime: boolean;
    value: string | null;
    issues: Array<{ level: string; message: string }>;
  };
  hasCopyFacts: boolean;
};

export type SiteResult = {
  html: string;
  warnings: string[];
  photos: number;
  theme: string;
  kind: string;
  language: string;
};

type ContentBody = Record<string, unknown>;

function contentPath(path: string, mode: WorkspaceMode): string {
  const separator = path.includes("?") ? "&" : "?";
  return `/api/workspace/content${path}${separator}mode=${mode}`;
}

export function contentRequest<T>(
  path: string,
  mode: WorkspaceMode,
  init?: RequestInit,
): Promise<T> {
  return request<T>(contentPath(path, mode), {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
}

export const contentApi = {
  catalog(mode: WorkspaceMode) {
    return contentRequest<ContentCatalog>("/catalog", mode);
  },
  facts(mode: WorkspaceMode, body: ContentBody) {
    return contentRequest<FactsResult>("/facts", mode, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  announcement(mode: WorkspaceMode, openHouse: string | null) {
    return contentRequest<{
      ok: boolean;
      hasTime: boolean;
      value: string | null;
      issues: Array<{ level: string; message: string }>;
    }>("/announcement", mode, {
      method: "POST",
      body: JSON.stringify({ openHouse }),
    });
  },
  templates(
    mode: WorkspaceMode,
    body: {
      property: unknown;
      channels: string[];
      languages: string[];
      portfolio?: unknown[];
      brandKit?: unknown;
      agent?: unknown;
    },
  ) {
    return contentRequest<{ items: CopyItem[]; facts: FactsResult }>("/copy/templates", mode, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  ai(
    mode: WorkspaceMode,
    body: {
      property: unknown;
      channel: string;
      language: string;
      brandKit?: unknown;
      agent?: unknown;
      instructions?: string;
      useAI: true;
    },
  ) {
    return contentRequest<CopyItem>("/copy/ai", mode, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  site(
    mode: WorkspaceMode,
    body: {
      kind: "property" | "agent";
      theme: string;
      language: "en" | "es";
      property: unknown;
      properties?: unknown[];
      brandKit?: unknown;
      agent?: unknown;
      siteCopy?: { headline?: string; intro?: string; about?: string };
    },
  ) {
    return contentRequest<SiteResult>("/site", mode, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
};

/** Multipart upload. Resolves to the WorkspacePhoto the record should hold. */
export async function uploadPropertyPhoto(
  mode: WorkspaceMode,
  propertyId: string,
  file: File,
): Promise<WorkspacePhoto & { width: number; height: number; bytes: number; note: string }> {
  const body = new FormData();
  body.append("file", file, file.name);
  const url = contentPath(`/photos?propertyId=${encodeURIComponent(propertyId)}`, mode);
  let response: Response;
  try {
    response = await fetch(url, { method: "POST", body, cache: "no-store" });
  } catch (err) {
    throw new Error(`the app server is unreachable (${(err as Error).message})`);
  }
  const text = await response.text();
  let payload: unknown = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = (payload as { detail?: string } | null)?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `the upload failed (${response.status})`,
    );
  }
  if (!payload) throw new Error("the upload returned an unreadable reply");
  return payload as WorkspacePhoto & { width: number; height: number; bytes: number; note: string };
}

export async function deletePropertyPhoto(
  mode: WorkspaceMode,
  propertyId: string,
  photoId: string,
): Promise<void> {
  await contentRequest<{ ok: boolean }>(
    `/photos/${encodeURIComponent(photoId)}?propertyId=${encodeURIComponent(propertyId)}`,
    mode,
    { method: "DELETE" },
  );
}

/** The exported page as a Blob, so the browser download keeps no intermediate file. */
export async function exportSite(
  mode: WorkspaceMode,
  body: {
    kind: "property" | "agent";
    theme: string;
    language: "en" | "es";
    property: unknown;
    properties?: unknown[];
    brandKit?: unknown;
    agent?: unknown;
    siteCopy?: { headline?: string; intro?: string; about?: string };
  },
): Promise<{ blob: Blob; filename: string; embeddedImages: number }> {
  const response = await fetch(contentPath("/site/export", mode), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const text = await response.text();
    let detail = `the export failed (${response.status})`;
    try {
      const parsed = JSON.parse(text) as { detail?: string };
      if (typeof parsed.detail === "string") detail = parsed.detail;
    } catch {
      // A non-JSON body is Next's proxy page; the status is all there is.
    }
    throw new Error(detail);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="([^"]+)".*/.exec(disposition);
  return {
    blob: await response.blob(),
    filename: match?.[1] ?? "property-site.html",
    embeddedImages: Number(response.headers.get("X-Embedded-Images") ?? "0") || 0,
  };
}

export type { WorkspaceMode };
