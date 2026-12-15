"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useWorkspace } from "./WorkspaceProvider";
import type {
  CreativeAsset,
  WorkspacePhoto,
  WorkspaceProperty,
  WorkspaceState,
} from "@/lib/workspace-types";

/**
 * The dashboard.
 *
 * Three studio cards, then real activity. Every name, number and status here is
 * read from the workspace state; a missing fact prints as a word or a dash,
 * never as a zero, and nothing is invented to fill a card.
 */

// Slugs match `WorkspaceTool.tsx` (`WORKSPACE_TOOLS`); `/properties` is the
// legacy MLS lookup and is deliberately separate from the property studio.
const TOOL = {
  home: "/workspace",
  brand: "/workspace/brand",
  property: "/workspace/properties",
  design: "/workspace/design",
  photos: "/workspace/photos",
  video: "/workspace/video",
  campaign: "/workspace/campaigns",
  calendar: "/workspace/calendar",
  library: "/workspace/assets",
  properties: "/properties",
} as const;

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

function moneyText(value: number | null): string {
  return value === null || value === undefined ? "Price not listed" : money.format(value);
}

/** A fact that is genuinely absent is a dash, never a 0. */
function fact(value: number | null, suffix = ""): string {
  return value === null || value === undefined
    ? "—"
    : `${value.toLocaleString()}${suffix}`;
}

