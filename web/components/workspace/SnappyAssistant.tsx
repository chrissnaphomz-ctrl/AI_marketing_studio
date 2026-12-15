"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { request } from "@/lib/api";
import { useWorkspace } from "./WorkspaceProvider";
import { SNAPPY_CSS } from "./campaignStyles";
import type { CreativeAsset } from "@/lib/workspace-types";

/**
 * Snappy — the workshop assistant panel.
 *
 * Everything it can do is a structured action the server returned from an
 * allowlist (`/api/workspace/assistant`). The panel never evaluates a script,
 * never sends a free-form URL anywhere, and never starts a costly or destructive
 * operation by itself: a `confirm` action is shown with an intended effect the
 * person has to accept, and the expensive work happens through its own endpoint.
 *
 * The transcript survives a reload in `localStorage`, because a conversation
 * that disappears when someone edits a photo is not one they will use.
 *
 * AI is explicit. Off by default, refused in demo mode, and labelled per reply.
 */

type ActionPayload = {
  tool?: string;
  href?: string;
  campaignId?: string;
  assetId?: string;
  propertyId?: string;
  date?: string;
  url?: string;
  renderVideo?: boolean;
};

type AssistantAction = {
  type: string;
  label: string;
  payload: ActionPayload;
  confirm?: boolean;
};

type AssistantReply = {
  message: string;
  actions: AssistantAction[];
  assets?: CreativeAsset[];
  engine?: "deterministic" | "ai";
  aiNotice?: string;
  mode?: string;
  created?: Record<string, string[]>;
};

type Turn =
  | { role: "you"; text: string }
  | { role: "snappy"; reply: AssistantReply };

const STORE_KEY = "ws.snappy.turns";
const MAX_TURNS = 40;

const TOOL_NAME: Record<string, string> = {
  home: "the dashboard",
  brand: "Brand",
  agent: "Agent",
  properties: "Properties",
  content: "Content",
  website: "Websites",
  design: "Design",
  photos: "Photos",
  video: "Video",
  campaign: "Campaigns",
  calendar: "Calendar",
  insights: "Insights",
  assets: "Assets",
  presentation: "Presentation",
  tour: "the tour",
};

function loadTurns(): Turn[] {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as Turn[];
    return Array.isArray(parsed) ? parsed.slice(-MAX_TURNS) : [];
  } catch {
    // Blocked storage or corrupt value: start a clean conversation.
    return [];
  }
}

