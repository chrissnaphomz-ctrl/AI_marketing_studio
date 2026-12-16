"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type {
  AgentPayload,
  Campaign,
  CampaignDay,
  CampaignDayStatus,
  CampaignSettings,
  MetricDelta,
  PlacementStatus,
} from "@/lib/types";
import {
  CampaignContext,
  type SaveState,
  type WorkspaceValue,
} from "./context";
import { CampaignSetup, setupFromAgent, type SetupValues } from "./CampaignSetup";
import { DayTimeline, FinishedNotice, PreLaunchNotice } from "./DayTimeline";
import { DayEditor } from "./DayEditor";
import { PresenceReview } from "./PresenceReview";
import { FilmingChecklist } from "./FilmingChecklist";
import { ResultsEntry, DeltasTable } from "./ResultsEntry";
import { ReviewCard, RevisionReview } from "./RevisionReview";
import { SettingsDrawer } from "./SettingsDrawer";
import { MobileDayPicker } from "./MobileDayPicker";
import { ResultsTab } from "./ResultsTab";
import { SideRail } from "./SideRail";
import { Announcer, editableDay, pickInitialDay, placementWord } from "./shared";
import {
  dayById,
  formatLongDate,
  hasCheckpoint,
  incompleteReason,
  progressOf,
  todayIso,
  zoneCity,
} from "./logic";
import { Panel, PanelHead, StatusChip, Alert } from "../ui";

type Tab = "plan" | "presence" | "filming" | "results";

const TABS: Array<{ id: Tab; label: string }> = [
  { id: "plan", label: "Plan" },
  { id: "presence", label: "Presence" },
  { id: "filming", label: "Filming" },
  { id: "results", label: "Results" },
];

const REVIEW_DAYS = [3, 7, 10, 14];
const AUTOSAVE_MS = 1400;

