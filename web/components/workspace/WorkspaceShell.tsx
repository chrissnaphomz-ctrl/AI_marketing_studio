"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useWorkspace } from "./WorkspaceProvider";
import { SnappyAssistant } from "./SnappyAssistant";
import type { WorkspaceProperty } from "@/lib/workspace-types";

/**
 * The workspace frame: property-first sidebar, globally reachable search and
 * create actions, and the page slot.
 *
 * Everything rendered here comes from `useWorkspace()`. Counts, statuses and
 * activity are read from the workspace state; nothing is invented, and a null
 * fact is left as a null fact instead of becoming a zero.
 */

// Tool routes live in `WorkspaceTool.tsx` (`WORKSPACE_TOOLS`); keep every href
// in one table so a slug change is a one-line edit and no link is spelled
// inline. `/properties` is the legacy MLS lookup, not the property studio.
const TOOLS = {
  home: "/workspace",
  brand: "/workspace/brand",
  agent: "/workspace/agent",
  property: "/workspace/properties",
  content: "/workspace/content",
  website: "/workspace/websites",
  design: "/workspace/design",
  photos: "/workspace/photos",
  video: "/workspace/video",
  campaign: "/workspace/campaigns",
  calendar: "/workspace/calendar",
  library: "/workspace/assets",
  insights: "/workspace/insights",
  presentation: "/workspace/presentation",
  demoGuide: "/workspace/tour",
  // Surfaces that already exist outside the workspace.
  properties: "/properties",
  profile: "/profile",
} as const;

type IconName =
  | "home"
  | "brand"
  | "agent"
  | "property"
  | "content"
  | "website"
  | "design"
  | "photos"
  | "video"
  | "campaign"
  | "calendar"
  | "library"
  | "insights"
  | "search"
  | "plus"
  | "menu"
  | "chevron"
  | "mls"
  | "presentation"
  | "tour";

function Icon({ name, size = 15 }: { name: IconName; size?: number }) {
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.35,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  switch (name) {
    case "home":
      return (
        <svg {...common}>
          <path d="M2.5 7.2 8 2.5l5.5 4.7" />
          <path d="M4 6.8v6.2h8V6.8" />
        </svg>
      );
    case "brand":
      return (
        <svg {...common}>
          <circle cx="8" cy="8" r="5.4" />
          <path d="M8 2.6v10.8M2.6 8h10.8" />
        </svg>
      );
    case "agent":
      return (
        <svg {...common}>
          <circle cx="8" cy="5.6" r="2.6" />
          <path d="M3.2 13.2c.7-2.3 2.5-3.5 4.8-3.5s4.1 1.2 4.8 3.5" />
        </svg>
      );
    case "property":
      return (
        <svg {...common}>
          <path d="M2.6 13.4V6l5.4-3.4L13.4 6v7.4" />
          <path d="M6.4 13.4V9.6h3.2v3.8" />
        </svg>
      );
    case "content":
      return (
        <svg {...common}>
          <path d="M3 2.8h10v10.4H3z" />
          <path d="M5.4 6h5.2M5.4 8.2h5.2M5.4 10.4h3.2" />
        </svg>
      );
    case "website":
      return (
        <svg {...common}>
          <rect x="2.4" y="3.2" width="11.2" height="9.6" rx="1.2" />
          <path d="M2.4 6h11.2M5 3.2v2.8" />
        </svg>
      );
    case "design":
      return (
        <svg {...common}>
          <path d="M8 2.6 13 8l-5 5.4L3 8z" />
        </svg>
      );
    case "photos":
      return (
        <svg {...common}>
          <rect x="2.2" y="3.6" width="11.6" height="8.8" rx="1.3" />
          <circle cx="6" cy="6.9" r="1.1" />
          <path d="m3.4 11.4 3.2-2.9 2.6 2.2 1.7-1.5 1.9 1.7" />
        </svg>
      );
    case "video":
      return (
        <svg {...common}>
          <rect x="2.2" y="4" width="8" height="8" rx="1.3" />
          <path d="m10.2 7.2 3.6-2.2v6l-3.6-2.2" />
        </svg>
      );
    case "campaign":
      return (
        <svg {...common}>
          <path d="M3 6.2 11.6 3v10L3 9.8z" />
          <path d="M4.6 9.9v3.3h2.2" />
        </svg>
      );
    case "calendar":
      return (
        <svg {...common}>
          <rect x="2.6" y="3.6" width="10.8" height="9.6" rx="1.2" />
          <path d="M2.6 6.4h10.8M5.6 2.4v2.6M10.4 2.4v2.6" />
        </svg>
      );
    case "library":
      return (
        <svg {...common}>
          <rect x="2.6" y="2.8" width="4.6" height="10.4" rx="1" />
          <rect x="8.8" y="2.8" width="4.6" height="10.4" rx="1" />
        </svg>
      );
    case "insights":
      return (
        <svg {...common}>
          <path d="M2.8 13.2V6.6M6.8 13.2V3.4M10.8 13.2V8.4M14 13.2h-12" />
        </svg>
      );
    case "search":
      return (
        <svg {...common}>
          <circle cx="7.2" cy="7.2" r="3.9" />
          <path d="m10.2 10.2 3 3" />
        </svg>
      );
    case "plus":
      return (
        <svg {...common}>
          <path d="M8 3.4v9.2M3.4 8h9.2" />
        </svg>
      );
    case "menu":
      return (
        <svg {...common}>
          <path d="M2.6 5h10.8M2.6 8h10.8M2.6 11h10.8" />
        </svg>
      );
    case "chevron":
      return (
        <svg {...common} width={12} height={12} viewBox="0 0 12 12">
          <path d="m4.4 2.6 3.6 3.4-3.6 3.4" />
        </svg>
      );
    case "mls":
      return (
        <svg {...common}>
          <path d="M2.6 12.6V5.4l5.4-3 5.4 3v7.2" />
          <path d="M5.6 12.6V8.4h4.8v4.2" />
          <path d="M2.6 12.6h10.8" />
        </svg>
      );
    case "presentation":
      return (
        <svg {...common}>
          <path d="M2.4 3.4h11.2v7.2H2.4z" />
          <path d="M8 10.6v2.6M5.6 13.6 8 13.2l2.4.4" />
        </svg>
      );
    case "tour":
      return (
        <svg {...common}>
          <circle cx="8" cy="8" r="5.6" />
          <path d="m10.2 5.8-1.4 3-3 1.4 1.4-3z" />
        </svg>
      );
  }
}

