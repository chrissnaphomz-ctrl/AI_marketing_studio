"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { useWorkspace } from "./WorkspaceProvider";
import { patchRecord, saveRecord } from "@/lib/workspace-api";
import type { CalendarEvent, Campaign, WorkspaceState } from "@/lib/workspace-types";
import {
  buildPlan,
  eventsByDate,
  isoOf,
  newId,
  parseISO,
  todayISO,
  type Plan,
  type SavedStrategy,
} from "@/lib/workspace-planning";

/**
 * The calendar.
 *
 * A native month/week grid over the shared `events` collection. Everything it
 * shows is a stored record; every action writes through the workspace API.
 *
 * Nothing here publishes anything. `published_manual` is a status a person sets
 * after they posted the content themselves, and the form says so; there is no
 * account connection and no scheduler. "Fill next 30 days" is a deterministic
 * local planner (`buildPlan` in lib/workspace-planning.ts): it proposes drafts
 * from the saved campaign schedule, a saved strategy where one exists, a saved
 * open-house time, and fixed templates. Proposals are reviewed before they are
 * written, and each draft records which source it came from in its caption.
 */

const WEEKDAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

type EventStatus = CalendarEvent["status"];

const STATUS: Record<EventStatus, { label: string; help: string }> = {
  draft: { label: "Draft", help: "Proposed or half-written. Not ready to post." },
  review: { label: "In review", help: "Needs a read for accuracy or fair housing." },
  approved: { label: "Approved", help: "Cleared to post by hand." },
  planned: { label: "Planned", help: "On the plan; still posted by hand." },
  published_manual: {
    label: "Published manually",
    help: "You posted it yourself somewhere else. This app never posts.",
  },
};

const STATUS_ORDER: EventStatus[] = ["draft", "review", "approved", "planned", "published_manual"];

const DEFAULT_CHANNELS = [
  "instagram", "facebook", "email", "linkedin", "website", "print", "open house", "in-person",
];

function statusChip(status: EventStatus): CSSProperties {
  switch (status) {
    case "review":
      return { background: "#f6ecdc", borderColor: "#dcbf8f", color: "#6d4415" };
    case "approved":
      return { background: "#e7f0e9", borderColor: "#a9c4b2", color: "#21492f" };
    case "planned":
      return { background: "#eef1ee", borderColor: "#cbd4cb", color: "#3c403a" };
    case "published_manual":
      return { background: "#222521", borderColor: "#222521", color: "#faf8f3" };
    default:
      return { background: "#f4f4f1", borderColor: "#dcded6", color: "#5d645c" };
  }
}