export function SnappyAssistant() {
  const { state, mode, refresh, setActivePropertyId, activePropertyId } = useWorkspace();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  // Read once, lazily: a stored transcript is initial state, not an effect.
  const [turns, setTurns] = useState<Turn[]>(loadTurns);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [useAI, setUseAI] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const feedRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORE_KEY, JSON.stringify(turns.slice(-MAX_TURNS)));
    } catch {
      // Persisting the transcript is a convenience, never a requirement.
    }
  }, [turns]);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    feedRef.current?.scrollTo({ top: feedRef.current.scrollHeight });
  }, [turns, busy]);

  const send = useCallback(
    async (text: string) => {
      const message = text.trim();
      if (!message || busy) return;
      setError(null);
      setBusy(true);
      setDraft("");
      setTurns((current) => [...current, { role: "you", text: message }]);
      try {
        const reply = await request<AssistantReply>(`/api/workspace/assistant?mode=${mode}`, {
          method: "POST",
          body: JSON.stringify({
            message,
            propertyId: activePropertyId,
            useAI: useAI && mode !== "demo",
          }),
        });
        setTurns((current) => [...current, { role: "snappy", reply }]);
        if (reply.created) await refresh();
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(false);
      }
    },
    [activePropertyId, busy, mode, refresh, useAI],
  );

  /**
   * Perform one action. Cheap draft actions go through the server's own
   * `/assistant/actions`; navigation is local; the expensive operations keep
   * their dedicated endpoint so this panel can never skip a confirmation.
   */
  async function runAction(action: AssistantAction) {
    setError(null);
    const payload = action.payload ?? {};
    try {
      if (action.type === "open_tool" && payload.href) {
        router.push(mode === "demo" && payload.href.startsWith("/workspace")
          ? `${payload.href}${payload.href.includes("?") ? "&" : "?"}mode=demo`
          : payload.href);
        setOpen(false);
        return;
      }
      if (action.type === "open_asset" && payload.assetId) {
        router.push(`/workspace/assets${mode === "demo" ? "?mode=demo" : ""}`);
        setOpen(false);
        return;
      }
      if (action.type === "set_property" && payload.propertyId) {
        setActivePropertyId(payload.propertyId);
        return;
      }
      if (action.type === "create_campaign" || action.type === "draft_caption" ||
          action.type === "schedule_post") {
        setPending(action.type);
        const result = await request<{ record: { id: string; name?: string } }>(
          `/api/workspace/assistant/actions?mode=${mode}`,
          { method: "POST", body: JSON.stringify({ type: action.type, payload }) },
        );
        await refresh();
        setTurns((current) => [
          ...current,
          {
            role: "snappy",
            reply: {
              message: `${action.label} — saved as ${result.record.name ?? result.record.id}.`,
              actions: [],
              engine: "deterministic",
            },
          },
        ]);
        return;
      }
      if (action.type === "generate_campaign" && payload.campaignId) {
        if (!window.confirm(
          "Generate this campaign's pieces now? It writes real files on this machine; " +
            "nothing is published.",
        ))
          return;
        setPending(action.type);
        const started = await request<{ jobId: string }>(
          `/api/workspace/campaigns/generate?mode=${mode}`,
          {
            method: "POST",
            body: JSON.stringify({
              campaignId: payload.campaignId,
              renderVideo: Boolean(payload.renderVideo),
              useAI: false,
            }),
          },
        );
        router.push(
          `/workspace/campaigns${mode === "demo" ? "?mode=demo" : ""}`,
        );
        setTurns((current) => [
          ...current,
          {
            role: "snappy",
            reply: {
              message:
                "Started. The Campaign studio shows each piece as it lands, and the job " +
                `is ${started.jobId.slice(0, 6)}… — it survives a reload.`,
              actions: [],
              engine: "deterministic",
            },
          },
        ]);
        setOpen(false);
        return;
      }
      if (action.type === "export_campaign" && payload.url) {
        window.location.assign(payload.url);
        return;
      }
      if (action.type === "review_campaign" && payload.campaignId) {
        router.push(`/workspace/campaigns${mode === "demo" ? "?mode=demo" : ""}`);
        setOpen(false);
        return;
      }
      setError("That action has no handler in this build.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setPending(null);
    }
  }

  const last = turns[turns.length - 1];
  const suggestions: string[] = [];
  if (state.properties.length) {
    suggestions.push("Draft a caption for the property in focus");
    suggestions.push("Create a campaign for it on Instagram and email");
    suggestions.push("Put a post on the calendar");
  }
  suggestions.push("What is saved about this property?");

  return (
    <div className="ws-snappy" data-open={open ? "true" : "false"}>
      <style>{SNAPPY_CSS}</style>
      <button
        type="button"
        className="ws-snappy-tab"
        aria-expanded={open}
        aria-controls="ws-snappy-panel"
        onClick={() => setOpen((value) => !value)}
      >
        <span aria-hidden className="ws-snappy-dot" />
        <span>{open ? "Close Snappy" : "Ask Snappy"}</span>
      </button>

      {open && (
        <section id="ws-snappy-panel" className="ws-snappy-panel" aria-label="Snappy assistant">
          <header className="ws-snappy-head">
            <div>
              <strong>Snappy</strong>
              <p>
                {mode === "demo"
                  ? "Demo workspace: answers are generated locally, never by the model."
                  : "Grounded in this workspace only."}
              </p>
            </div>
            <label className="ws-snappy-ai">
              <input
                type="checkbox"
                checked={useAI && mode !== "demo"}
                disabled={mode === "demo"}
                onChange={(event) => setUseAI(event.target.checked)}
              />
              <span>Use AI</span>
            </label>
          </header>

          <div className="ws-snappy-feed" ref={feedRef} aria-live="polite">
            {turns.length === 0 && (
              <div className="ws-snappy-hello">
                <p>
                  I can draft a caption from your saved facts, start a campaign, plan a post
                  and open any studio. I cannot publish anything or see the internet.
                </p>
                <ul>
                  {suggestions.map((suggestion) => (
                    <li key={suggestion}>
                      <button type="button" onClick={() => void send(suggestion)}>
                        {suggestion}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {turns.map((turn, index) =>
              turn.role === "you" ? (
                <p key={index} className="ws-snappy-you">
                  {turn.text}
                </p>
              ) : (
                <div key={index} className="ws-snappy-reply">
                  <p>{turn.reply.message}</p>
                  {turn.reply.aiNotice && (
                    <p className="ws-snappy-notice">{turn.reply.aiNotice}</p>
                  )}
                  {turn.reply.engine === "ai" && (
                    <p className="ws-snappy-engine">Written by the model, from this workspace.</p>
                  )}
                  {turn.reply.assets && turn.reply.assets.length > 0 && (
                    <div className="ws-snappy-asset">
                      <strong>Saved a draft asset</strong>
                      <span>{turn.reply.assets[0].name}</span>
                    </div>
                  )}
                  {turn.reply.actions.length > 0 && (
                    <div className="ws-snappy-actions">
                      {turn.reply.actions.map((action) => (
                        <button
                          key={`${action.type}-${action.label}`}
                          type="button"
                          data-confirm={action.confirm ? "true" : "false"}
                          disabled={pending !== null}
                          title={
                            action.confirm
                              ? "This is the expensive step; you will confirm before it runs."
                              : action.type === "open_tool"
                                ? `Open ${TOOL_NAME[action.payload.tool ?? ""] ?? action.payload.tool}`
                                : action.label
                          }
                          onClick={() => void runAction(action)}
                        >
                          {pending === action.type ? "Working…" : action.label}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ),
            )}

            {busy && (
              <p className="ws-snappy-thinking" role="status">
                Thinking about your workspace…
              </p>
            )}
            {error && (
              <p className="ws-snappy-notice" role="alert">
                {error}
              </p>
            )}
          </div>

          <form
            className="ws-snappy-form"
            onSubmit={(event) => {
              event.preventDefault();
              void send(draft);
            }}
          >
            <input
              ref={inputRef}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Ask for a caption, a campaign, or a studio…"
              maxLength={2000}
              aria-label="Message Snappy"
            />
            <button type="submit" disabled={busy || !draft.trim()}>
              Send
            </button>
          </form>

          {turns.length > 0 && (
            <button
              type="button"
              className="ws-snappy-clear"
              onClick={() => setTurns([])}
            >
              Clear conversation
            </button>
          )}
          {last && last.role === "snappy" && last.reply.mode === "demo" && (
            <p className="ws-snappy-foot">
              Demo workspace: every name, fact and asset here is fictional and drawn locally.
            </p>
          )}
        </section>
      )}
    </div>
  );
}