export function CampaignWorkspace({
  agent,
  onClose,
}: {
  agent: AgentPayload;
  onClose?: () => void;
}) {
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  // A campaign build and a revision proposal share the poll loop; only a build
  // reports stages the setup form shows, so the kind decides what lands.
  const [jobKind, setJobKind] = useState<"campaign" | "proposal">("campaign");
  const [stage, setStage] = useState<string | null>(null);
  const [building, setBuilding] = useState(false);
  const [buildError, setBuildError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("plan");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [utility, setUtility] = useState<"none" | "settings">("none");
  const [resultsOpen, setResultsOpen] = useState<number | null>(null);
  const [resultsMode, setResultsMode] = useState<"numbers" | "observations">("numbers");
  // A checkpoint card dismissed for this visit; the checkpoint itself is not
  // recorded, so it comes back on reload rather than pretending to be snoozed.
  const [resultsHidden, setResultsHidden] = useState<number | null>(null);
  const [deltas, setDeltas] = useState<MetricDelta[]>([]);
  const [busy, setBusy] = useState(false);
  const [proposalOpen, setProposalOpen] = useState(false);

  // Drafts: the unsaved day, keyed by day id. The campaign itself stays the
  // saved truth; a draft is only ever an overlay on one day.
  const [drafts, setDrafts] = useState<Record<string, CampaignDay>>({});
  const [saveStates, setSaveStates] = useState<Record<string, SaveState>>({});
  const [saveErrors, setSaveErrors] = useState<Record<string, string | null>>({});
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // The agent this workspace belongs to. Every async callback checks it before
  // touching state, so a late response can never paint the previous agent.
  const activeAgent = useRef(agent.id);
  activeAgent.current = agent.id;

  const timeZone = campaign?.settings.timeZone ?? "America/Chicago";
  const today = useMemo(() => todayIso(timeZone), [timeZone]);

  const announce = useCallback((message: string) => {
    setAnnouncement(message);
  }, []);

  /* ---------------------------------------------------------------- load -- */

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    setCampaign(null);
    setDrafts({});
    setSaveStates({});
    setSaveErrors({});
    setJobId(null);
    setStage(null);
    setTab("plan");
    setSelectedId(null);
    setResultsOpen(null);
    setUtility("none");

    (async () => {
      try {
        const result = await api.campaign(agent.id);
        if (cancelled || activeAgent.current !== agent.id) return;
        setCampaign(result.campaign);
        setProposalOpen(false);
        if (result.campaign) {
          const loaded = result.campaign;
          if (loaded) {
            const asked = pendingHash.current?.dayId;
            setSelectedId((current) =>
              current ??
              (asked && dayById(loaded, asked) ? asked : pickInitialDay(loaded, todayIso(loaded.settings.timeZone))),
            );
          }
        }
        const runningJob = result.jobId ?? result.proposalJobId;
        if (runningJob) {
          setJobId(runningJob);
          setJobKind(result.jobId ? "campaign" : "proposal");
          setBuilding(Boolean(result.jobId));
        }
      } catch (err) {
        if (!cancelled) {
          setLoadError(err instanceof ApiError ? err.message : "The campaign could not be loaded.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [agent.id]);

  /* --------------------------------------------------------- generation --- */

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    if (pollRef.current) clearInterval(pollRef.current);

    pollRef.current = setInterval(async () => {
      try {
        const job = await api.job(jobId);
        if (stopped || activeAgent.current !== agent.id) return;
        const kind =
          job.kind === "agent_campaign_proposal"
            ? "proposal"
            : job.kind === "agent_campaign"
              ? "campaign"
              : null;
        const result = job.result as { stage?: string } | null;
        if (result?.stage) setStage(result.stage);
        if (job.status === "done") {
          const fresh = await api.campaign(agent.id);
          if (stopped || activeAgent.current !== agent.id) return;
          setJobId(null);
          setBuilding(false);
          setStage(null);
          setCampaign(fresh.campaign);
          if (kind === "proposal" || (kind === null && jobKind === "proposal")) {
            announce(
              fresh.campaign?.proposal
                ? "A revision is ready to review."
                : "No revision was suggested — your plan stands.",
            );
            return;
          }
          const rebuilt = fresh.campaign;
          if (rebuilt) {
            setSelectedId(
              (current) => current ?? pickInitialDay(rebuilt, todayIso(rebuilt.settings.timeZone)),
            );
            announce("Your 14-day plan is ready.");
          }
        } else if (job.status === "failed") {
          setJobId(null);
          setBuilding(false);
          setStage(null);
          const message = job.error || "The plan could not be built. Try again.";
          if (kind === "proposal" || (kind === null && jobKind === "proposal")) {
            announce(message);
          } else {
            setBuildError(message);
            announce("The plan could not be built.");
          }
          const fresh = await api.campaign(agent.id).catch(() => null);
          // A previous valid plan is retained; show it rather than an empty page.
          if (fresh?.campaign && !stopped) setCampaign(fresh.campaign);
        }
      } catch {
        /* transient poll failure: keep trying */
      }
    }, 2500);

    return () => {
      stopped = true;
      if (pollRef.current) clearInterval(pollRef.current);
      pollRef.current = null;
    };
  }, [agent.id, jobId, jobKind, announce]);

  // Escape closes the settings drawer, matching every other transient panel.
  useEffect(() => {
    if (utility !== "settings") return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setUtility("none");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [utility]);

  /* ----------------------------------------------------------- hash nav --- */

  // A hash may name a day that arrives with the campaign, which is still
  // loading on a refresh. The parsed target is held here and applied the
  // moment the campaign is available, so a reload lands where it left off.
  const pendingHash = useRef<{ tab: Tab | null; dayId: string | null } | null>(null);

  const applyHash = useCallback((campaignNow: Campaign | null) => {
    const raw = window.location.hash.replace(/^#/, "");
    if (!raw.startsWith("campaign")) return;
    const [, tabPart, dayPart] = raw.split("/");
    const nextTab = (["plan", "presence", "filming", "results"] as Tab[]).find(
      (item) => item === tabPart,
    );
    if (nextTab) setTab(nextTab);
    if (!dayPart) return;
    // Validate against the campaign: an unknown or malformed id is ignored, and
    // only the id travels in the URL — never a script or a contact detail.
    if (campaignNow && dayById(campaignNow, dayPart)) {
      setSelectedId(dayPart);
      pendingHash.current = null;
    } else {
      pendingHash.current = { tab: nextTab ?? null, dayId: dayPart };
    }
  }, []);

  useEffect(() => {
    applyHash(campaignRef.current);
    const onHash = () => applyHash(campaignRef.current);
    window.addEventListener("hashchange", onHash);
    // Our own navigation uses pushState, which fires `popstate` instead.
    window.addEventListener("popstate", onHash);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("popstate", onHash);
    };
  }, [applyHash]);

  // The pending target is applied once the campaign is there.
  useEffect(() => {
    const pending = pendingHash.current;
    if (!pending || !campaign) return;
    if (pending.tab) setTab(pending.tab);
    if (pending.dayId && dayById(campaign, pending.dayId)) {
      setSelectedId(pending.dayId);
    }
    pendingHash.current = null;
  }, [campaign]);

  const writeHash = useCallback((nextTab: Tab, dayId: string | null) => {
    const hash =
      nextTab === "plan" && dayId
        ? `#campaign/plan/${dayId}`
        : `#campaign/${nextTab}`;
    if (window.location.hash !== hash) {
      window.history.pushState(null, "", hash);
    }
  }, []);

  const selectTab = useCallback(
    (next: Tab) => {
      setTab(next);
      writeHash(next, selectedId);
    },
    [writeHash, selectedId],
  );

  const selectDay = useCallback(
    (dayId: string) => {
      setSelectedId(dayId);
      writeHash("plan", dayId);
    },
    [writeHash],
  );

  const openDayNumber = useCallback(
    (day: number) => {
      const found = campaignRef.current?.days[day - 1];
      if (!found) return;
      setTab("plan");
      selectDay(found.id);
      window.setTimeout(
        () => document.getElementById("campaign-day")?.scrollIntoView({ block: "start" }),
        0,
      );
    },
    [selectDay],
  );

  /* --------------------------------------------------------------- save --- */

  const campaignRef = useRef<Campaign | null>(null);
  campaignRef.current = campaign;
  const draftsRef = useRef<Record<string, CampaignDay>>({});
  draftsRef.current = drafts;

  const save = useCallback(
    async (dayId: string) => {
      const draft = draftsRef.current[dayId];
      const current = campaignRef.current;
      if (!draft || !current) return;
      const reason = incompleteReason(draft);
      if (reason) {
        setSaveStates((states) => ({ ...states, [dayId]: "failed" }));
        setSaveErrors((errors) => ({ ...errors, [dayId]: reason }));
        return;
      }
      setSaveStates((states) => ({ ...states, [dayId]: "saving" }));
      try {
        // Only the fields the route accepts. `id`, `date`, `weekday` and
        // `preview` are the server's to own, and sending them back is a 422.
        const result = await api.saveDay(
          agent.id,
          dayId,
          editableDay(draft),
          current.revision,
        );
        if (activeAgent.current !== agent.id) return;
        setCampaign(result.campaign);
        const stillSame =
          JSON.stringify(draftsRef.current[dayId]) === JSON.stringify(draft);
        setDrafts((all) => {
          const next = { ...all };
          if (stillSame) delete next[dayId];
          return next;
        });
        setSaveStates((states) => ({ ...states, [dayId]: stillSame ? "saved" : "editing" }));
        setSaveErrors((errors) => ({ ...errors, [dayId]: null }));
        if (!stillSame) {
          // Typing continued while this save was in flight. The newer text is
          // still a draft, so schedule the save that carries it — otherwise the
          // last sentence typed during a save would never reach the server.
          if (timers.current[dayId]) clearTimeout(timers.current[dayId]);
          timers.current[dayId] = setTimeout(() => void save(dayId), AUTOSAVE_MS);
        }
        announce("Saved.");
      } catch (err) {
        if (activeAgent.current !== agent.id) return;
        setSaveStates((states) => ({ ...states, [dayId]: "failed" }));
        setSaveErrors((errors) => ({
          ...errors,
          [dayId]: err instanceof ApiError ? err.message : "Save failed. Your draft is kept.",
        }));
        announce("Save failed. Your draft is kept.");
      }
    },
    [agent.id, announce],
  );

  const patch = useCallback(
    (dayId: string, changes: Partial<CampaignDay>, options?: { immediate?: boolean }) => {
      setDrafts((all) => {
        const base =
          all[dayId] ??
          campaignRef.current?.days.find((item) => item.id === dayId) ??
          null;
        if (!base) return all;
        return { ...all, [dayId]: { ...base, ...changes } };
      });
      setSaveStates((states) => ({ ...states, [dayId]: "editing" }));
      if (timers.current[dayId]) clearTimeout(timers.current[dayId]);
      if (options?.immediate) {
        // Let the draft land in state before the save reads it.
        timers.current[dayId] = setTimeout(() => void save(dayId), 60);
      } else {
        timers.current[dayId] = setTimeout(() => void save(dayId), AUTOSAVE_MS);
      }
    },
    [save],
  );

  const saveNow = useCallback(
    (dayId: string) => {
      if (timers.current[dayId]) clearTimeout(timers.current[dayId]);
      void save(dayId);
    },
    [save],
  );

  // Clearing timers on unmount or agent change, and warning on a hard unload.
  useEffect(() => {
    const pending = timers.current;
    function beforeUnload(event: BeforeUnloadEvent) {
      if (Object.keys(draftsRef.current).length > 0) {
        event.preventDefault();
        event.returnValue = "";
      }
    }
    window.addEventListener("beforeunload", beforeUnload);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      for (const id of Object.keys(pending)) clearTimeout(pending[id]);
    };
  }, [agent.id]);

  const setDayStatus = useCallback(
    async (dayId: string, status: CampaignDayStatus | PlacementStatus, placementId?: string) => {
      setBusy(true);
      try {
        const result = await api.setDayStatus(agent.id, dayId, status, placementId);
        if (activeAgent.current !== agent.id) return;
        setCampaign(result.campaign);
        announce(
          placementId
            ? `Marked ${placementWord(status)} for this channel.`
            : status === "done"
              ? "Day marked complete."
              : status === "skipped"
                ? "Day skipped."
                : "Day reopened.",
        );
      } catch (err) {
        if (activeAgent.current !== agent.id) return;
        announce(err instanceof ApiError ? err.message : "That change could not be saved.");
      } finally {
        setBusy(false);
      }
    },
    [agent.id, announce],
  );

  function replace(next: Campaign) {
    // "Keep current plan", applying a revision and saving settings all return a
    // whole campaign. Any unsaved draft would now be an edit of an older
    // revision, so it is replaced by the server's text rather than replayed
    // over it.
    setCampaign(next);
    setDrafts({});
    setSaveStates({});
    setSaveErrors({});
  }

  /* -------------------------------------------------------------- build --- */

  async function build(values: SetupValues, provisional: boolean) {
    setBuildError(null);
    setBuilding(true);
    setStage(provisional ? "Using a provisional plan" : null);
    try {
      const settings: Partial<CampaignSettings> = {
        objective: values.objective,
        audience: values.audience,
        area: values.area,
        channels: values.channels,
        primaryChannel: values.primaryChannel,
        secondaryChannel: values.secondaryChannel,
        dailyMinutes: values.dailyMinutes,
        recordingBlockMinutes: values.recordingBlockMinutes,
        production: values.production,
        startDate: values.startDate,
        timeZone: values.timeZone,
        handles: values.handles,
        notes: values.notes,
      };
      const result = await api.makeCampaign(agent.id, {
        refresh: Boolean(campaign),
        settings,
      });
      if (activeAgent.current !== agent.id) return;
      if (result.campaign) {
        setCampaign(result.campaign);
        setBuilding(false);
        setStage(null);
        setSelectedId(pickInitialDay(result.campaign, todayIso(result.campaign.settings.timeZone)));
        announce("Your 14-day plan is ready.");
        return;
      }
      if (result.jobId) {
        setJobKind("campaign");
        setJobId(result.jobId);
        return;
      }
      setBuilding(false);
      setBuildError("The plan did not start. Try again.");
    } catch (err) {
      if (activeAgent.current !== agent.id) return;
      setBuilding(false);
      setStage(null);
      setBuildError(err instanceof ApiError ? err.message : "The plan could not be built.");
    }
  }

  async function makeProposal(day: number) {
    setBusy(true);
    setBuildError(null);
    try {
      const result = await api.makeProposal(agent.id, day);
      if (activeAgent.current !== agent.id) return;
      if (result.campaign) {
        setCampaign(result.campaign);
        announce("A revision is ready to review.");
      } else if (result.jobId) {
        announce("Building a revision proposal…");
        setJobKind("proposal");
        setJobId(result.jobId);
      }
    } catch (err) {
      if (activeAgent.current !== agent.id) return;
      announce(err instanceof ApiError ? err.message : "The revision could not be proposed.");
    } finally {
      setBusy(false);
    }
  }

  /* ------------------------------------------------------------ context --- */

  const dayOf = useCallback(
    (dayId: string) => drafts[dayId] ?? campaign?.days.find((day) => day.id === dayId),
    [drafts, campaign],
  );

  const value: WorkspaceValue = useMemo(
    () => ({
      agentId: agent.id,
      agentName: campaign?.agentName || agent.name,
      campaign: campaign as Campaign,
      dayOf,
      patch,
      saveNow,
      saveState: (dayId: string) => saveStates[dayId] ?? "idle",
      saveError: (dayId: string) => saveErrors[dayId] ?? null,
      dirty: (dayId: string) => dayId in drafts,
      replace,
      announce,
      setDayStatus,
      selectDay,
      openDayNumber,
      busy,
    }),
    [
      agent.id,
      agent.name,
      campaign,
      dayOf,
      patch,
      saveNow,
      saveStates,
      saveErrors,
      drafts,
      announce,
      setDayStatus,
      selectDay,
      openDayNumber,
      busy,
    ],
  );

  /* -------------------------------------------------------------- render -- */

  if (loading) {
    return (
      <Panel>
        <PanelHead title="Campaign" description="Loading your plan…" />
        <div className="space-y-2 px-5 pb-5" aria-hidden>
          <div className="shimmer h-3 w-full rounded" />
          <div className="shimmer h-3 w-2/3 rounded" />
          <div className="shimmer h-3 w-1/2 rounded" />
        </div>
      </Panel>
    );
  }

  if (loadError && !campaign) {
    return (
      <Panel>
        <PanelHead title="Campaign" />
        <div className="px-5 pb-5">
          <Alert>{loadError}</Alert>
        </div>
      </Panel>
    );
  }

  // First visit, or a failed rebuild with nothing saved yet.
  if (!campaign) {
    return (
      <Panel>
        <PanelHead
          title="Campaign"
          description="A 14-day plan built from your record. Nothing publishes on its own."
          meta={
            onClose ? (
              <button
                type="button"
                onClick={onClose}
                className="btn btn-ghost h-8 px-2.5 text-[11px]"
              >
                Close
              </button>
            ) : undefined
          }
          className="border-b border-line/70"
        />
        <div className="px-4 py-4 sm:px-5">
          <CampaignSetup
            agent={agent}
            initial={setupFromAgent(agent)}
            onBuild={build}
            building={building}
            stage={stage}
            buildError={buildError}
          />
        </div>
        <Announcer message={announcement} />
      </Panel>
    );
  }

  const selected = (selectedId ? dayOf(selectedId) : undefined) ?? campaign.days[0];
  const draftPresent = drafts[selected.id] !== undefined;
  const progress = progressOf(campaign);
  const checkpointDue = REVIEW_DAYS.includes(selected.day) && !hasCheckpoint(campaign, selected.day);

  return (
    <CampaignContext.Provider value={value}>
      <Panel className="min-w-0">
        {/* Header ------------------------------------------------------- */}
        <div className="border-b border-line/70 px-4 pt-4 sm:px-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <h2 className="text-[15px] font-semibold tracking-tight">
                  14-day campaign
                </h2>
                <StatusChip tone="accent">Revision {campaign.revision}</StatusChip>
                {campaign.audit.confidence === "low" && (
                  <StatusChip tone="warn">Provisional</StatusChip>
                )}
              </div>
              <p className="mt-1 text-[11.5px] text-muted">
                {formatLongDate(campaign.days[0].date)} –{" "}
                {formatLongDate(campaign.days[campaign.days.length - 1].date)} · {zoneCity(timeZone)} ·{" "}
                {progress.tasksDone}/{progress.tasksTotal} tasks
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <a
                href={api.campaignExportUrl(agent.id)}
                target="_blank"
                rel="noreferrer noopener"
                className="btn btn-ghost h-9 px-2.5 text-[11px]"
              >
                Export ↗
              </a>
              <a
                href={api.campaignExportUrl(agent.id, true)}
                download={`campaign-${campaign.settings.startDate}.html`}
                className="btn btn-ghost h-9 px-2.5 text-[11px]"
              >
                Download
              </a>
              <button
                type="button"
                onClick={() => setUtility(utility === "settings" ? "none" : "settings")}
                aria-expanded={utility === "settings"}
                className="btn btn-ghost h-9 px-2.5 text-[11px]"
              >
                Settings
              </button>
              {onClose && (
                <button
                  type="button"
                  onClick={onClose}
                  className="btn btn-ghost h-9 px-2.5 text-[11px]"
                >
                  Close
                </button>
              )}
            </div>
          </div>

          <div
            role="tablist"
            aria-label="Campaign sections"
            className="mt-3 flex gap-1 overflow-x-auto scroll-thin"
          >
            {TABS.map((item) => (
              <button
                key={item.id}
                role="tab"
                type="button"
                id={`campaign-tab-${item.id}`}
                aria-selected={tab === item.id}
                aria-controls="campaign-tabpanel"
                onClick={() => selectTab(item.id)}
                className={`shrink-0 border-b-2 px-3 py-2 text-[12px] transition-colors ${
                  tab === item.id
                    ? "border-accentsoft text-foreground"
                    : "border-transparent text-muted hover:text-foreground"
                }`}
              >
                {item.label}
                {item.id === "results" && campaign.checkpoints.length > 0 && (
                  <span className="ml-1.5 text-[10px] tabular-nums text-muted">
                    {campaign.checkpoints.length}
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>

        {utility === "settings" && (
          <SettingsDrawer
            campaign={campaign}
            busy={building}
            onBuild={build}
            onClose={() => setUtility("none")}
            stage={stage}
            error={buildError}
          />
        )}

        {building && (
          <div className="border-b border-line/70 bg-card2/40 px-4 py-2" aria-live="polite">
            <p className="text-[11.5px]">{stage ?? "Rebuilding the plan…"}</p>
          </div>
        )}

        {/* Body --------------------------------------------------------- */}
        <div
          id="campaign-tabpanel"
          role="tabpanel"
          aria-labelledby={`campaign-tab-${tab}`}
          tabIndex={-1}
          className="p-3 sm:p-4"
        >
          {tab === "plan" && (
            /* Two columns from lg: the day list and the work. The preview is a
               panel inside the work column rather than a third rail — the page
               caps its content at 1024 px, and a 296 px rail would leave the
               editor under the brief's 440 px floor. Same rule the brief gives:
               collapse the preview when the parent is narrower. */
            <div className="grid min-w-0 gap-3 lg:grid-cols-[188px_minmax(0,1fr)]">
              <div className="hidden min-w-0 lg:block">
                <div className="lg:sticky lg:top-[76px] lg:max-h-[calc(100vh-96px)]">
                  <DayTimeline
                    campaign={campaign}
                    selectedId={selected.id}
                    onSelect={selectDay}
                    today={today}
                  />
                </div>
              </div>

              <div className="min-w-0 space-y-3">
                <PreLaunchNotice
                  campaign={campaign}
                  today={today}
                  onOpenFirst={() => selectDay(campaign.days[0].id)}
                />
                <FinishedNotice campaign={campaign} today={today} />

                <div className="lg:hidden">
                  <MobileDayPicker
                    campaign={campaign}
                    selectedId={selected.id}
                    onSelect={selectDay}
                    today={today}
                  />
                </div>

                <div className="lg:hidden">
                  <Panel>
                    <details className="group">
                      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-[11px] font-semibold text-foreground/85 [&::-webkit-details-marker]:hidden">
                        <span
                          aria-hidden
                          className="text-[9px] text-muted transition-transform group-open:rotate-90"
                        >
                          ▸
                        </span>
                        Plan context — promise, offer, checkpoints
                      </summary>
                      <div className="border-t border-line/70 p-3">
                        <SideRail campaign={campaign} onOpenDay={openDayNumber} compact />
                      </div>
                    </details>
                  </Panel>
                </div>

                {checkpointDue && resultsOpen !== selected.day && resultsHidden !== selected.day && (
                  <ReviewCard
                    campaign={campaign}
                    day={selected.day}
                    busy={busy}
                    onEnter={() => {
                      setResultsOpen(selected.day);
                      setResultsMode("numbers");
                    }}
                    onObservations={() => {
                      setResultsOpen(selected.day);
                      setResultsMode("observations");
                    }}
                    onLater={() => {
                      setResultsHidden(selected.day);
                      announce("Review card hidden for now. It returns on reload.");
                    }}
                  />
                )}

                {resultsOpen === selected.day && (
                  <Panel className="overflow-hidden">
                    <div className="p-3">
                      <ResultsEntry
                        campaign={campaign}
                        day={selected.day}
                        initialFocus={resultsMode}
                        onDone={(next, deltaRows) => {
                          replace(next);
                          setDeltas(deltaRows);
                          setResultsOpen(null);
                          setResultsHidden(null);
                          announce("Results saved.");
                        }}
                        onCancel={() => setResultsOpen(null)}
                      />
                    </div>
                  </Panel>
                )}

                {deltas.length > 0 && <DeltasTable deltas={deltas} />}

                {campaign.proposal && !proposalOpen && (
                  <button type="button" className="btn btn-ghost h-9 px-3 text-xs" onClick={() => setProposalOpen(true)}>
                    Review pending revision
                  </button>
                )}
                {campaign.proposal && proposalOpen && (
                  <RevisionReview
                    campaign={campaign}
                    proposal={campaign.proposal}
                    onApplied={(next) => {
                      setProposalOpen(false);
                      replace(next);
                      announce("Revision applied.");
                    }}
                    onDeferred={(next) => {
                      replace(next);
                      announce("Your current plan is kept.");
                    }}
                    onLater={() => {
                      setProposalOpen(false);
                      announce("Revision closed. Review it any time from Plan.");
                    }}
                  />
                )}

                <div id="campaign-day" className="min-w-0 scroll-mt-[84px]">
                  <DayEditor
                    key={selected.id}
                    day={selected}
                    campaign={campaign}
                    timeZone={timeZone}
                    today={today}
                    draftPresent={draftPresent}
                    onMakeProposal={makeProposal}
                  />
                </div>
              </div>
            </div>
          )}

          {tab === "presence" && (
            <PresenceReview
              audit={campaign.audit}
              settings={campaign.settings}
              firstVideoDay={campaign.days.find((day) => day.format === "reel")?.day ?? null}
              onOpenDay={() => {
                const video = campaign.days.find((day) => day.format === "reel");
                if (video) {
                  setTab("plan");
                  selectDay(video.id);
                }
              }}
            />
          )}

          {tab === "filming" && (
            <FilmingChecklist
              days={campaign.days}
              onOpenDay={(dayId) => {
                setTab("plan");
                selectDay(dayId);
              }}
            />
          )}

          {tab === "results" && (
            <ResultsTab
              campaign={campaign}
              onOpenDay={openDayNumber}
              onEnterResults={(day) => {
                setTab("plan");
                openDayNumber(day);
                setResultsOpen(day);
              }}
              onProposal={makeProposal}
              busy={busy}
            />
          )}
        </div>

        <Announcer message={announcement} />
      </Panel>
    </CampaignContext.Provider>
  );
}