export function CalendarStudio() {
  const { state, mode, refresh, remove, save, activePropertyId } = useWorkspace();

  const [view, setView] = useState<"month" | "week">("month");
  const [anchor, setAnchor] = useState<string>(todayISO());
  const [filters, setFilters] = useState({
    text: "",
    status: "all" as EventStatus | "all",
    channel: "all",
    property: "all",
  });
  const [draft, setDraft] = useState<CalendarEvent | null>(null);
  const [draftIsNew, setDraftIsNew] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [dragId, setDragId] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planChecked, setPlanChecked] = useState<Record<string, boolean>>({});
  const [strategy, setStrategy] = useState<SavedStrategy | null>(null);
  const [strategyState, setStrategyState] = useState<"idle" | "none" | "loaded" | "error">("idle");
  const [wide, setWide] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const query = window.matchMedia("(min-width: 1020px)");
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  // A saved strategy is read, never generated: this is the stored output of a
  // previous explicit agent-profile run, and only live mode has an agent.
  const agentId = state.agent?.id ?? null;
  useEffect(() => {
    let alive = true;
    if (mode !== "live" || !agentId) {
      // Deferred so the effect body itself never calls setState.
      void Promise.resolve().then(() => {
        if (!alive) return;
        setStrategy(null);
        setStrategyState("idle");
      });
      return () => {
        alive = false;
      };
    }
    // A refresh keeps the last good strategy visible until the new read lands.
    fetch(`/api/agents/${encodeURIComponent(agentId)}/marketing`, { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((payload: { marketing?: { strategy?: SavedStrategy } | null } | null) => {
        if (!alive) return;
        const saved = payload?.marketing?.strategy;
        if (saved && Array.isArray(saved.contentIdeas) && saved.contentIdeas.length) {
          setStrategy(saved);
          setStrategyState("loaded");
        } else {
          setStrategy(null);
          setStrategyState("none");
        }
      })
      .catch(() => {
        if (alive) setStrategyState("error");
      });
    return () => {
      alive = false;
    };
  }, [mode, agentId]);

  const activeProperty =
    state.properties.find((property) => property.id === activePropertyId) ?? null;

  const activeCampaign = useMemo<Campaign | null>(() => {
    if (!state.campaigns.length) return null;
    const forProperty = state.campaigns.find(
      (campaign) => campaign.propertyId && campaign.propertyId === activeProperty?.id,
    );
    return forProperty ?? state.campaigns[0];
  }, [state.campaigns, activeProperty?.id]);

  const channels = useMemo(() => {
    const set = new Set<string>(DEFAULT_CHANNELS);
    state.events.forEach((event) => event.channel && set.add(event.channel));
    state.campaigns.forEach((campaign) => campaign.channels.forEach((channel) => channel && set.add(channel)));
    return Array.from(set).sort();
  }, [state.events, state.campaigns]);

  const visible = useMemo(() => {
    const needle = filters.text.trim().toLowerCase();
    return state.events.filter((event) => {
      if (filters.status !== "all" && event.status !== filters.status) return false;
      if (filters.channel !== "all" && event.channel !== filters.channel) return false;
      if (filters.property !== "all") {
        if (filters.property === "none" ? event.propertyId !== null : event.propertyId !== filters.property) {
          return false;
        }
      }
      if (needle && !`${event.title} ${event.caption}`.toLowerCase().includes(needle)) return false;
      return true;
    });
  }, [state.events, filters]);

  const hiddenByFilters = state.events.length - visible.length;
  const byDate = useMemo(() => eventsByDate(visible), [visible]);

  const anchorDate = parseISO(anchor);

  const gridDates = useMemo(() => {
    if (view === "week") {
      const start = new Date(anchorDate);
      start.setDate(start.getDate() - start.getDay());
      return Array.from({ length: 7 }, (_, index) => {
        const date = new Date(start);
        date.setDate(start.getDate() + index);
        return isoOf(date);
      });
    }
    const first = new Date(anchorDate.getFullYear(), anchorDate.getMonth(), 1);
    const start = new Date(first);
    start.setDate(first.getDate() - first.getDay());
    return Array.from({ length: 42 }, (_, index) => {
      const date = new Date(start);
      date.setDate(start.getDate() + index);
      return isoOf(date);
    });
  }, [anchor, view]); // eslint-disable-line react-hooks/exhaustive-deps

  const monthLabel =
    view === "month"
      ? `${MONTHS[anchorDate.getMonth()]} ${anchorDate.getFullYear()}`
      : `${MONTHS[parseISO(gridDates[0]).getMonth()].slice(0, 3)} ${parseISO(gridDates[0]).getDate()} – ${MONTHS[parseISO(gridDates[6]).getMonth()].slice(0, 3)} ${parseISO(gridDates[6]).getDate()}, ${parseISO(gridDates[6]).getFullYear()}`;

  function shift(step: number) {
    const next = parseISO(anchor);
    if (view === "month") next.setMonth(next.getMonth() + step);
    else next.setDate(next.getDate() + step * 7);
    setAnchor(isoOf(next));
  }

  function openComposer(date: string) {
    setDraft({
      id: newId("evt"),
      title: "",
      date,
      channel: channels[0] ?? "instagram",
      status: "draft",
      caption: "",
      assetId: null,
      propertyId: activeProperty?.id ?? null,
      campaignId: activeCampaign?.id ?? null,
      isDemo: mode === "demo",
    });
    setDraftIsNew(true);
    setConfirmDelete(false);
    setError(null);
  }

  function openEditor(event: CalendarEvent) {
    setDraft({ ...event });
    setDraftIsNew(false);
    setConfirmDelete(false);
    setError(null);
  }

  async function persist(next: CalendarEvent) {
    setBusy(true);
    setError(null);
    try {
      const saved = await save("events", next);
      setDraft(null);
      setNotice(`Saved "${saved.title}" on ${saved.date}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The event could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function moveEvent(event: CalendarEvent, date: string) {
    if (event.date === date) return;
    setBusy(true);
    setError(null);
    try {
      await patchRecord<CalendarEvent>(mode, "events", event.id, { date });
      await refresh();
      setNotice(`Moved "${event.title}" to ${date}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The event could not be moved.");
    } finally {
      setBusy(false);
      setDragId(null);
      setDragOver(null);
    }
  }

  async function duplicate(event: CalendarEvent) {
    setBusy(true);
    setError(null);
    try {
      const copy: CalendarEvent = {
        ...event,
        id: newId("evt"),
        title: `${event.title} (copy)`.slice(0, 200),
        status: "draft",
      };
      const saved = await save("events", copy);
      openEditor(saved);
      setNotice("Duplicated as a draft copy.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The event could not be duplicated.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteEvent(event: CalendarEvent) {
    setBusy(true);
    setError(null);
    try {
      await remove("events", event.id);
      setDraft(null);
      setNotice(`Deleted "${event.title}".`);
      setConfirmDelete(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The event could not be deleted.");
    } finally {
      setBusy(false);
    }
  }

  function previewPlan() {
    setError(null);
    const result = buildPlan({ state, strategy, activeProperty, activeCampaign, from: todayISO() });
    setPlan(result);
    setPlanChecked(Object.fromEntries(result.proposals.map((proposal) => [proposal.key, true])));
  }

  async function addProposals() {
    if (!plan) return;
    const chosen = plan.proposals.filter((proposal) => planChecked[proposal.key]);
    if (!chosen.length) return;
    setBusy(true);
    setError(null);
    try {
      for (const proposal of chosen) {
        const record: CalendarEvent = {
          id: newId("evt"),
          title: proposal.title.slice(0, 200),
          date: proposal.date,
          channel: proposal.channel,
          status: "draft",
          caption: proposal.caption.slice(0, 2000),
          assetId: proposal.assetId,
          propertyId: proposal.propertyId,
          campaignId: proposal.campaignId,
          isDemo: mode === "demo",
        };
        await saveRecord(mode, "events", record);
      }
      await refresh();
      setPlan(null);
      setPlanChecked({});
      setNotice(`Added ${chosen.length} proposed ${chosen.length === 1 ? "event" : "events"} as drafts.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The proposals could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  const propertyName = (id: string | null) =>
    id ? state.properties.find((property) => property.id === id)?.address ?? "Property removed" : "No property";
  const assetName = (id: string | null) =>
    id ? state.assets.find((asset) => asset.id === id)?.name ?? "Asset removed" : "";

  const upcoming = useMemo(
    () =>
      [...visible]
        .filter((event) => event.date >= todayISO())
        .sort((a, b) => a.date.localeCompare(b.date))
        .slice(0, 6),
    [visible],
  );

  return (
    <div style={{ maxWidth: 1180, margin: "0 auto", paddingBottom: 88 }}>
      <header>
        <p className="ws-overline">{mode === "demo" ? "Demo workspace · fictional" : "Planning"}</p>
        <div style={styles.headRow}>
          <div>
            <h1 style={styles.h1}>Calendar</h1>
            <p style={styles.lede}>
              Plan posts, emails and open houses on one calendar. Statuses are set by
              hand; this app never posts anything anywhere.
            </p>
          </div>
          <div style={styles.headActions}>
            <button type="button" className="ws-btn-quiet" onClick={previewPlan} disabled={busy}>
              Fill next 30 days
            </button>
            <button type="button" className="ws-btn-primary" onClick={() => openComposer(todayISO())}>
              New event
            </button>
          </div>
        </div>
      </header>

      <div style={styles.noticeRow}>
        <span className="ws-note" style={{ margin: 0, flex: "1 1 320px", padding: "10px 14px" }}>
          Proposed events are drafts from stored records and fixed templates — review each
          caption, then mark it planned or published manually yourself.
        </span>
      </div>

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

      {plan && (
        <section style={{ ...styles.panel, marginTop: 18 }} aria-label="Proposed events">
          <div style={styles.panelHead}>
            <div>
              <h2 style={styles.h2}>Proposed for the next 30 days</h2>
              <p style={styles.small}>
                Deterministic and local, from your saved records. Untick anything you do
                not want; each draft will hold its source in the caption.
              </p>
            </div>
            <button type="button" className="ws-btn-quiet" onClick={() => setPlan(null)}>
              Cancel
            </button>
          </div>
          {plan.proposals.length === 0 ? (
            <p style={styles.empty}>
              Nothing new to propose: every generated draft is already on the calendar.
              Add a property or a campaign, or create an event directly.
            </p>
          ) : (
            <>
              <ul style={styles.planList}>
                {plan.proposals.map((proposal) => (
                  <li key={proposal.key} style={styles.planRow}>
                    <label style={styles.planLabel}>
                      <input
                        type="checkbox"
                        checked={planChecked[proposal.key] ?? false}
                        onChange={(event) =>
                          setPlanChecked((old) => ({ ...old, [proposal.key]: event.target.checked }))
                        }
                      />
                      <span style={styles.planDate}>{proposal.date}</span>
                      <span style={styles.planTitle}>{proposal.title}</span>
                      <span style={styles.planMeta}>
                        {proposal.channel} · {proposal.source}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
              <div style={styles.planFoot}>
                <span style={styles.small}>
                  {plan.sources.map((source) => `${source.label}: ${source.count}`).join(" · ") || "—"}
                  {plan.skipped ? ` · ${plan.skipped} skipped (already present or outside the window)` : ""}
                </span>
                <button
                  type="button"
                  className="ws-btn-primary"
                  onClick={addProposals}
                  disabled={busy || !Object.values(planChecked).some(Boolean)}
                >
                  Add {Object.values(planChecked).filter(Boolean).length} as drafts
                </button>
              </div>
            </>
          )}
        </section>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: wide ? "minmax(0, 1.9fr) minmax(320px, 1fr)" : "minmax(0, 1fr)",
          gap: 18,
          alignItems: "start",
          marginTop: 20,
        }}
      >
        <section style={styles.panel} aria-label="Calendar grid">
          <div style={styles.calHead}>
            <div style={styles.viewToggle} role="group" aria-label="Calendar view">
              <button
                type="button"
                onClick={() => setView("month")}
                aria-pressed={view === "month"}
                style={view === "month" ? styles.toggleOn : styles.toggleOff}
              >
                Month
              </button>
              <button
                type="button"
                onClick={() => setView("week")}
                aria-pressed={view === "week"}
                style={view === "week" ? styles.toggleOn : styles.toggleOff}
              >
                Week
              </button>
            </div>
            <div style={styles.calNav}>
              <button type="button" style={styles.navBtn} onClick={() => shift(-1)} aria-label={view === "month" ? "Previous month" : "Previous week"}>
                ‹
              </button>
              <button type="button" style={styles.navBtn} onClick={() => setAnchor(todayISO())}>
                Today
              </button>
              <button type="button" style={styles.navBtn} onClick={() => shift(1)} aria-label={view === "month" ? "Next month" : "Next week"}>
                ›
              </button>
            </div>
            <h2 style={{ ...styles.h2, marginLeft: "auto" }}>{monthLabel}</h2>
          </div>

          <div style={styles.filterRow} aria-label="Calendar filters">
            <input
              value={filters.text}
              onChange={(event) => setFilters((old) => ({ ...old, text: event.target.value }))}
              placeholder="Search captions and titles"
              aria-label="Search captions and titles"
              style={{ ...styles.input, minWidth: 180, flex: "1 1 180px" }}
            />
            <select
              value={filters.status}
              onChange={(event) => setFilters((old) => ({ ...old, status: event.target.value as EventStatus | "all" }))}
              aria-label="Filter by status"
              className="ws-select"
              style={styles.selectSmall}
            >
              <option value="all">All statuses</option>
              {STATUS_ORDER.map((status) => (
                <option key={status} value={status}>
                  {STATUS[status].label}
                </option>
              ))}
            </select>
            <select
              value={filters.channel}
              onChange={(event) => setFilters((old) => ({ ...old, channel: event.target.value }))}
              aria-label="Filter by channel"
              className="ws-select"
              style={styles.selectSmall}
            >
              <option value="all">All channels</option>
              {channels.map((channel) => (
                <option key={channel} value={channel}>
                  {channel}
                </option>
              ))}
            </select>
            <select
              value={filters.property}
              onChange={(event) => setFilters((old) => ({ ...old, property: event.target.value }))}
              aria-label="Filter by property"
              className="ws-select"
              style={styles.selectSmall}
            >
              <option value="all">All properties</option>
              <option value="none">No property</option>
              {state.properties.map((property) => (
                <option key={property.id} value={property.id}>
                  {property.address}
                </option>
              ))}
            </select>
          </div>
          {hiddenByFilters > 0 && (
            <p style={{ ...styles.small, margin: "0 14px 10px" }}>
              {hiddenByFilters} {hiddenByFilters === 1 ? "event is" : "events are"} hidden by the filters.
              <button
                type="button"
                onClick={() => setFilters({ text: "", status: "all", channel: "all", property: "all" })}
                style={styles.linkBtn}
              >
                Clear filters
              </button>
            </p>
          )}

          <div style={styles.weekHead} aria-hidden>
            {WEEKDAY_SHORT.map((day) => (
              <div key={day} style={styles.weekHeadCell}>
                {day}
              </div>
            ))}
          </div>
          <div style={styles.grid} role="grid" aria-label={monthLabel}>
            {gridDates.map((date) => {
              const dateObj = parseISO(date);
              const inMonth = view === "week" || dateObj.getMonth() === anchorDate.getMonth();
              const isToday = date === todayISO();
              const events = byDate.get(date) ?? [];
              const shown = view === "week" ? 8 : 3;
              return (
                <div
                  key={date}
                  role="gridcell"
                  aria-label={`${date}, ${events.length} ${events.length === 1 ? "event" : "events"}`}
                  onDragOver={(event) => {
                    event.preventDefault();
                    setDragOver(date);
                  }}
                  onDragLeave={() => setDragOver((old) => (old === date ? null : old))}
                  onDrop={(event) => {
                    event.preventDefault();
                    const id = event.dataTransfer.getData("text/ws-event") || dragId;
                    const found = state.events.find((item) => item.id === id);
                    if (found) void moveEvent(found, date);
                  }}
                  onClick={() => openComposer(date)}
                  style={{
                    ...styles.cell,
                    minHeight: view === "week" ? 260 : 104,
                    background: !inMonth ? "#fbfaf7" : dragOver === date ? "var(--ws-soft)" : "var(--ws-surface)",
                    opacity: inMonth ? 1 : 0.62,
                    outline: dragOver === date ? "2px solid var(--ws-accent)" : "none",
                    outlineOffset: -2,
                  }}
                >
                  <div style={styles.cellHead}>
                    <span
                      style={{
                        ...styles.dayNum,
                        background: isToday ? "var(--ws-accent)" : "transparent",
                        color: isToday ? "#fff" : "var(--ws-ink-soft)",
                      }}
                    >
                      {dateObj.getDate()}
                    </span>
                    <button
                      type="button"
                      aria-label={`Add an event on ${date}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        openComposer(date);
                      }}
                      style={styles.cellAdd}
                    >
                      +
                    </button>
                  </div>
                  {events.slice(0, shown).map((event) => (
                    <button
                      key={event.id}
                      type="button"
                      draggable
                      onDragStart={(dragEvent) => {
                        dragEvent.stopPropagation();
                        dragEvent.dataTransfer.setData("text/ws-event", event.id);
                        dragEvent.dataTransfer.effectAllowed = "move";
                        setDragId(event.id);
                      }}
                      onDragEnd={() => setDragId(null)}
                      onClick={(clickEvent) => {
                        clickEvent.stopPropagation();
                        openEditor(event);
                      }}
                      title={`${event.title} · ${STATUS[event.status].label}. Drag to move.`}
                      style={{
                        ...styles.chip,
                        ...statusChip(event.status),
                        opacity: dragId === event.id ? 0.45 : 1,
                      }}
                    >
                      <span style={styles.chipText}>{event.title || "Untitled event"}</span>
                      <span style={styles.chipChannel}>{event.channel}</span>
                    </button>
                  ))}
                  {events.length > shown && <span style={styles.moreCount}>+{events.length - shown} more</span>}
                </div>
              );
            })}
          </div>
          <p style={{ ...styles.small, margin: "10px 14px 12px" }}>
            Click an empty date to add an event, or drag a chip to move it. Every change is
            saved to the shared workspace.
          </p>
        </section>

        <div style={{ display: "grid", gap: 18 }}>
          {draft ? (
            <EventEditor
              draft={draft}
              isNew={draftIsNew}
              busy={busy}
              mode={mode}
              state={state}
              channels={channels}
              confirmDelete={confirmDelete}
              setConfirmDelete={setConfirmDelete}
              onChange={setDraft}
              onCancel={() => {
                setDraft(null);
                setConfirmDelete(false);
              }}
              onSave={() => void persist(draft)}
              onDuplicate={() => {
                if (draftIsNew) return;
                const original = state.events.find((event) => event.id === draft.id);
                if (original) void duplicate(original);
              }}
              onDelete={() => {
                if (draftIsNew) {
                  setDraft(null);
                  return;
                }
                void deleteEvent(draft);
              }}
              propertyName={propertyName}
              assetName={assetName}
            />
          ) : (
            <section style={styles.panel} aria-label="Selected event">
              <div style={styles.panelHead}>
                <h2 style={styles.h2}>Selected event</h2>
              </div>
              <div style={{ padding: "0 16px 16px" }}>
                <p style={styles.empty}>
                  Choose a day to create an event, or click an event to edit its caption,
                  status and channel. Dragging a chip moves that event to another day.
                </p>
                {upcoming.length > 0 && (
                  <>
                    <h3 style={styles.h3}>Next up</h3>
                    <ul style={styles.upcomingList}>
                      {upcoming.map((event) => (
                        <li key={event.id}>
                          <button type="button" onClick={() => openEditor(event)} style={styles.upcomingBtn}>
                            <span style={{ ...styles.dotSmall, background: statusChip(event.status).color as string }} />
                            <span style={styles.upcomingDate}>{event.date}</span>
                            <span style={styles.upcomingTitle}>{event.title}</span>
                            <span style={styles.upcomingMeta}>{event.channel}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {mode === "live" && (
                  <p style={{ ...styles.small, marginTop: 12 }}>{strategyLabel(strategyState)}</p>
                )}
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

function strategyLabel(state: "idle" | "none" | "loaded" | "error"): string {
  switch (state) {
    case "loaded":
      return "A saved strategy is available: Fill next 30 days will reuse its content ideas.";
    case "none":
      return "No saved strategy yet. Generate one on the profile page to have Fill reuse its content ideas.";
    case "error":
      return "The saved strategy could not be read; Fill will use campaign records only.";
    default:
      return "Looking for a saved strategy…";
  }
}

function EventEditor({
  draft,
  isNew,
  busy,
  mode,
  state,
  channels,
  confirmDelete,
  setConfirmDelete,
  onChange,
  onCancel,
  onSave,
  onDuplicate,
  onDelete,
  propertyName,
  assetName,
}: {
  draft: CalendarEvent;
  isNew: boolean;
  busy: boolean;
  mode: "live" | "demo";
  state: WorkspaceState;
  channels: string[];
  confirmDelete: boolean;
  setConfirmDelete: (value: boolean) => void;
  onChange: (draft: CalendarEvent) => void;
  onCancel: () => void;
  onSave: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
  propertyName: (id: string | null) => string;
  assetName: (id: string | null) => string;
}) {
  const titleRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (isNew) titleRef.current?.focus();
  }, [isNew]);
  const assets = state.assets.filter(
    (asset) => !draft.propertyId || !asset.propertyId || asset.propertyId === draft.propertyId,
  );

  return (
    <form
      style={styles.panel}
      aria-label={isNew ? "New event" : "Edit event"}
      onSubmit={(event) => {
        event.preventDefault();
        if (!draft.title.trim() || busy) return;
        onSave();
      }}
    >
      <div style={styles.panelHead}>
        <div>
          <h2 style={styles.h2}>{isNew ? "New event" : "Edit event"}</h2>
          <p style={styles.small}>{isNew ? `Adding on ${draft.date}.` : `Saved event on ${draft.date}.`}</p>
        </div>
        <button type="button" style={styles.linkBtn} onClick={onCancel}>
          Close
        </button>
      </div>
      <div style={styles.formBody}>
        <label style={styles.field}>
          <span style={styles.label}>Title</span>
          <input
            ref={titleRef}
            value={draft.title}
            onChange={(event) => onChange({ ...draft, title: event.target.value })}
            maxLength={200}
            required
            style={styles.input}
            placeholder="Post, email or open house"
          />
        </label>
        <div style={styles.twoUp}>
          <label style={styles.field}>
            <span style={styles.label}>Date</span>
            <input
              type="date"
              value={draft.date}
              onChange={(event) => onChange({ ...draft, date: event.target.value || draft.date })}
              required
              style={styles.input}
            />
          </label>
          <label style={styles.field}>
            <span style={styles.label}>Channel</span>
            <input
              value={draft.channel}
              list="ws-calendar-channels"
              onChange={(event) => onChange({ ...draft, channel: event.target.value })}
              maxLength={40}
              style={styles.input}
            />
            <datalist id="ws-calendar-channels">
              {channels.map((channel) => (
                <option key={channel} value={channel} />
              ))}
            </datalist>
          </label>
        </div>
        <label style={styles.field}>
          <span style={styles.label}>Status</span>
          <select
            value={draft.status}
            onChange={(event) => onChange({ ...draft, status: event.target.value as EventStatus })}
            className="ws-select"
            style={{ ...styles.input, paddingRight: 28 }}
          >
            {STATUS_ORDER.map((status) => (
              <option key={status} value={status}>
                {STATUS[status].label}
              </option>
            ))}
          </select>
          <span style={styles.help}>{STATUS[draft.status].help}</span>
        </label>
        <label style={styles.field}>
          <span style={styles.label}>Caption</span>
          <textarea
            value={draft.caption}
            onChange={(event) => onChange({ ...draft, caption: event.target.value })}
            rows={6}
            maxLength={2000}
            style={{ ...styles.input, resize: "vertical", lineHeight: 1.5 }}
          />
          <span style={styles.help}>{draft.caption.length}/2000 characters.</span>
        </label>
        <div style={styles.twoUp}>
          <label style={styles.field}>
            <span style={styles.label}>Property</span>
            <select
              value={draft.propertyId ?? ""}
              onChange={(event) => onChange({ ...draft, propertyId: event.target.value || null })}
              className="ws-select"
              style={{ ...styles.input, paddingRight: 28 }}
            >
              <option value="">No property</option>
              {state.properties.map((property) => (
                <option key={property.id} value={property.id}>
                  {property.address}
                </option>
              ))}
            </select>
          </label>
          <label style={styles.field}>
            <span style={styles.label}>Campaign</span>
            <select
              value={draft.campaignId ?? ""}
              onChange={(event) => onChange({ ...draft, campaignId: event.target.value || null })}
              className="ws-select"
              style={{ ...styles.input, paddingRight: 28 }}
            >
              <option value="">No campaign</option>
              {state.campaigns.map((campaign) => (
                <option key={campaign.id} value={campaign.id}>
                  {campaign.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label style={styles.field}>
          <span style={styles.label}>Linked asset</span>
          <select
            value={draft.assetId ?? ""}
            onChange={(event) => onChange({ ...draft, assetId: event.target.value || null })}
            className="ws-select"
            style={{ ...styles.input, paddingRight: 28 }}
          >
            <option value="">No asset</option>
            {assets.map((asset) => (
              <option key={asset.id} value={asset.id}>
                {asset.name}
              </option>
            ))}
          </select>
          {draft.assetId && !assets.some((asset) => asset.id === draft.assetId) && (
            <span style={styles.help}>Linked asset: {assetName(draft.assetId)}</span>
          )}
        </label>

        <p style={styles.small}>
          {draft.propertyId ? propertyName(draft.propertyId) : "No property linked"} ·{" "}
          {mode === "demo" ? "Fictional demo record" : "Live workspace record"}
        </p>

        <div style={styles.formActions}>
          <button type="submit" className="ws-btn-primary" disabled={busy || !draft.title.trim()}>
            {busy ? "Saving…" : isNew ? "Add event" : "Save changes"}
          </button>
          {!isNew && (
            <button type="button" className="ws-btn-quiet" onClick={onDuplicate} disabled={busy}>
              Duplicate
            </button>
          )}
          {!isNew && !confirmDelete && (
            <button type="button" style={styles.dangerBtn} onClick={() => setConfirmDelete(true)} disabled={busy}>
              Delete
            </button>
          )}
          {confirmDelete && (
            <span style={styles.confirmRow}>
              <span style={styles.small}>Delete this event?</span>
              <button type="button" style={styles.dangerBtn} onClick={onDelete} disabled={busy}>
                Yes, delete
              </button>
              <button type="button" className="ws-btn-quiet" onClick={() => setConfirmDelete(false)}>
                Keep
              </button>
            </span>
          )}
        </div>
      </div>
    </form>
  );
}

const styles: Record<string, CSSProperties> = {
  headRow: { display: "flex", flexWrap: "wrap", alignItems: "flex-end", justifyContent: "space-between", gap: 16 },
  h1: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 32, fontWeight: 400, letterSpacing: "-0.01em" },
  h2: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 18, fontWeight: 400 },
  h3: { margin: "16px 0 8px", fontSize: 11, fontWeight: 600, letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--ws-muted)" },
  lede: { margin: "8px 0 0", maxWidth: 560, color: "var(--ws-muted)", fontSize: 13, lineHeight: 1.6 },
  headActions: { display: "flex", flexWrap: "wrap", gap: 8 },
  noticeRow: { display: "flex", marginTop: 18 },
  banner: { display: "flex", alignItems: "center", gap: 10, marginTop: 12, border: "1px solid", borderRadius: 10, padding: "9px 12px", fontSize: 12.5, lineHeight: 1.5 },
  bannerClose: { marginLeft: "auto", border: 0, background: "none", color: "inherit", fontSize: 18, lineHeight: 1, cursor: "pointer" },
  panel: { border: "1px solid var(--ws-line)", borderRadius: "var(--ws-radius)", background: "var(--ws-surface)", overflow: "hidden" },
  panelHead: { display: "flex", flexWrap: "wrap", alignItems: "flex-start", justifyContent: "space-between", gap: 10, padding: "14px 16px 10px" },
  small: { margin: 0, color: "var(--ws-muted)", fontSize: 11.5, lineHeight: 1.55 },
  empty: { margin: 0, color: "var(--ws-muted)", fontSize: 12.5, lineHeight: 1.6, padding: "0 16px 16px" },
  input: { width: "100%", border: "1px solid var(--ws-line)", borderRadius: 9, background: "var(--ws-surface)", color: "var(--ws-ink)", padding: "8px 10px", fontSize: 12.5, outline: "none" },
  selectSmall: { width: "auto", minWidth: 118, fontSize: 12, padding: "7px 28px 7px 10px" },
  planList: { listStyle: "none", margin: 0, padding: 0, maxHeight: 320, overflowY: "auto", borderTop: "1px solid var(--ws-line)" },
  planRow: { borderBottom: "1px solid var(--ws-line)" },
  planLabel: { display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: 10, padding: "9px 16px", fontSize: 12.5, cursor: "pointer" },
  planDate: { fontVariantNumeric: "tabular-nums", color: "var(--ws-muted)", fontSize: 11.5, minWidth: 86 },
  planTitle: { flex: "1 1 220px", minWidth: 0, overflowWrap: "anywhere" },
  planMeta: { color: "var(--ws-muted)", fontSize: 11 },
  planFoot: { display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 10, padding: "11px 16px", background: "var(--ws-paper)" },
  calHead: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, padding: "12px 14px", borderBottom: "1px solid var(--ws-line)" },
  viewToggle: { display: "inline-flex", border: "1px solid var(--ws-line)", borderRadius: 9, overflow: "hidden" },
  toggleOn: { border: 0, padding: "6px 12px", background: "var(--ws-ink)", color: "var(--ws-paper)", fontSize: 12 },
  toggleOff: { border: 0, padding: "6px 12px", background: "var(--ws-surface)", color: "var(--ws-ink-soft)", fontSize: 12 },
  calNav: { display: "inline-flex", alignItems: "center", gap: 6 },
  navBtn: { border: "1px solid var(--ws-line)", borderRadius: 8, background: "var(--ws-surface)", color: "var(--ws-ink-soft)", padding: "5px 10px", fontSize: 12, lineHeight: 1.2, cursor: "pointer" },
  filterRow: { display: "flex", flexWrap: "wrap", gap: 8, padding: "11px 14px", borderBottom: "1px solid var(--ws-line)", background: "var(--ws-paper)" },
  weekHead: { display: "grid", gridTemplateColumns: "repeat(7, minmax(0, 1fr))", borderBottom: "1px solid var(--ws-line)", background: "var(--ws-paper)" },
  weekHeadCell: { padding: "6px 8px", color: "var(--ws-muted)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.13em", textTransform: "uppercase", textAlign: "center" },
  grid: { display: "grid", gridTemplateColumns: "repeat(7, minmax(0, 1fr))" },
  cell: { borderRight: "1px solid var(--ws-line)", borderBottom: "1px solid var(--ws-line)", padding: "5px 6px 7px", cursor: "pointer", minWidth: 0, overflow: "hidden", transition: "background 90ms ease" },
  cellHead: { display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 4 },
  dayNum: { display: "inline-flex", alignItems: "center", justifyContent: "center", width: 20, height: 20, borderRadius: 999, fontSize: 11, fontVariantNumeric: "tabular-nums" },
  cellAdd: { border: 0, background: "none", color: "var(--ws-muted)", fontSize: 15, lineHeight: 1, padding: "0 3px", cursor: "pointer", opacity: 0.65 },
  chip: { display: "block", width: "100%", marginBottom: 3, border: "1px solid", borderRadius: 6, padding: "3px 5px", textAlign: "left", fontSize: 10.5, lineHeight: 1.3, cursor: "grab", overflow: "hidden" },
  chipText: { display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: 500 },
  chipChannel: { display: "block", fontSize: 9, opacity: 0.75, textTransform: "lowercase" },
  moreCount: { display: "block", color: "var(--ws-muted)", fontSize: 9.5, paddingLeft: 2 },
  formBody: { display: "grid", gap: 12, padding: "0 16px 16px" },
  field: { display: "grid", gap: 4 },
  label: { color: "var(--ws-muted)", fontSize: 9.5, fontWeight: 600, letterSpacing: "0.13em", textTransform: "uppercase" },
  help: { color: "var(--ws-muted)", fontSize: 10.5, lineHeight: 1.45 },
  twoUp: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 10 },
  formActions: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, borderTop: "1px solid var(--ws-line)", paddingTop: 12 },
  dangerBtn: { border: "1px solid #d6a9a1", borderRadius: 9, background: "#fbf4f2", color: "var(--ws-danger)", padding: "8px 12px", fontSize: 12.5, cursor: "pointer" },
  confirmRow: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 },
  linkBtn: { border: 0, background: "none", color: "var(--ws-accent)", fontSize: 11.5, padding: 0, marginLeft: 4, cursor: "pointer", textDecoration: "underline" },
  upcomingList: { listStyle: "none", margin: 0, padding: 0 },
  upcomingBtn: { display: "flex", width: "100%", alignItems: "center", gap: 8, border: 0, borderTop: "1px solid var(--ws-line)", background: "none", padding: "7px 0", fontSize: 12, textAlign: "left", cursor: "pointer", color: "var(--ws-ink)" },
  dotSmall: { width: 7, height: 7, borderRadius: 999, flexShrink: 0 },
  upcomingDate: { color: "var(--ws-muted)", fontVariantNumeric: "tabular-nums", fontSize: 11, flexShrink: 0 },
  upcomingTitle: { flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  upcomingMeta: { color: "var(--ws-muted)", fontSize: 10.5, flexShrink: 0 },
};

export default CalendarStudio;