type NavItem = { href: string; label: string; icon: IconName; hint?: string };

// Labels and grouping mirror the studio components the other agents own. The
// hrefs are the lead-owned mapping; see TOOLS above.
const NAV: Array<{ label: string; items: NavItem[] }> = [
  {
    label: "Overview",
    items: [{ href: TOOLS.home, label: "Dashboard", icon: "home" }],
  },
  {
    label: "Brand & property",
    items: [
      { href: TOOLS.brand, label: "Brand studio", icon: "brand" },
      { href: TOOLS.agent, label: "Agent studio", icon: "agent" },
      { href: TOOLS.property, label: "Property studio", icon: "property" },
    ],
  },
  {
    label: "Content",
    items: [
      { href: TOOLS.content, label: "Content", icon: "content" },
      { href: TOOLS.website, label: "Website", icon: "website" },
      { href: TOOLS.design, label: "Design", icon: "design" },
    ],
  },
  {
    label: "Media",
    items: [
      { href: TOOLS.photos, label: "Photo workspace", icon: "photos" },
      { href: TOOLS.video, label: "Video", icon: "video" },
    ],
  },
  {
    label: "Campaigns",
    items: [
      { href: TOOLS.campaign, label: "Campaign studio", icon: "campaign" },
      { href: TOOLS.calendar, label: "Calendar", icon: "calendar" },
      { href: TOOLS.library, label: "Asset library", icon: "library" },
      { href: TOOLS.insights, label: "Insights", icon: "insights" },
    ],
  },
  {
    label: "Present",
    items: [
      { href: TOOLS.presentation, label: "Seller presentation", icon: "presentation" },
      { href: TOOLS.demoGuide, label: "Demo tour", icon: "tour" },
    ],
  },
];

const CREATE_ITEMS: NavItem[] = [
  { href: TOOLS.property, label: "New property", icon: "plus" },
  { href: TOOLS.brand, label: "New brand kit", icon: "brand" },
  { href: TOOLS.campaign, label: "New campaign", icon: "campaign" },
  { href: TOOLS.design, label: "New design", icon: "design" },
  { href: TOOLS.content, label: "New copy", icon: "content" },
];

