"use client";

import { useMemo, useState } from "react";
import type { CSSProperties } from "react";
import { useWorkspace } from "./WorkspaceProvider";
import { patchRecord } from "@/lib/workspace-api";
import type { CreativeAsset } from "@/lib/workspace-types";

/**
 * The asset library.
 *
 * Every card is a stored `CreativeAsset`. Search and filters run over those
 * records; favourite, duplicate, new version and delete write through the
 * workspace API. "Download" saves the asset's own file or text when the
 * workspace has one — a remote URL is offered as a link, never proxied. The
 * ZIP export is served by the API from local files only.
 */

type Kind = CreativeAsset["kind"];
type Status = CreativeAsset["status"];

const KIND_LABEL: Record<Kind, string> = {
  design: "Design",
  image: "Image",
  video: "Video",
  copy: "Copy",
  website: "Website",
  print: "Print",
  presentation: "Presentation",
};

const KIND_ORDER: Kind[] = ["design", "image", "video", "copy", "website", "print", "presentation"];

const STATUS_STYLE: Record<Status, CSSProperties> = {
  ready: { background: "#e7f0e9", borderColor: "#a9c4b2", color: "#21492f" },
  draft: { background: "#f4f4f1", borderColor: "#dcded6", color: "#5d645c" },
  stale: { background: "#f6ecdc", borderColor: "#dcbf8f", color: "#6d4415" },
  failed: { background: "#f9eeec", borderColor: "#d6a9a1", color: "#8f2f24" },
};

const MIME: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
  gif: "image/gif",
  svg: "image/svg+xml",
  mp4: "video/mp4",
  webm: "video/webm",
  html: "text/html",
  txt: "text/plain",
  md: "text/markdown",
  json: "application/json",
};

