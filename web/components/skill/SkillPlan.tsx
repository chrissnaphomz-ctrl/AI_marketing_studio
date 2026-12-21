"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { AgentPayload, SkillCampaign, SkillDay } from "@/lib/types";
import { Alert, Disclosure, Panel, PanelHead, StatusChip } from "@/components/ui";

const POLL_MS = 2500;

const FORMAT_LABEL: Record<string, string> = {
  reel: "Reel",
  carousel: "Carousel",
  story: "Story",
  static: "Static",
  text: "Text post",
};

const OBJECTIVE_TONE: Record<string, "good" | "warn" | "muted"> = {
  inquiries: "good",
  recognition: "warn",
  visibility: "muted",
};

function Caption({ text }: { text: string }) {
  return (
    <pre className="mt-1.5 max-h-64 overflow-auto rounded-control border border-line/70 bg-surface px-3 py-2 font-sans text-meta leading-relaxed whitespace-pre-wrap text-foreground/90 scroll-thin">
      {text}
    </pre>
  );
}

function Creative({ day }: { day: SkillDay }) {
  const creative = day.creative;
  if (!creative) return null;

  if (creative.reel) {
    const reel = creative.reel;
    return (
      <div className="mt-2">
        <p className="text-meta text-muted">
          <span className="font-medium text-foreground/80">Hook.</span> {reel.hook}
          {reel.runtimeSeconds ? ` · ${reel.runtimeSeconds}s` : ""}
        </p>
        <ol className="mt-2 space-y-1.5">
          {reel.scenes.map((scene, index) => (
            <li key={`${scene.at}-${index}`} className="rounded-control border border-line/60 px-2.5 py-2">
              <div className="flex flex-wrap items-baseline gap-x-2 text-meta">
                <span className="font-mono text-eyebrow text-muted">{scene.at}</span>
                <span className="text-foreground/90">{scene.spoken}</span>
              </div>
              <p className="mt-0.5 text-meta text-muted">
                overlay “{scene.overlay}” · {scene.visual}
              </p>
              <Disclosure summary="Video prompt" meta={scene.negative ? "negative prompt set" : undefined}>
                <p className="text-meta leading-relaxed">{scene.videoPrompt}</p>
                {scene.negative && (
                  <p className="mt-1 text-meta leading-relaxed text-muted">
                    <span className="font-medium">Negative.</span> {scene.negative}
                  </p>
                )}
              </Disclosure>
            </li>
          ))}
        </ol>
        {reel.voiceover && (
          <p className="mt-2 text-meta text-muted">
            <span className="font-medium text-foreground/80">Voiceover.</span>{" "}
            {[reel.voiceover.tone, reel.voiceover.pace].filter(Boolean).join(" · ")}
          </p>
        )}
      </div>
    );
  }

  if (creative.carousel) {
    const slides = creative.carousel;
    return (
      <div className="mt-2">
        <p className="text-meta text-muted">
          <span className="font-medium text-foreground/80">Cover.</span> {slides.cover}
        </p>
        <ol className="mt-2 space-y-1.5">
          {slides.slides.map((slide) => (
            <li key={slide.n} className="rounded-control border border-line/60 px-2.5 py-2">
              <p className="text-meta font-medium">{slide.headline}</p>
              {slide.body && <p className="mt-0.5 text-meta text-muted">{slide.body}</p>}
              {slide.imagePrompt && (
                <Disclosure summary="Image prompt">
                  <p className="text-meta leading-relaxed">{slide.imagePrompt}</p>
                </Disclosure>
              )}
            </li>
          ))}
        </ol>
        {slides.finalAction && (
          <p className="mt-2 text-meta text-muted">
            <span className="font-medium text-foreground/80">Final slide.</span> {slides.finalAction}
          </p>
        )}
      </div>
    );
  }

  if (creative.static) {
    return (
      <div className="mt-2">
        <p className="text-meta font-medium">{creative.static.headline}</p>
        <p className="mt-1 text-meta whitespace-pre-wrap text-foreground/90">{creative.static.body}</p>
        {creative.static.imagePrompt && (
          <Disclosure summary="Image prompt" meta={creative.static.negative ? "negative prompt set" : undefined}>
            <p className="text-meta leading-relaxed">{creative.static.imagePrompt}</p>
          </Disclosure>
        )}
      </div>
    );
  }

  if (creative.story) {
    return (
      <ol className="mt-2 space-y-1.5">
        {creative.story.frames.map((frame) => (
          <li key={frame.n} className="rounded-control border border-line/60 px-2.5 py-2">
            <p className="text-meta">{frame.text}</p>
            <p className="mt-0.5 text-meta text-muted">
              {frame.sticker !== "none" ? `${frame.sticker} · ` : ""}
              {frame.visual}
            </p>
          </li>
        ))}
      </ol>
    );
  }

  return null;
}