function initials(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("") || "—"
  );
}

function propertySubtitle(property: WorkspaceProperty): string {
  const place = [property.city, property.state].filter(Boolean).join(", ");
  const status = property.status?.trim();
  return [place, status].filter(Boolean).join(" · ") || "No city or status on record";
}

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const { state, loading, mode, activePropertyId, setActivePropertyId } =
    useWorkspace();
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  // The mobile drawer is open for one pathname only: navigating changes the
  // path, so the drawer closes itself without an effect that resets state.
  const [openPath, setOpenPath] = useState<string | null>(null);
  const drawerOpen = openPath === pathname;

  // The provider reads the mode from `?mode=demo`, so every workspace link
  // has to carry it or a click drops the demo data on the floor.
  function withMode(href: string): string {
    if (mode !== "demo" || !href.startsWith("/workspace")) return href;
    return `${href}${href.includes("?") ? "&" : "?"}mode=demo`;
  }

  useEffect(() => {
    if (!drawerOpen) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpenPath(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  const activeProperty =
    state.properties.find((property) => property.id === activePropertyId) ??
    state.properties[0] ??
    null;

  function isCurrent(href: string) {
    return href === TOOLS.home ? pathname === href : pathname.startsWith(href);
  }

  return (
    <div
      className="ws-app"
      data-collapsed={collapsed ? "true" : "false"}
      data-open={drawerOpen ? "true" : "false"}
    >
      <div className="ws-scrim" onClick={() => setOpenPath(null)} aria-hidden />

      <aside className="ws-sidebar" aria-label="Workspace">
        <div className="ws-sidebar-head">
          <Link href={withMode(TOOLS.home)} className="ws-brand">
            <span className="ws-brand-mark" aria-hidden>
              am
            </span>
            <span className="ws-brand-text">
              <strong>AI Marketing Studio</strong>
              <em>{mode === "demo" ? "Demo workspace" : "Agent workspace"}</em>
            </span>
          </Link>
          <button
            type="button"
            className="ws-collapse"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-pressed={collapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setCollapsed(!collapsed)}
          >
            <span
              aria-hidden
              style={{
                display: "inline-block",
                transform: collapsed ? "rotate(0deg)" : "rotate(180deg)",
                transition: "transform 140ms ease",
              }}
            >
              <Icon name="chevron" />
            </span>
          </button>
        </div>

        <div>
          {activeProperty ? (
            <Link
              href={
                activeProperty.listingId
                  ? withMode(`/l/${activeProperty.listingId}`)
                  : withMode(TOOLS.property)
              }
              className="ws-property-card"
              title={`${activeProperty.address} — open ${
                activeProperty.listingId ? "listing studio" : "property studio"
              }`}
            >
              <div className="ws-property-media">
                {activeProperty.photos[0] ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={
                      activeProperty.photos[0].editedUrl ??
                      activeProperty.photos[0].url
                    }
                    alt=""
                  />
                ) : (
                  <div className="ws-property-media-empty">No photo yet</div>
                )}
                <span className="ws-property-tag">
                  {activeProperty.isDemo ? "Demo" : "Active listing"}
                </span>
              </div>
              <div className="ws-property-body">
                <div className="ws-property-address">{activeProperty.address}</div>
                <div className="ws-property-meta">
                  {propertySubtitle(activeProperty)}
                </div>
              </div>
            </Link>
          ) : (
            <div className="ws-property-empty">
              <strong>{loading ? "Loading listings…" : "No property yet"}</strong>
              {loading ? null : (
                <>
                  Pull an MLS listing into Properties, or open the demo
                  workspace to see the studios with sample data.
                </>
              )}
            </div>
          )}

          {state.properties.length > 1 && (
            <>
              <label className="ws-select-label" htmlFor="ws-property-select">
                Property
              </label>
              <select
                id="ws-property-select"
                className="ws-select"
                value={activeProperty?.id ?? ""}
                onChange={(event) => setActivePropertyId(event.target.value || null)}
              >
                {state.properties.map((property) => (
                  <option key={property.id} value={property.id}>
                    {property.address}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>

        <nav className="ws-nav" aria-label="Studio sections">
          {NAV.map((group) => (
            <div key={group.label} className="ws-nav-group">
              <div className="ws-nav-group-label">{group.label}</div>
              <ul>
                {group.items.map((item) => (
                  <li key={item.href}>
                    <Link
                      href={withMode(item.href)}
                      className="ws-nav-link"
                      aria-current={isCurrent(item.href) ? "page" : undefined}
                      title={item.label}
                    >
                      <Icon name={item.icon} />
                      <span>{item.label}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          <div className="ws-nav-group">
            <div className="ws-nav-group-label">Existing tools</div>
            <ul>
              <li>
                <Link
                  href={TOOLS.properties}
                  className="ws-nav-link"
                  title="MLS lookup"
                >
                  <Icon name="mls" />
                  <span>MLS lookup</span>
                </Link>
              </li>
              <li>
                <Link
                  href={withMode(TOOLS.profile)}
                  className="ws-nav-link"
                  title="Agent profile"
                >
                  <Icon name="agent" />
                  <span>Agent profile</span>
                </Link>
              </li>
            </ul>
          </div>
        </nav>

        <div className="ws-sidebar-foot">
          {state.agent ? (
            <Link
              href={withMode(TOOLS.profile)}
              className="ws-agent"
              title="Edit agent profile"
            >
              <span className="ws-avatar" aria-hidden>
                {initials(state.agent.name)}
              </span>
              <span className="ws-agent-text">
                <strong>{state.agent.name}</strong>
                <span>
                  {state.agent.brokerage || "Brokerage not set"}
                </span>
              </span>
            </Link>
          ) : (
            <Link href={withMode(TOOLS.profile)} className="ws-agent">
              <span className="ws-avatar" aria-hidden>
                +
              </span>
              <span className="ws-agent-text">
                <strong>Set up your profile</strong>
                <span>Copy and campaigns use your name</span>
              </span>
            </Link>
          )}

          <Link
            href={mode === "demo" ? TOOLS.home : "/demo"}
            className="ws-demo-link"
            title={
              mode === "demo"
                ? "Leave the demo and return to live workspace data"
                : "Explore every studio with fictional sample data"
            }
          >
            <span className="ws-dot" aria-hidden />
            <span>
              {mode === "demo"
                ? "Leave the demo workspace"
                : "Open the demo workspace"}
            </span>
          </Link>
        </div>
      </aside>

      <div className="ws-main">
        <header className="ws-topbar">
          <button
            type="button"
            className="ws-menu"
            aria-label="Open navigation"
            aria-expanded={drawerOpen}
            onClick={() => setOpenPath(drawerOpen ? null : pathname)}
          >
            <Icon name="menu" size={17} />
          </button>

          <GlobalSearch withMode={withMode} />

          <div className="ws-topbar-actions">
            {mode === "demo" && (
              <span className="ws-mode-chip" title="Fictional sample data, no live calls">
                <span className="ws-dot" aria-hidden />
                <span>Demo data</span>
              </span>
            )}
            {activeProperty?.listingId && (
              <Link
                className="ws-btn-quiet"
                href={`/l/${activeProperty.listingId}`}
              >
                Open listing
              </Link>
            )}
            <CreateMenu withMode={withMode} />
          </div>
        </header>

        <div className="ws-content">{children}</div>

        {/* The assistant floats over every workspace tool; it reads the same
            provider state, so its answers are grounded in what is on screen. */}
        <SnappyAssistant />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ search */

type Hit = { id: string; label: string; detail: string; href: string; group: string };

/** Searches the loaded workspace state only: no request leaves the browser. */
function buildHits(state: ReturnType<typeof useWorkspace>["state"]): Hit[] {
  const hits: Hit[] = [];
  for (const property of state.properties) {
    hits.push({
      id: `property-${property.id}`,
      label: property.address,
      detail: property.isDemo ? "Demo property" : property.status || "Property",
      href: property.listingId ? `/l/${property.listingId}` : TOOLS.property,
      group: "Properties",
    });
  }
  for (const campaign of state.campaigns) {
    hits.push({
      id: `campaign-${campaign.id}`,
      label: campaign.name,
      detail: `${campaign.status} campaign`,
      href: TOOLS.campaign,
      group: "Campaigns",
    });
  }
  for (const asset of state.assets) {
    hits.push({
      id: `asset-${asset.id}`,
      label: asset.name,
      detail: `${asset.kind} · ${asset.status}`,
      href:
        asset.kind === "video"
          ? TOOLS.video
          : asset.kind === "image"
            ? TOOLS.photos
            : asset.kind === "design"
              ? TOOLS.design
              : asset.kind === "website"
                ? TOOLS.website
                : TOOLS.library,
      group: "Assets",
    });
  }
  for (const event of state.events) {
    hits.push({
      id: `event-${event.id}`,
      label: event.title,
      detail: `${event.date} · ${event.channel}`,
      href: TOOLS.calendar,
      group: "Calendar",
    });
  }
  return hits;
}

function GlobalSearch({ withMode }: { withMode: (href: string) => string }) {
  const { state } = useWorkspace();
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const inputId = useId();
  const listId = useId();

  const hits = useMemo(() => buildHits(state), [state]);
  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return [];
    const scored = hits.filter(
      (hit) =>
        hit.label.toLowerCase().includes(needle) ||
        hit.detail.toLowerCase().includes(needle),
    );
    // Label matches first, then detail-only matches; original order otherwise.
    return scored
      .sort((a, b) => {
        const aLabel = a.label.toLowerCase().includes(needle) ? 0 : 1;
        const bLabel = b.label.toLowerCase().includes(needle) ? 0 : 1;
        return aLabel - bLabel;
      })
      .slice(0, 12);
  }, [hits, query]);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    window.addEventListener("mousedown", onPointer);
    return () => window.removeEventListener("mousedown", onPointer);
  }, [open]);

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (!results.length) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setCursor((current) => (current + 1) % results.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setCursor((current) => (current - 1 + results.length) % results.length);
    } else if (event.key === "Enter") {
      const hit = results[cursor];
      if (hit) {
        event.preventDefault();
        setOpen(false);
        setQuery("");
        router.push(withMode(hit.href));
      }
    }
  }

  return (
    <div className="ws-search" ref={boxRef}>
      <div className="ws-search-field">
        <Icon name="search" />
        <input
          id={inputId}
          type="search"
          value={query}
          placeholder="Search properties, campaigns, assets…"
          role="combobox"
          aria-label="Search the workspace"
          aria-expanded={open && query.trim().length > 0}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={
            open && results[cursor] ? `${listId}-${cursor}` : undefined
          }
          onChange={(event) => {
            setQuery(event.target.value);
            setCursor(0);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
        />
      </div>

      {open && query.trim().length > 0 && (
        <div className="ws-search-results" id={listId} role="listbox">
          {results.length === 0 ? (
            <p className="ws-search-empty">
              Nothing in this workspace matches “{query.trim()}”. Search cover
              properties, campaigns, assets and calendar entries that are
              already loaded.
            </p>
          ) : (
            results.map((hit, index) => (
              <div key={hit.id}>
                {(index === 0 || results[index - 1].group !== hit.group) && (
                  <div className="ws-search-group">{hit.group}</div>
                )}
                <Link
                  href={withMode(hit.href)}
                  id={`${listId}-${index}`}
                  role="option"
                  aria-selected={index === cursor}
                  className="ws-search-option"
                  data-active={index === cursor ? "true" : "false"}
                  onMouseEnter={() => setCursor(index)}
                  onClick={() => {
                    setOpen(false);
                    setQuery("");
                  }}
                >
                  <strong>{hit.label}</strong>
                  <span>{hit.detail}</span>
                </Link>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ create */

function CreateMenu({ withMode }: { withMode: (href: string) => string }) {
  const [open, setOpen] = useState(false);
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    window.addEventListener("mousedown", onPointer);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onPointer);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="ws-create" ref={boxRef}>
      <button
        type="button"
        className="ws-btn-primary"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen(!open)}
      >
        <Icon name="plus" />
        Create
      </button>
      {open && (
        <div className="ws-create-menu" role="menu">
          {CREATE_ITEMS.map((item) => (
            <Link
              key={item.href}
              href={withMode(item.href)}
              role="menuitem"
              onClick={() => setOpen(false)}
            >
              <Icon name={item.icon} />
              {item.label}
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