function dateText(iso: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  return at.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

function relativeTime(iso: string): string {
  const at = new Date(iso).getTime();
  if (Number.isNaN(at)) return "";
  const seconds = Math.round((Date.now() - at) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days} d ago`;
  return dateText(iso);
}

function photoUrl(photo: WorkspacePhoto | undefined): string | null {
  if (!photo) return null;
  return photo.editedUrl ?? photo.url ?? photo.originalUrl ?? null;
}

function firstName(name: string): string {
  return name.trim().split(/\s+/)[0] ?? name;
}

export function WorkspaceDashboard() {
  const { state, loading, mode, activePropertyId } = useWorkspace();

  function withMode(href: string): string {
    if (mode !== "demo" || !href.startsWith("/workspace")) return href;
    return `${href}${href.includes("?") ? "&" : "?"}mode=demo`;
  }

  if (loading) return <DashboardSkeleton />;

  const property =
    state.properties.find((item) => item.id === activePropertyId) ??
    state.properties[0] ??
    null;
  const brand =
    state.brandKits.find((kit) => kit.id === state.activeBrandKitId) ??
    state.brandKits[0] ??
    null;

  return (
    <div className="ws-dash">
      <header className="ws-dash-head">
        <p className="ws-overline">
          {mode === "demo" ? "Demo workspace · fictional data" : "Agent workspace"}
        </p>
        <h1>
          {state.agent ? `Welcome back, ${firstName(state.agent.name)}.` : "Your studio, ready."}{" "}
          {property ? (
            <>
              <em>{property.address}</em> is in focus.
            </>
          ) : (
            "Add a property to begin."
          )}
        </h1>
        <p className="ws-dash-lede">
          {mode === "demo"
            ? "Everything here is fictional sample content. Nothing leaves this machine: no MLS, research or model call is made, and every asset is a local template render."
            : "Brand, property and creative live here. Pick a studio to start — everything saves against the property and brand selected in the sidebar."}
        </p>
      </header>

      <section className="ws-section" aria-labelledby="ws-studios-heading">
        <div className="ws-section-head">
          <h2 id="ws-studios-heading">Your studios</h2>
          <p>Three places to start a launch.</p>
        </div>

        <div className="ws-studios">
          {/* ------------------------------------------------------- brand */}
          <article className="ws-studio">
            <div aria-hidden>
              {brand ? (
                <div className="ws-brand-preview">
                  <div className="ws-brand-swatches">
                    <span
                      className="ws-swatch"
                      style={{ background: brand.primary }}
                      title={`Primary ${brand.primary}`}
                    />
                    <span
                      className="ws-swatch"
                      style={{ background: brand.secondary }}
                      title={`Secondary ${brand.secondary}`}
                    />
                    <span
                      className="ws-swatch"
                      style={{ background: brand.accent }}
                      title={`Accent ${brand.accent}`}
                    />
                  </div>
                  <div className="ws-brand-type">
                    <span className="ws-type-sample" style={{ color: brand.primary }}>
                      Aa
                    </span>
                    <span className="ws-type-text">
                      {brand.headingFont}
                      <br />
                      {brand.bodyFont}
                    </span>
                  </div>
                  <p className="ws-brand-tagline">
                    {brand.tagline || "No tagline yet"}
                  </p>
                </div>
              ) : (
                <div className="ws-empty-preview">
                  <strong>No brand kit yet</strong>
                  <span>
                    Name the direction, choose three colours and a tagline. The
                    kit colours every design, site and campaign.
                  </span>
                </div>
              )}
            </div>
            <div className="ws-studio-body">
              <div className="ws-studio-kind">Brand</div>
              <h3 className="ws-studio-title">
                <Link href={withMode(TOOL.brand)}>Brand studio</Link>
              </h3>
              <p className="ws-studio-desc">
                {brand
                  ? [brand.name, brand.direction, brand.tone && `${brand.tone} voice`]
                      .filter(Boolean)
                      .join(" · ")
                  : "Build the colour, type and voice every asset inherits."}
              </p>
            </div>
            <div className="ws-studio-foot">
              <Link href={withMode(TOOL.brand)}>
                {brand ? "Edit the brand" : "Create a brand kit"}
              </Link>
              <span className="ws-foot-meta">
                {state.brandKits.length === 1
                  ? "1 kit"
                  : `${state.brandKits.length} kits`}
              </span>
            </div>
          </article>

          {/* ---------------------------------------------------- property */}
          <article className="ws-studio">
            <div aria-hidden>
              {property ? (
                <div className="ws-prop-preview">
                  {photoUrl(property.photos[0]) ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={photoUrl(property.photos[0]) ?? ""} alt="" />
                  ) : (
                    <div className="ws-property-media-empty">No photo on record</div>
                  )}
                  <span className="ws-prop-price">{moneyText(property.price)}</span>
                </div>
              ) : (
                <div className="ws-empty-preview">
                  <strong>No property yet</strong>
                  <span>
                    Pull a live listing through the MLS lookup, then edit its
                    photo set here.
                  </span>
                </div>
              )}
            </div>
            <div className="ws-studio-body">
              <div className="ws-studio-kind">Property</div>
              <h3 className="ws-studio-title">
                <Link href={withMode(TOOL.property)}>Property studio</Link>
              </h3>
              {property ? (
                <>
                  <p className="ws-studio-desc">
                    {[property.city, property.state].filter(Boolean).join(", ") ||
                      "Location not on record"}
                    {property.openHouse ? ` · Open house ${property.openHouse}` : ""}
                  </p>
                  <ul className="ws-prop-facts">
                    <li>
                      <b>{fact(property.beds)}</b> bd
                    </li>
                    <li>
                      <b>{fact(property.baths)}</b> ba
                    </li>
                    <li>
                      <b>{fact(property.sqft, " sqft")}</b>
                    </li>
                    <li>
                      <b>{property.photos.length}</b>{" "}
                      {property.photos.length === 1 ? "photo" : "photos"}
                    </li>
                  </ul>
                </>
              ) : (
                <p className="ws-studio-desc">
                  One listing becomes photos, copy, a site and a campaign.
                </p>
              )}
            </div>
            <div className="ws-studio-foot">
              <Link href={withMode(TOOL.property)}>
                {property ? "Open the property" : "Add a property"}
              </Link>
              <Link href={TOOL.properties} className="ws-foot-meta">
                MLS lookup →
              </Link>
            </div>
          </article>

          {/* ---------------------------------------------------- creative */}
          <article className="ws-studio">
            <div aria-hidden>
              <CreativePreview property={property} assets={state.assets} />
            </div>
            <div className="ws-studio-body">
              <div className="ws-studio-kind">Creative</div>
              <h3 className="ws-studio-title">
                <Link href={withMode(TOOL.campaign)}>Campaign studio</Link>
              </h3>
              <p className="ws-studio-desc">{describeCampaigns(state)}</p>
            </div>
            <div className="ws-studio-foot">
              <Link href={withMode(TOOL.campaign)}>
                {state.campaigns.length > 0 ? "Open campaigns" : "Start a campaign"}
              </Link>
              <Link href={withMode(TOOL.library)} className="ws-foot-meta">
                Asset library →
              </Link>
            </div>
          </article>
        </div>
      </section>

      <Activity state={state} withMode={withMode} />

      <div className="ws-note">
        {mode === "demo" ? (
          <>
            <span>
              Demo workspace. Properties, photos, campaigns and calendar entries
              here are fictional and labelled as such; previews and exports come
              from local template renders, not a live model.
            </span>
            <Link href={TOOL.home}>Back to live data →</Link>
          </>
        ) : (
          <>
            <span>
              New to the studio? Open a fully fictional demo to see every
              surface populated before you pull a real listing.
            </span>
            <Link href="/demo">Open the demo workspace →</Link>
          </>
        )}
      </div>
    </div>
  );
}

function describeCampaigns(state: WorkspaceState): string {
  if (state.campaigns.length === 0) {
    return "One brief becomes designs, social copy, a landing page and a reel across a schedule.";
  }
  const ready = state.campaigns.filter((campaign) => campaign.status === "ready").length;
  const partial = state.campaigns.filter(
    (campaign) => campaign.status === "partial" || campaign.status === "generating",
  ).length;
  const usable = state.assets.filter(
    (asset) => asset.status === "ready" || asset.status === "draft",
  ).length;
  const parts = [
    `${state.campaigns.length} ${state.campaigns.length === 1 ? "campaign" : "campaigns"}`,
  ];
  if (ready > 0) parts.push(`${ready} ready`);
  if (partial > 0) parts.push(`${partial} in progress`);
  parts.push(usable === 1 ? "1 asset" : `${usable} assets`);
  return parts.join(" · ");
}

/** The property's own photos and the newest real assets; placeholders after. */
function CreativePreview({
  property,
  assets,
}: {
  property: WorkspaceProperty | null;
  assets: CreativeAsset[];
}) {
  const cells = useMemo(() => {
    const out: Array<{ key: string; node: React.ReactNode }> = [];

    // A campaign video is the strongest proof the studio works, so it leads.
    const video = assets.find((asset) => asset.kind === "video" && asset.url);
    if (video?.url) {
      out.push({
        key: video.id,
        node: (
          <video
            src={video.url}
            muted
            loop
            autoPlay
            playsInline
            preload="metadata"
            style={{ height: "100%", width: "100%", objectFit: "cover" }}
          />
        ),
      });
    }

    const newest = [...assets]
      .filter((asset) => asset.thumbnailUrl)
      .sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1));

    for (const asset of newest) {
      if (out.length >= 4) break;
      if (out.some((cell) => cell.key === asset.id)) continue;
      out.push({
        key: asset.id,
        node: (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={asset.thumbnailUrl ?? ""} alt="" />
        ),
      });
    }

    for (const photo of property?.photos ?? []) {
      if (out.length >= 4) break;
      const url = photoUrl(photo);
      if (!url) continue;
      out.push({
        key: photo.id,
        node: (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={url} alt="" />
        ),
      });
    }
    return out;
  }, [assets, property]);

  const labels = ["Reel", "Post", "Site", "Print"];

  return (
    <div className="ws-creative-grid">
      {Array.from({ length: 4 }).map((_, index) => {
        const cell = cells[index];
        return (
          <div
            key={cell?.key ?? `placeholder-${index}`}
            className="ws-creative-cell"
          >
            {cell ? (
              cell.node
            ) : (
              <span className="ws-creative-placeholder">{labels[index]}</span>
            )}
          </div>
        );
      })}
    </div>
  );
}

type ActivityKind = "Property" | "Brand" | "Campaign" | "Asset" | "Calendar";

type ActivityRow = {
  id: string;
  kind: ActivityKind;
  title: string;
  detail: string;
  href: string;
  /** Sort key; empty when the record carries no timestamp. */
  at: string;
  when: string;
};

/**
 * Activity is the records the workspace actually holds, newest first by their
 * own `updatedAt`. There is no fabricated "viewed" or "synced" entry.
 */
function Activity({
  state,
  withMode,
}: {
  state: WorkspaceState;
  withMode: (href: string) => string;
}) {
  const rows = useMemo<ActivityRow[]>(() => {
    const collected: ActivityRow[] = [];

    for (const kit of state.brandKits) {
      collected.push({
        id: kit.id,
        kind: "Brand",
        title: kit.name,
        detail: kit.direction || "Brand kit",
        href: TOOL.brand,
        at: kit.updatedAt,
        when: relativeTime(kit.updatedAt),
      });
    }
    for (const campaign of state.campaigns) {
      collected.push({
        id: campaign.id,
        kind: "Campaign",
        title: campaign.name,
        detail: campaign.status,
        href: TOOL.campaign,
        at: campaign.updatedAt,
        when: relativeTime(campaign.updatedAt),
      });
    }
    for (const asset of state.assets) {
      collected.push({
        id: asset.id,
        kind: "Asset",
        title: asset.name,
        detail: `${asset.kind} · ${asset.status}`,
        href:
          asset.kind === "video"
            ? TOOL.video
            : asset.kind === "image"
              ? TOOL.photos
              : asset.kind === "design"
                ? TOOL.design
                : TOOL.library,
        at: asset.updatedAt,
        when: relativeTime(asset.updatedAt),
      });
    }
    for (const event of state.events) {
      collected.push({
        id: event.id,
        kind: "Calendar",
        title: event.title,
        detail: `${event.channel} · ${event.status.replaceAll("_", " ")}`,
        href: TOOL.calendar,
        at: event.date ? `${event.date}T00:00:00` : "",
        when: event.date ? dateText(event.date) : "Unscheduled",
      });
    }
    // Properties have no timestamp in the contract, so they keep store order
    // and sort after the records that do — never a made-up "updated" time.
    return collected.sort((a, b) => {
      if (a.at && b.at) return a.at < b.at ? 1 : -1;
      if (a.at) return -1;
      if (b.at) return 1;
      return 0;
    });
  }, [state]);

  const total =
    state.properties.length +
    state.brandKits.length +
    state.campaigns.length +
    state.assets.length +
    state.events.length;

  return (
    <section className="ws-section" aria-labelledby="ws-activity-heading">
      <div className="ws-section-head">
        <h2 id="ws-activity-heading">Recent activity</h2>
        <p>
          {total === 0
            ? "Nothing saved yet."
            : `${total} ${total === 1 ? "record" : "records"} in this workspace`}
        </p>
      </div>

      <div className="ws-activity">
        {state.properties.length > 0 && (
          <div className="ws-activity-group">Properties</div>
        )}
        {state.properties.map((property) => (
          <Link
            key={`property-${property.id}`}
            href={withMode(
              property.listingId ? `/l/${property.listingId}` : TOOL.property,
            )}
            className="ws-activity-row"
          >
            <span className="ws-activity-kind">Property</span>
            <span className="ws-activity-title">
              {property.address}
              <span className="ws-activity-detail">
                {[property.status, property.isDemo ? "demo" : null]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </span>
            <span className="ws-activity-when">
              {property.listingId ? `MLS ${property.listingId}` : "Local"}
            </span>
          </Link>
        ))}

        {rows.length > 0 && <div className="ws-activity-group">Recent changes</div>}
        {rows.slice(0, 10).map((row) => (
          <Link
            key={`${row.kind}-${row.id}`}
            href={withMode(row.href)}
            className="ws-activity-row"
          >
            <span className="ws-activity-kind">{row.kind}</span>
            <span className="ws-activity-title">
              {row.title}
              <span className="ws-activity-detail">{row.detail}</span>
            </span>
            <span className="ws-activity-when">{row.when}</span>
          </Link>
        ))}

        {total === 0 && (
          <div className="ws-activity-empty">
            Nothing has been created in this workspace yet. Pull a property
            through the MLS lookup, or create a brand kit — both appear here as
            you work.
          </div>
        )}
      </div>
    </section>
  );
}

function DashboardSkeleton() {
  return (
    <div className="ws-skel" role="status" aria-label="Opening your workspace">
      <div className="ws-skel-bar short" />
      <div className="ws-skel-bar long" />
      <div className="ws-skel-grid">
        <div className="ws-skel-card" />
        <div className="ws-skel-card" />
        <div className="ws-skel-card" />
      </div>
    </div>
  );
}