function newId(prefix: string): string {
  const unique =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}-${unique}`;
}

function relTime(iso: string): string {
  const at = new Date(iso).getTime();
  if (Number.isNaN(at)) return "";
  const seconds = Math.round((Date.now() - at) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86_400) return `${Math.round(seconds / 3600)} h ago`;
  const days = Math.round(seconds / 86_400);
  if (days < 31) return `${days} d ago`;
  return new Date(at).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function safeFileName(name: string, fallback: string): string {
  const slug = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 60);
  return slug || fallback;
}

function extensionOf(url: string | null, kind: Kind): string {
  if (url) {
    const match = /\.([a-z0-9]{2,5})(?:[?#]|$)/i.exec(url.split("?")[0]);
    if (match) return match[1].toLowerCase();
  }
  return kind === "copy" ? "txt" : "html";
}

/**
 * Fetch the library ZIP as a Blob.
 *
 * The shared `workspaceRequest` parses JSON because every other route answers
 * JSON; this one needs the raw body. A JSON error body is surfaced verbatim,
 * and the one retry is kept for an HTML 5xx from Next's dev proxy.
 */
async function fetchZip(ids: string[], mode: string): Promise<Blob> {
  const query = ids.length ? `?ids=${encodeURIComponent(ids.join(","))}&mode=${mode}` : `?mode=${mode}`;
  const url = `/api/workspace/library/export${query}`;
  for (let attempt = 0; ; attempt += 1) {
    let response: Response;
    try {
      response = await fetch(url, { cache: "no-store" });
    } catch (err) {
      if (attempt === 0) {
        await new Promise((resolve) => setTimeout(resolve, 600));
        continue;
      }
      throw new Error(`The export request failed (${err instanceof Error ? err.message : "network error"}).`);
    }
    if (response.ok) {
      const type = response.headers.get("content-type") ?? "";
      if (!type.includes("application/json")) return response.blob();
      let detail = "The export did not produce a file.";
      try {
        detail = (JSON.parse(await response.text()) as { detail?: string }).detail ?? detail;
      } catch {
        // keep the default detail
      }
      throw new Error(detail);
    }
    const text = await response.text();
    let detail = `the server answered ${response.status}`;
    let parsed = false;
    try {
      detail = (JSON.parse(text) as { detail?: string }).detail ?? detail;
      parsed = true;
    } catch {
      detail = text.slice(0, 200) || detail;
    }
    if (attempt === 0 && response.status >= 500 && !parsed) {
      await new Promise((resolve) => setTimeout(resolve, 600));
      continue;
    }
    throw new Error(`The export failed: ${detail}`);
  }
}

function triggerDownload(blob: Blob, filename: string) {  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/** Text an asset can be saved as. HTML kinds keep their markup; others keep their words. */
function textPayload(asset: CreativeAsset): string {
  const htmlKinds: Kind[] = ["website", "design", "print", "presentation"];
  if (asset.kind === "copy" || !htmlKinds.includes(asset.kind)) {
    return `${asset.name}\n\n${asset.content}\n`;
  }
  return asset.content;
}

function lineageRoot(asset: CreativeAsset, all: CreativeAsset[]): string {
  if (!asset.sourceAssetId) return asset.id;
  let cursor = asset;
  const seen = new Set<string>([asset.id]);
  while (cursor.sourceAssetId && !seen.has(cursor.sourceAssetId)) {
    const parent = all.find((item) => item.id === cursor.sourceAssetId);
    if (!parent) return cursor.sourceAssetId;
    seen.add(parent.id);
    cursor = parent;
  }
  return cursor.id;
}

export function AssetLibrary() {
  const { state, mode, refresh, remove, save } = useWorkspace();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<Kind | "all">("all");
  const [status, setStatus] = useState<Status | "all">("all");
  const [property, setProperty] = useState<string>("all");
  const [campaign, setCampaign] = useState<string>("all");
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const [layout, setLayout] = useState<"grid" | "list">("grid");
  const [selected, setSelected] = useState<string | null>(null);
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  const assets = state.assets;
  const propertyName = (id: string | null) =>
    id ? state.properties.find((item) => item.id === id)?.address ?? "Property removed" : "";
  const campaignName = (id: string | null) =>
    id ? state.campaigns.find((item) => item.id === id)?.name ?? "Campaign removed" : "";
  const brandName = (id: string | null) =>
    id ? state.brandKits.find((item) => item.id === id)?.name ?? "Brand kit removed" : "No brand kit";

  const counts = useMemo(() => {
    const map = new Map<Kind, number>();
    assets.forEach((asset) => map.set(asset.kind, (map.get(asset.kind) ?? 0) + 1));
    return map;
  }, [assets]);

  const latestByLineage = useMemo(() => {
    const latest = new Map<string, number>();
    assets.forEach((asset) => {
      const root = lineageRoot(asset, assets);
      latest.set(root, Math.max(latest.get(root) ?? 0, asset.version ?? 1));
    });
    return latest;
  }, [assets]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return assets
      .filter((asset) => {
        if (kind !== "all" && asset.kind !== kind) return false;
        if (status !== "all" && asset.status !== status) return false;
        if (favoriteOnly && !asset.favorite) return false;
        if (property !== "all") {
          if (property === "none" ? asset.propertyId !== null : asset.propertyId !== property) return false;
        }
        if (campaign !== "all") {
          if (campaign === "none" ? asset.campaignId !== null : asset.campaignId !== campaign) return false;
        }
        if (needle) {
          const haystack = `${asset.name} ${asset.content} ${asset.kind} ${propertyName(asset.propertyId)} ${campaignName(asset.campaignId)}`.toLowerCase();
          if (!haystack.includes(needle)) return false;
        }
        return true;
      })
      .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assets, query, kind, status, favoriteOnly, property, campaign, state.properties, state.campaigns]);

  const pickedIds = Object.keys(picked).filter((id) => picked[id]);
  // A deleted asset must not leave a dead preview open; deriving it beats
  // resetting it from an effect after the delete already refreshed state.
  const selectedAsset = selected ? assets.find((asset) => asset.id === selected) ?? null : null;

  function clearFilters() {
    setQuery("");
    setKind("all");
    setStatus("all");
    setProperty("all");
    setCampaign("all");
    setFavoriteOnly(false);
  }

  async function toggleFavorite(asset: CreativeAsset) {
    try {
      setBusy(asset.id);
      await patchRecord<CreativeAsset>(mode, "assets", asset.id, { favorite: !asset.favorite });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The favourite could not be saved.");
    } finally {
      setBusy(null);
    }
  }

  async function duplicate(asset: CreativeAsset) {
    setBusy(asset.id);
    setError(null);
    try {
      const copy: CreativeAsset = {
        ...asset,
        id: newId("asset"),
        name: `${asset.name} (copy)`.slice(0, 160),
        status: "draft",
        favorite: false,
        sourceAssetId: asset.id,
        version: 1,
      };
      const saved = await save("assets", copy);
      setSelected(saved.id);
      setNotice("Duplicated as a new draft asset.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The asset could not be duplicated.");
    } finally {
      setBusy(null);
    }
  }

  async function newVersion(asset: CreativeAsset) {
    setBusy(asset.id);
    setError(null);
    try {
      const root = lineageRoot(asset, assets);
      const version = (latestByLineage.get(root) ?? asset.version ?? 1) + 1;
      const next: CreativeAsset = {
        ...asset,
        id: newId("asset"),
        name: `${asset.name} v${version}`.slice(0, 160),
        status: "draft",
        favorite: false,
        sourceAssetId: root === asset.id ? asset.id : root,
        version,
      };
      const saved = await save("assets", next);
      setSelected(saved.id);
      setNotice(`Saved as version ${version}. The earlier versions stay in the library.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The new version could not be saved.");
    } finally {
      setBusy(null);
    }
  }

  async function download(asset: CreativeAsset) {
    setError(null);
    const source = asset.url ?? asset.thumbnailUrl;
    if (source && source.startsWith("/media/")) {
      try {
        const response = await fetch(source, { cache: "no-store" });
        if (!response.ok) throw new Error(`the file answered ${response.status}`);
        const blob = await response.blob();
        const extension = extensionOf(source, asset.kind);
        triggerDownload(blob, `${safeFileName(asset.name, "asset")}.${extension}`);
        return;
      } catch (err) {
        setError(
          `The stored file could not be downloaded (${err instanceof Error ? err.message : "unknown"}); saving its text instead.`,
        );
      }
    } else if (source && /^https?:\/\//.test(source)) {
      // Never proxied: open the source link and let the person save it.
      window.open(source, "_blank", "noopener,noreferrer");
      setNotice("Opened the asset's external source in a new tab; this app does not copy remote files.");
      return;
    }
    const extension = extensionOf(null, asset.kind);
    const mime = MIME[extension] ?? "text/plain";
    triggerDownload(new Blob([textPayload(asset)], { type: `${mime};charset=utf-8` }), `${safeFileName(asset.name, "asset")}.${extension}`);
  }

  async function exportZip(ids: string[]) {
    setBusy("zip");
    setError(null);
    try {
      const blob = await fetchZip(ids, mode);
      const stamp = new Date().toISOString().slice(0, 10);
      triggerDownload(blob, `asset-library-${mode}-${stamp}.zip`);
      setNotice(`Exported ${ids.length ? `${ids.length} selected assets` : "the whole library"} as a ZIP.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The export failed.");
    } finally {
      setBusy(null);
    }
  }

  async function deleteAsset(asset: CreativeAsset) {
    setBusy(asset.id);
    setError(null);
    try {
      await remove("assets", asset.id);
      setConfirmDelete(null);
      setSelected(null);
      setNotice(`Deleted "${asset.name}".`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The asset could not be deleted.");
    } finally {
      setBusy(null);
    }
  }

  const openPreview = (asset: CreativeAsset) => setSelected(asset.id);

  return (
    <div style={{ maxWidth: 1180, margin: "0 auto", paddingBottom: 88 }}>
      <header style={styles.headRow}>
        <div>
          <p className="ws-overline">{mode === "demo" ? "Demo workspace · fictional" : "Library"}</p>
          <h1 style={styles.h1}>Asset library</h1>
          <p style={styles.lede}>
            Every design, photo, video and caption the workspace knows about, in one
            place. Favourite, duplicate, version and export — all stored records.
          </p>
        </div>
        <div style={styles.headActions}>
          <button
            type="button"
            className="ws-btn-quiet"
            onClick={() => void exportZip(pickedIds)}
            disabled={busy === "zip" || (!assets.length && !pickedIds.length)}
            title="ZIP of stored files; remote URLs are listed, never fetched"
          >
            {busy === "zip" ? "Packing…" : pickedIds.length ? `Export ${pickedIds.length} (ZIP)` : "Export all (ZIP)"}
          </button>
        </div>
      </header>

      {(error || notice) && (
        <div
          role={error ? "alert" : "status"}
          style={{
            ...styles.banner,
            borderColor: error ? "#d6a9a1" : "#b9cdbf",
            background: error ? "#f9eeec" : "#eef4ef",
            color: error ? "var(--ws-danger)" : "var(--ws-ink-soft)",
          }}
        >
          {error ?? notice}
          <button
            type="button"
            aria-label="Dismiss message"
            onClick={() => {
              setError(null);
              setNotice(null);
            }}
            style={styles.bannerClose}
          >
            ×
          </button>
        </div>
      )}

      <div style={styles.filterBar} aria-label="Library filters">
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search assets"
          aria-label="Search assets"
          style={{ ...styles.input, flex: "1 1 220px" }}
        />
        <select
          value={kind}
          onChange={(event) => setKind(event.target.value as Kind | "all")}
          aria-label="Filter by kind"
          className="ws-select"
          style={styles.selectSmall}
        >
          <option value="all">All kinds ({assets.length})</option>
          {KIND_ORDER.map((item) => (
            <option key={item} value={item}>
              {KIND_LABEL[item]} ({counts.get(item) ?? 0})
            </option>
          ))}
        </select>
        <select
          value={status}
          onChange={(event) => setStatus(event.target.value as Status | "all")}
          aria-label="Filter by status"
          className="ws-select"
          style={styles.selectSmall}
        >
          <option value="all">All statuses</option>
          <option value="ready">Ready</option>
          <option value="draft">Draft</option>
          <option value="stale">Stale</option>
          <option value="failed">Failed</option>
        </select>
        <select
          value={property}
          onChange={(event) => setProperty(event.target.value)}
          aria-label="Filter by property"
          className="ws-select"
          style={styles.selectSmall}
        >
          <option value="all">All properties</option>
          <option value="none">No property</option>
          {state.properties.map((item) => (
            <option key={item.id} value={item.id}>
              {item.address}
            </option>
          ))}
        </select>
        <select
          value={campaign}
          onChange={(event) => setCampaign(event.target.value)}
          aria-label="Filter by campaign"
          className="ws-select"
          style={styles.selectSmall}
        >
          <option value="all">All campaigns</option>
          <option value="none">No campaign</option>
          {state.campaigns.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <label style={styles.checkLabel}>
          <input type="checkbox" checked={favoriteOnly} onChange={(event) => setFavoriteOnly(event.target.checked)} />
          Favourites
        </label>
        <div style={styles.viewToggle} role="group" aria-label="Layout">
          <button
            type="button"
            onClick={() => setLayout("grid")}
            aria-pressed={layout === "grid"}
            style={layout === "grid" ? styles.toggleOn : styles.toggleOff}
          >
            Grid
          </button>
          <button
            type="button"
            onClick={() => setLayout("list")}
            aria-pressed={layout === "list"}
            style={layout === "list" ? styles.toggleOn : styles.toggleOff}
          >
            List
          </button>
        </div>
      </div>

      <div style={styles.resultMeta}>
        <span style={styles.small}>
          {filtered.length} of {assets.length} assets
          {pickedIds.length ? ` · ${pickedIds.length} selected` : ""}
        </span>
        {pickedIds.length > 0 && (
          <button type="button" style={styles.linkBtn} onClick={() => setPicked({})}>
            Clear selection
          </button>
        )}
        {(query || kind !== "all" || status !== "all" || property !== "all" || campaign !== "all" || favoriteOnly) && (
          <button type="button" style={styles.linkBtn} onClick={clearFilters}>
            Reset filters
          </button>
        )}
      </div>

      {assets.length === 0 ? (
        <p style={styles.empty}>
          Nothing in the library yet. Finish a design, photo edit or campaign and its
          asset will show up here automatically.
        </p>
      ) : filtered.length === 0 ? (
        <p style={styles.empty}>No asset matches these filters.</p>
      ) : layout === "grid" ? (
        <ul style={styles.grid}>
          {filtered.map((asset) => (
            <AssetCard
              key={asset.id}
              asset={asset}
              selected={selected === asset.id}
              picked={Boolean(picked[asset.id])}
              busy={busy === asset.id}
              isLatest={(latestByLineage.get(lineageRoot(asset, assets)) ?? asset.version) === asset.version}
              propertyLabel={propertyName(asset.propertyId)}
              campaignLabel={campaignName(asset.campaignId)}
              onOpen={() => openPreview(asset)}
              onPick={() => setPicked((old) => ({ ...old, [asset.id]: !old[asset.id] }))}
              onFavorite={() => void toggleFavorite(asset)}
            />
          ))}
        </ul>
      ) : (
        <div style={styles.table} role="table" aria-label="Assets">
          <div style={styles.tableHead} role="row">
            <span role="columnheader">Asset</span>
            <span role="columnheader">Kind</span>
            <span role="columnheader">Status</span>
            <span role="columnheader">Property</span>
            <span role="columnheader">Version</span>
            <span role="columnheader">Updated</span>
          </div>
          {filtered.map((asset) => (
            <button
              key={asset.id}
              type="button"
              role="row"
              onClick={() => openPreview(asset)}
              style={{ ...styles.tableRow, background: selected === asset.id ? "var(--ws-soft)" : "transparent" }}
            >
              <span role="cell" style={styles.tableName}>
                {asset.favorite ? "★ " : ""}
                {asset.name}
              </span>
              <span role="cell">{KIND_LABEL[asset.kind]}</span>
              <span role="cell">{asset.status}</span>
              <span role="cell" style={styles.muted}>{propertyName(asset.propertyId) || "—"}</span>
              <span role="cell" style={styles.muted}>v{asset.version}</span>
              <span role="cell" style={styles.muted}>{relTime(asset.updatedAt)}</span>
            </button>
          ))}
        </div>
      )}

      {selectedAsset && (
        <section style={styles.previewPanel} aria-label="Asset preview">
          <div style={styles.panelHead}>
            <div>
              <h2 style={styles.h2}>{selectedAsset.name}</h2>
              <p style={styles.small}>
                {KIND_LABEL[selectedAsset.kind]} · v{selectedAsset.version} · {selectedAsset.status} ·{" "}
                {brandName(selectedAsset.brandKitId)}
                {selectedAsset.isDemo ? " · fictional demo asset" : ""}
              </p>
            </div>
            <button type="button" style={styles.linkBtn} onClick={() => setSelected(null)}>
              Close
            </button>
          </div>
          <div style={styles.previewBody}>
            <AssetPreview asset={selectedAsset} />
            <div style={styles.previewSide}>
              <p style={styles.small}>
                {propertyName(selectedAsset.propertyId) || "No property"} ·{" "}
                {campaignName(selectedAsset.campaignId) || "No campaign"}
              </p>
              <p style={styles.small}>Updated {relTime(selectedAsset.updatedAt)}.</p>
              {selectedAsset.sourceAssetId && (
                <p style={styles.small}>
                  Derived from{" "}
                  <button
                    type="button"
                    style={styles.linkBtn}
                    onClick={() => {
                      const parent = assets.find((item) => item.id === selectedAsset.sourceAssetId);
                      if (parent) setSelected(parent.id);
                    }}
                  >
                    {assets.find((item) => item.id === selectedAsset.sourceAssetId)?.name ?? "an asset no longer in the library"}
                  </button>
                </p>
              )}
              {Array.isArray(selectedAsset.metadata?.versions) && (
                <p style={styles.small}>
                  {(selectedAsset.metadata.versions as unknown[]).length} recorded version
                  {(selectedAsset.metadata.versions as unknown[]).length === 1 ? "" : "s"} in this asset.
                </p>
              )}
              <div style={styles.previewActions}>
                <button type="button" className="ws-btn-quiet" onClick={() => void download(selectedAsset)}>
                  Download
                </button>
                <button
                  type="button"
                  className="ws-btn-quiet"
                  onClick={() => void toggleFavorite(selectedAsset)}
                  disabled={busy === selectedAsset.id}
                >
                  {selectedAsset.favorite ? "Remove favourite" : "Favourite"}
                </button>
                <button
                  type="button"
                  className="ws-btn-quiet"
                  onClick={() => void duplicate(selectedAsset)}
                  disabled={busy === selectedAsset.id}
                >
                  Duplicate
                </button>
                <button
                  type="button"
                  className="ws-btn-quiet"
                  onClick={() => void newVersion(selectedAsset)}
                  disabled={busy === selectedAsset.id}
                >
                  New version
                </button>
                <a
                  href={`/workspace/campaigns${mode === "demo" ? "?mode=demo" : ""}`}
                  className="ws-btn-quiet"
                  style={{ textDecoration: "none" }}
                >
                  Open campaigns
                </a>
              </div>
              {confirmDelete === selectedAsset.id ? (
                <div style={styles.confirmRow}>
                  <span style={styles.small}>Delete this asset? It cannot be recovered.</span>
                  <button
                    type="button"
                    style={styles.dangerBtn}
                    onClick={() => void deleteAsset(selectedAsset)}
                    disabled={busy === selectedAsset.id}
                  >
                    Yes, delete
                  </button>
                  <button type="button" className="ws-btn-quiet" onClick={() => setConfirmDelete(null)}>
                    Keep
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  style={styles.dangerBtn}
                  onClick={() => setConfirmDelete(selectedAsset.id)}
                >
                  Delete asset
                </button>
              )}
            </div>
          </div>
        </section>
      )}

      {!assets.length && mode === "live" && (
        <p style={{ ...styles.small, marginTop: 18 }}>
          Live assets arrive from completed campaign generations, design exports and photo
          edits. The demo workspace opens with a few if you want to try the controls:{" "}
          <a href="/demo" style={{ color: "var(--ws-accent)" }}>
            open the demo
          </a>
          .
        </p>
      )}
    </div>
  );
}

function AssetCard({
  asset,
  selected,
  picked,
  busy,
  isLatest,
  propertyLabel,
  campaignLabel,
  onOpen,
  onPick,
  onFavorite,
}: {
  asset: CreativeAsset;
  selected: boolean;
  picked: boolean;
  busy: boolean;
  isLatest: boolean;
  propertyLabel: string;
  campaignLabel: string;
  onOpen: () => void;
  onPick: () => void;
  onFavorite: () => void;
}) {
  const isImage = asset.kind === "image" || asset.kind === "design" || asset.kind === "print";
  const thumb = asset.thumbnailUrl ?? asset.url;
  return (
    <li
      style={{
        ...styles.card,
        borderColor: selected ? "var(--ws-accent)" : "var(--ws-line)",
        boxShadow: selected ? "0 0 0 1px var(--ws-accent)" : "none",
      }}
    >
      <div style={styles.cardMedia}>
        {thumb && isImage ? (
          // A stored SVG or photo; plain <img> keeps layout predictable.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={thumb} alt="" loading="lazy" style={styles.thumb} />
        ) : (
          <div style={styles.thumbFallback}>
            <span style={styles.thumbKind}>{KIND_LABEL[asset.kind]}</span>
            <span style={styles.thumbExcerpt}>{asset.content.slice(0, 120) || "No preview stored"}</span>
          </div>
        )}
        <button
          type="button"
          aria-label={`${asset.favorite ? "Remove" : "Add"} favourite for ${asset.name}`}
          aria-pressed={asset.favorite}
          onClick={onFavorite}
          disabled={busy}
          style={styles.star}
        >
          {asset.favorite ? "★" : "☆"}
        </button>
        <label style={styles.pickBox} title="Select for export">
          <input type="checkbox" checked={picked} onChange={onPick} aria-label={`Select ${asset.name} for export`} />
        </label>
      </div>
      <button type="button" onClick={onOpen} style={styles.cardBody}>
        <span style={styles.cardName}>{asset.name}</span>
        <span style={styles.small}>
          {KIND_LABEL[asset.kind]}
          {propertyLabel ? ` · ${propertyLabel}` : ""}
          {campaignLabel ? ` · ${campaignLabel}` : ""}
        </span>
        <span style={styles.cardFoot}>
          <span style={{ ...styles.statusChip, ...STATUS_STYLE[asset.status] }}>{asset.status}</span>
          <span style={styles.small}>
            v{asset.version}
            {!isLatest ? " (older)" : ""} · {relTime(asset.updatedAt)}
          </span>
        </span>
      </button>
    </li>
  );
}

function AssetPreview({ asset }: { asset: CreativeAsset }) {
  const source = asset.url ?? asset.thumbnailUrl;
  const isHtml = /^\s*</.test(asset.content || "") && (asset.kind === "design" || asset.kind === "website" || asset.kind === "print" || asset.kind === "presentation" || asset.kind === "image");
  if (asset.kind === "video" && source) {
    return (
      <video controls src={source} style={styles.media}>
        This video cannot be played in the browser.
      </video>
    );
  }
  if ((asset.kind === "image" || asset.kind === "print" || asset.kind === "design") && source && /\.(png|jpe?g|webp|gif|svg|avif)(\?|$)/i.test(source)) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={source} alt={asset.name} style={styles.media} />
    );
  }
  if (isHtml) {
    return (
      <iframe
        title={`${asset.name} preview`}
        sandbox=""
        srcDoc={asset.content}
        style={{ ...styles.media, height: 360, border: 0, background: "#fff" }}
      />
    );
  }
  return (
    <pre style={styles.contentPreview}>{asset.content || "This asset has no stored text or preview."}</pre>
  );
}

const styles: Record<string, CSSProperties> = {
  headRow: { display: "flex", flexWrap: "wrap", alignItems: "flex-end", justifyContent: "space-between", gap: 16 },
  h1: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 32, fontWeight: 400, letterSpacing: "-0.01em" },
  h2: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 18, fontWeight: 400 },
  lede: { margin: "8px 0 0", maxWidth: 580, color: "var(--ws-muted)", fontSize: 13, lineHeight: 1.6 },
  headActions: { display: "flex", flexWrap: "wrap", gap: 8 },
  banner: { display: "flex", alignItems: "center", gap: 10, marginTop: 14, border: "1px solid", borderRadius: 10, padding: "9px 12px", fontSize: 12.5, lineHeight: 1.5 },
  bannerClose: { marginLeft: "auto", border: 0, background: "none", color: "inherit", fontSize: 18, lineHeight: 1, cursor: "pointer" },
  filterBar: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, marginTop: 18, padding: 10, border: "1px solid var(--ws-line)", borderRadius: "var(--ws-radius)", background: "var(--ws-paper)" },
  input: { border: "1px solid var(--ws-line)", borderRadius: 9, background: "var(--ws-surface)", color: "var(--ws-ink)", padding: "8px 10px", fontSize: 12.5, outline: "none", minWidth: 0 },
  selectSmall: { width: "auto", minWidth: 118, fontSize: 12, padding: "7px 28px 7px 10px" },
  checkLabel: { display: "inline-flex", alignItems: "center", gap: 6, color: "var(--ws-ink-soft)", fontSize: 12 },
  viewToggle: { display: "inline-flex", border: "1px solid var(--ws-line)", borderRadius: 9, overflow: "hidden", marginLeft: "auto" },
  toggleOn: { border: 0, padding: "6px 12px", background: "var(--ws-ink)", color: "var(--ws-paper)", fontSize: 12 },
  toggleOff: { border: 0, padding: "6px 12px", background: "var(--ws-surface)", color: "var(--ws-ink-soft)", fontSize: 12 },
  resultMeta: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12, margin: "14px 2px 10px" },
  small: { margin: 0, color: "var(--ws-muted)", fontSize: 11.5, lineHeight: 1.55 },
  linkBtn: { border: 0, background: "none", color: "var(--ws-accent)", fontSize: 11.5, padding: 0, cursor: "pointer", textDecoration: "underline" },
  empty: { border: "1px dashed var(--ws-tan-deep)", borderRadius: "var(--ws-radius)", padding: "22px 18px", color: "var(--ws-muted)", fontSize: 12.5, lineHeight: 1.6 },
  grid: { listStyle: "none", margin: 0, padding: 0, display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))", gap: 14 },
  card: { display: "flex", flexDirection: "column", overflow: "hidden", border: "1px solid var(--ws-line)", borderRadius: "var(--ws-radius)", background: "var(--ws-surface)", minWidth: 0 },
  cardMedia: { position: "relative", height: 140, background: "var(--ws-tan)", overflow: "hidden" },
  thumb: { width: "100%", height: "100%", objectFit: "cover", display: "block" },
  thumbFallback: { display: "flex", height: "100%", flexDirection: "column", gap: 6, justifyContent: "center", padding: "12px 14px", background: "var(--ws-paper)" },
  thumbKind: { color: "var(--ws-muted)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.14em", textTransform: "uppercase" },
  thumbExcerpt: { color: "var(--ws-ink-soft)", fontFamily: "var(--ws-serif)", fontSize: 12.5, lineHeight: 1.45, display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" },
  star: { position: "absolute", top: 6, right: 6, border: "1px solid var(--ws-line)", borderRadius: 999, width: 26, height: 26, background: "rgb(255 255 255 / 90%)", color: "var(--ws-warn)", fontSize: 13, lineHeight: 1, cursor: "pointer" },
  pickBox: { position: "absolute", top: 8, left: 8, display: "inline-flex", padding: 3, borderRadius: 5, background: "rgb(255 255 255 / 90%)" },
  cardBody: { display: "flex", flexDirection: "column", gap: 4, border: 0, background: "none", padding: "11px 12px 12px", textAlign: "left", cursor: "pointer", color: "var(--ws-ink)" },
  cardName: { fontFamily: "var(--ws-serif)", fontSize: 14, lineHeight: 1.35, overflowWrap: "anywhere" },
  cardFoot: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginTop: 4 },
  statusChip: { display: "inline-flex", alignItems: "center", border: "1px solid", borderRadius: 999, padding: "1px 8px", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" },
  table: { border: "1px solid var(--ws-line)", borderRadius: "var(--ws-radius)", background: "var(--ws-surface)", overflow: "hidden" },
  tableHead: { display: "grid", gridTemplateColumns: "minmax(0, 2.4fr) 90px 90px minmax(0, 1.4fr) 60px 90px", gap: 8, padding: "8px 14px", background: "var(--ws-paper)", borderBottom: "1px solid var(--ws-line)", color: "var(--ws-muted)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.12em", textTransform: "uppercase" },
  tableRow: { display: "grid", gridTemplateColumns: "minmax(0, 2.4fr) 90px 90px minmax(0, 1.4fr) 60px 90px", gap: 8, alignItems: "center", width: "100%", border: 0, borderBottom: "1px solid var(--ws-line)", padding: "10px 14px", textAlign: "left", fontSize: 12, color: "var(--ws-ink)", cursor: "pointer" },
  tableName: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  muted: { color: "var(--ws-muted)", fontSize: 11.5 },
  previewPanel: { marginTop: 22, border: "1px solid var(--ws-line)", borderRadius: "var(--ws-radius)", background: "var(--ws-surface)", overflow: "hidden" },
  panelHead: { display: "flex", flexWrap: "wrap", alignItems: "flex-start", justifyContent: "space-between", gap: 10, padding: "14px 16px 10px" },
  previewBody: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16, padding: "0 16px 16px" },
  previewSide: { display: "grid", gap: 8, alignContent: "start" },
  previewActions: { display: "flex", flexWrap: "wrap", gap: 8, marginTop: 4 },
  media: { width: "100%", maxHeight: 360, objectFit: "contain", borderRadius: 10, background: "var(--ws-paper)" },
  contentPreview: { margin: 0, maxHeight: 360, overflow: "auto", border: "1px solid var(--ws-line)", borderRadius: 10, background: "var(--ws-paper)", padding: 14, fontFamily: "var(--ws-sans)", fontSize: 12.5, lineHeight: 1.6, whiteSpace: "pre-wrap", color: "var(--ws-ink-soft)" },
  confirmRow: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 },
  dangerBtn: { border: "1px solid #d6a9a1", borderRadius: 9, background: "#fbf4f2", color: "var(--ws-danger)", padding: "8px 12px", fontSize: 12.5, cursor: "pointer", justifySelf: "start" },
};

export default AssetLibrary;