function DayCard({ day }: { day: SkillDay }) {
  return (
    <article
      id={`skill-day-${day.day}`}
      role="tabpanel"
      aria-label={`Day ${day.day}: ${day.concept}`}
      className="rounded-panel border border-line/70 bg-card2/20 p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-meta text-muted">
          Day {day.day} · {day.weekday} {day.date}
        </span>
        <StatusChip tone="muted">{FORMAT_LABEL[day.format] ?? day.format}</StatusChip>
        <StatusChip tone={OBJECTIVE_TONE[day.objective] ?? "muted"}>{day.objective}</StatusChip>
        <span className="text-meta text-muted">{day.minutes} min</span>
      </div>

      <p className="mt-2 text-meta font-medium">{day.concept}</p>
      <p className="mt-1 text-meta leading-relaxed text-muted">{day.rationale}</p>

      <Creative day={day} />

      <div className="mt-3 space-y-2">
        {day.placements.map((placement) => (
          <div key={`${placement.channel}-${placement.time}`}>
            <p className="text-meta text-muted">
              <span className="font-medium text-foreground/80">{placement.channel}</span> at{" "}
              {placement.time} — {placement.cta}
            </p>
            {placement.caption && <Caption text={placement.caption} />}
          </div>
        ))}
      </div>

      {day.media.length > 0 && (
        <Disclosure summary={`Media to generate (${day.media.length})`}>
          <ul className="space-y-1.5">
            {day.media.map((item) => (
              <li key={item.id} className="text-meta leading-relaxed">
                <span className="font-mono text-eyebrow text-muted">
                  {item.id} · {item.kind} · {item.aspect}
                  {item.seconds ? ` · ${item.seconds}s` : ""}
                </span>
                <p>{item.prompt || item.note}</p>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}

      {day.checklist.length > 0 && (
        <Disclosure summary={`Checklist (${day.checklist.length})`}>
          <ul className="list-disc space-y-1 pl-4 text-meta">
            {day.checklist.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </Disclosure>
      )}
    </article>
  );
}

export function SkillPlan({ agent }: { agent: AgentPayload }) {
  const [campaign, setCampaign] = useState<SkillCampaign | null>(null);
  const [selectedDay, setSelectedDay] = useState(1);
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failure, setFailure] = useState<SkillCampaign["qa"] | null>(null);

  const active = useRef(true);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const apply = useCallback((data: Awaited<ReturnType<typeof api.skillCampaign>>) => {
    const nextCampaign = data.campaign;
    setCampaign(nextCampaign);
    if (nextCampaign?.days.length) {
      setSelectedDay((current) =>
        nextCampaign.days.some((day) => day.day === current)
          ? current
          : nextCampaign.days[0].day,
      );
    }
  }, []);

  const watch = useCallback(
    (jobId: string) => {
      setRunning(true);
      async function poll() {
        try {
          const job = await api.job(jobId);
          if (!active.current) return;
          if (job.status === "failed") {
            setRunning(false);
            setStage(null);
            setError(job.error || "The plan did not pass its checks. Nothing was saved.");
            const report = (job.result as { report?: SkillCampaign["qa"] } | null)?.report;
            setFailure(report ?? null);
            return;
          }
          if (job.status === "done") {
            setRunning(false);
            setStage(null);
            setFailure(null);
            apply(await api.skillCampaign(agent.id));
            return;
          }
          setStage((job.result as { stage?: string } | null)?.stage ?? "Working");
          timer.current = setTimeout(poll, POLL_MS);
        } catch (exc) {
          if (!active.current) return;
          setRunning(false);
          setError(exc instanceof Error ? exc.message : String(exc));
        }
      }
      void poll();
    },
    [agent.id, apply],
  );

  useEffect(() => {
    active.current = true;
    async function load() {
      try {
        const data = await api.skillCampaign(agent.id);
        if (!active.current) return;
        apply(data);
        if (data.jobId) watch(data.jobId);
      } catch (exc) {
        if (active.current) setError(exc instanceof Error ? exc.message : String(exc));
      }
    }
    void load();
    return () => {
      active.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [agent.id, apply, watch]);

  async function build(refresh: boolean) {
    setError(null);
    setFailure(null);
    setRunning(true);
    setStage("Starting");
    try {
      const result = await api.makeSkillCampaign(agent.id, { refresh });
      if ("jobId" in result && result.jobId) {
        watch(result.jobId);
      } else if ("campaign" in result) {
        setCampaign(result.campaign);
        if (result.campaign.days.length) setSelectedDay(result.campaign.days[0].day);
        setRunning(false);
        setStage(null);
      }
    } catch (exc) {
      setRunning(false);
      setStage(null);
      setError(exc instanceof Error ? exc.message : String(exc));
    }
  }

  const qa = campaign?.qa;
  const regenerated = qa?.regenerated?.length ?? 0;
  const stageFailures = [
    { label: "Context", attempts: failure?.contextAttempts },
    { label: "Outline", attempts: failure?.outlineAttempts },
    { label: "Email sequence", attempts: failure?.sequenceAttempts },
    { label: "Playbooks", attempts: failure?.playbookAttempts },
  ].flatMap(({ label, attempts }) =>
    (attempts ?? []).map((attempt) => ({ label, ...attempt })),
  );
  const activeDay =
    campaign?.days.find((day) => day.day === selectedDay) ?? campaign?.days[0];

  return (
    <Panel id="skill-plan">
      <PanelHead
        icon="◆"
        title="The seven-day plan"
        description="Seven distinct days of copy and media prompts, planned from the skills library and gated before it is saved. Email, LinkedIn, Instagram and Facebook."
        meta={
          <>
            {campaign && (
              <a
                className="btn btn-ghost h-11 lg:h-9 px-3 text-meta"
                href={api.skillCampaignExportUrl(agent.id, true)}
              >
                Download
              </a>
            )}
            <button
              type="button"
              className="btn btn-ghost h-11 lg:h-9 px-4 text-meta"
              disabled={running}
              onClick={() => void build(Boolean(campaign))}
            >
              {running ? "Building…" : campaign ? "Rebuild" : "Build the plan"}
            </button>
          </>
        }
        className="border-b border-line/70"
      />

      {error && (
        <div className="px-4 py-3 sm:px-5">
          <Alert tone="bad">{error}</Alert>
        </div>
      )}

      {failure && (
        <div className="px-4 pb-3 sm:px-5">
          <Disclosure summary="What the quality gates rejected" meta="nothing was saved">
            <ul className="space-y-1 text-meta">
              {stageFailures.map((attempt) => (
                <li key={`${attempt.label}-${attempt.attempt}`}>
                  <span className="font-medium">
                    {attempt.label}, attempt {attempt.attempt}:
                  </span>{" "}
                  {attempt.issues.join("; ")}
                </li>
              ))}
              {(failure.attempts ?? []).map((attempt) => (
                <li key={attempt.attempt}>
                  <span className="font-medium">Attempt {attempt.attempt}:</span>{" "}
                  {attempt.failingDays.length
                    ? `days ${attempt.failingDays.join(", ")}`
                    : "clean"}
                </li>
              ))}
            </ul>
          </Disclosure>
        </div>
      )}

      {running && (
        <div className="px-4 py-4 sm:px-5" role="status" aria-live="polite">
          <p className="text-meta text-muted">
            Building the plan — {stage ?? "working"}. Six to twelve model calls; you can leave this
            page and come back.
          </p>
          <div className="mt-3 h-1 w-full overflow-hidden rounded-full bg-line/50" aria-hidden>
            <div className="h-full w-1/3 animate-pulse rounded-full bg-accentsoft/70" />
          </div>
        </div>
      )}

      {!running && !campaign && !error && (
        <p className="px-4 py-4 text-meta text-muted sm:px-5">
          No seven-day plan yet. Building one uses the marketing skills already vendored in this
          repository, checks every price and address against the record above, and refuses to save a
          day that fails.
        </p>
      )}

      {campaign && (
        <div className="space-y-4 px-4 py-4 sm:px-5">
          <div className="flex flex-wrap items-center gap-2">
            <StatusChip tone={qa?.passed ? "good" : "warn"} title="Every day passed schema, facts, variety and copy review">
              {qa?.passed ? "Gates passed" : "Gates not confirmed"}
            </StatusChip>
            <span className="text-meta text-muted">
              {campaign.campaign.startDate} → {campaign.campaign.endDate} ·{" "}
              {campaign.campaign.postingDays} days · {campaign.campaign.channels.join(", ")}
            </span>
            {qa && (
              <span className="text-meta text-muted">
                · {qa.attempts?.length ?? 1} attempt{(qa.attempts?.length ?? 1) === 1 ? "" : "s"}
                {regenerated ? ` · ${regenerated} day${regenerated === 1 ? "" : "s"} regenerated` : ""}
                {qa.reviewedBy ? " · copy-edited" : ""}
              </span>
            )}
          </div>

          <Disclosure
            summary="Campaign direction"
            meta={campaign.context.offer?.name || "audience and positioning"}
          >
            <p className="text-meta text-muted">
              <span className="font-medium text-foreground/80">Audience.</span>{" "}
              {campaign.context.audience}
            </p>
            <p className="mt-1 text-meta text-muted">
              <span className="font-medium text-foreground/80">Positioning.</span>{" "}
              {campaign.context.positioning}
            </p>
            {campaign.context.offer?.name && (
              <p className="mt-1 text-meta text-muted">
                <span className="font-medium text-foreground/80">Offer.</span>{" "}
                {campaign.context.offer.name}
                {campaign.context.offer.deliverable
                  ? ` — ${campaign.context.offer.deliverable}`
                  : ""}
              </p>
            )}
          </Disclosure>

          <section aria-labelledby="skill-day-picker-title">
            <div className="mb-2 flex items-baseline justify-between gap-3">
              <h3 id="skill-day-picker-title" className="text-meta font-medium">
                Pick a day
              </h3>
              <span className="text-eyebrow text-muted">One day at a time</span>
            </div>
            <div
              role="tablist"
              aria-label="Seven-day plan"
              className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7"
            >
              {campaign.days.map((day) => {
                const selected = day.day === activeDay?.day;
                return (
                  <button
                    key={day.day}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-controls={`skill-day-${day.day}`}
                    onClick={() => setSelectedDay(day.day)}
                    className={`min-h-20 rounded-control border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50 ${
                      selected
                        ? "border-accent/60 bg-accent/10 text-foreground"
                        : "border-line/70 bg-card2/30 text-muted hover:border-line hover:text-foreground"
                    }`}
                  >
                    <span className="block text-eyebrow tracking-[0.12em] uppercase">
                      Day {day.day}
                    </span>
                    <span className="mt-1 block truncate text-meta font-medium">
                      {day.weekday}
                    </span>
                    <span className="mt-0.5 block truncate text-eyebrow">
                      {FORMAT_LABEL[day.format] ?? day.format}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          {activeDay && <DayCard key={activeDay.day} day={activeDay} />}

          {campaign.sequences.length > 0 && (
            <Disclosure summary={`Email sequence (${campaign.sequences[0].emails.length} emails)`}>
              <p className="text-meta text-muted">
                {campaign.sequences[0].name} — {campaign.sequences[0].trigger}
              </p>
              <ol className="mt-2 space-y-2">
                {campaign.sequences[0].emails.map((email) => (
                  <li key={email.n} className="rounded-control border border-line/60 px-2.5 py-2">
                    <p className="text-meta font-medium">
                      {email.n}. {email.subject}{" "}
                      <span className="font-normal text-muted">{email.send}</span>
                    </p>
                    <Caption text={email.body} />
                  </li>
                ))}
              </ol>
            </Disclosure>
          )}

          {campaign.playbooks.playbooks.length > 0 && (
            <Disclosure
              summary={`How to post (${campaign.playbooks.playbooks.map((b) => b.channel).join(", ")})`}
            >
              <ul className="space-y-3">
                {campaign.playbooks.playbooks.map((book) => (
                  <li key={book.channel}>
                    <p className="text-meta font-medium">{book.channel}</p>
                    <p className="text-meta text-muted">
                      {book.account} · {book.cadence}
                    </p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-meta">
                      {book.rules.map((rule, index) => (
                        <li key={index}>{rule}</li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            </Disclosure>
          )}

          <Disclosure summary={`Skills used (${campaign.roster.roster.length})`}>
            <ul className="space-y-1 text-meta">
              {campaign.roster.roster.map((item, index) => (
                <li key={`${item.skill}-${index}`}>
                  <span className="font-medium">{item.skill}</span>{" "}
                  <span className="text-muted">({item.stage}) — {item.reason}</span>
                </li>
              ))}
              {campaign.roster.skipped.map((item, index) => (
                <li key={`skip-${item.skill}-${index}`} className="text-muted">
                  <span className="font-medium">not loaded: {item.skill}</span> — {item.reason}
                </li>
              ))}
            </ul>
          </Disclosure>
        </div>
      )}
    </Panel>
  );
}
