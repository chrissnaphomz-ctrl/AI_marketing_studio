"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { AgentPayload, CopyResult, ListingDetail } from "@/lib/types";

const TONES = [
  { id: "warm", label: "Warm", detail: "Friendly, human, how it feels to live in" },
  { id: "luxury", label: "Luxury", detail: "Restrained, architectural" },
  { id: "punchy", label: "Punchy", detail: "Short, declarative" },
  { id: "professional", label: "Professional", detail: "Neutral MLS remark" },
];

const FOCUS = ["location", "light", "outdoor space", "recent updates", "layout", "privacy"];

export function DescriptionStudio({ listing }: { listing: ListingDetail }) {
  const [tone, setTone] = useState(listing.copy?.tone ?? "warm");
  const [notes, setNotes] = useState("");
  const [focus, setFocus] = useState<string[]>([]);
  const [words, setWords] = useState(180);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CopyResult | null>(() =>
    listing.copy
      ? {
          draft: listing.copy.draft,
          safeText: listing.copy.safe_text,
          edits: listing.copy.edits,
          tone: listing.copy.tone,
          model: listing.copy.model,
        }
      : null,
  );
  const [text, setText] = useState(listing.copy?.safe_text ?? "");
  const [copied, setCopied] = useState(false);
  const [showDraft, setShowDraft] = useState(false);

  // `undefined` while the fetch is in flight, `null` when nobody is confirmed.
  // The listing payload only carries the MLS listing agent, and that is not
  // whose voice this copy is written in.
  const [agent, setAgent] = useState<AgentPayload | null | undefined>(undefined);

  const p = listing.property;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { agent: current } = await api.currentAgent();
        if (!cancelled) setAgent(current);
      } catch {
        // No profile is not an error here; the hint just stays absent.
        if (!cancelled) setAgent(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      const copy = await api.describe(listing.listingId, {
        tone,
        agent_notes: notes,
        focus,
        word_target: words,
      });
      setResult(copy);
      setText(copy.safeText);
      setShowDraft(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Copy generation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  }

  return (
    <div className="grid gap-4 xl:grid-cols-[320px_1fr]">
      {/* What the model uses ------------------------------------------------- */}
      <div className="panel h-fit p-4">
        <div className="mb-3 text-[10px] tracking-widest text-muted uppercase">
          What the model uses
        </div>

        <dl className="space-y-1.5 text-xs">
          <Row label="Address" value={p.address.full || "—"} />
          <Row
            label="Beds / baths"
            value={`${p.beds ?? "—"} bd · ${p.bathsText ?? p.baths ?? "—"}`}
          />
          <Row label="Living area" value={p.sqft ? `${p.sqft.toLocaleString()} sqft` : "—"} />
          <Row label="Year built" value={p.yearBuilt ? String(p.yearBuilt) : "—"} />
          <Row label="Price" value={p.listPrice ? `$${p.listPrice.toLocaleString()}` : "—"} />
        </dl>

        <div className="my-4 h-px bg-line" />

        <div className="mb-2 text-[10px] tracking-widest text-muted uppercase">Tone</div>
        <div className="grid grid-cols-2 gap-1.5">
          {TONES.map((item) => (
            <button
              key={item.id}
              onClick={() => setTone(item.id)}
              title={item.detail}
              className={`chip px-2.5 py-1.5 text-center text-xs ${
                tone === item.id ? "chip-active" : ""
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="mt-4 mb-2 text-[10px] tracking-widest text-muted uppercase">
          Emphasize
        </div>
        <div className="flex flex-wrap gap-1.5">
          {FOCUS.map((item) => {
            const active = focus.includes(item);
            return (
              <button
                key={item}
                onClick={() =>
                  setFocus(active ? focus.filter((f) => f !== item) : [...focus, item])
                }
                className={`chip px-2.5 py-1 text-xs ${active ? "chip-active" : ""}`}
              >
                {item}
              </button>
            );
          })}
        </div>

        <div className="mt-4 mb-2 flex items-center justify-between text-[10px] tracking-widest text-muted uppercase">
          <span>Length</span>
          <span className="font-mono text-foreground">{words} words</span>
        </div>
        <input
          type="range"
          min={80}
          max={400}
          step={10}
          value={words}
          onChange={(e) => setWords(Number(e.target.value))}
          className="w-full accent-[var(--accent)]"
        />

        <div className="mt-4 mb-2 text-[10px] tracking-widest text-muted uppercase">
          Agent notes
        </div>
        {agent && (agent.name || agent.brokerage) && (
          <p className="mb-2 text-[11px] leading-snug text-muted">
            In the voice of{" "}
            {[agent.name, agent.brokerage].filter(Boolean).join(" · ")}
          </p>
        )}
        <textarea
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          rows={4}
          placeholder="Great street, kitchen is original, deck needs work…"
          className="field w-full resize-none p-2.5 text-xs leading-relaxed"
        />

        <button
          onClick={generate}
          disabled={busy}
          className="btn btn-primary mt-4 h-10 w-full text-sm"
        >
          {busy ? "Writing…" : result ? "Rewrite description" : "Write the description"}
        </button>
        {busy && (
          <p className="mt-2 text-[11px] text-muted">
            One draft, then a fair-housing pass. About 15–25 seconds.
          </p>
        )}
        {error && <p className="mt-2 text-[11px] text-bad">{error}</p>}
      </div>

      {/* Output --------------------------------------------------------------- */}
      <div className="min-w-0 space-y-3">
        {!result && !busy && (
          <EmptyState property={p.address.full} />
        )}

        {busy && !result && (
          <div className="panel space-y-3 p-5">
            {[92, 100, 96, 84, 88, 60].map((width, index) => (
              <div
                key={index}
                className="shimmer h-3 rounded"
                style={{ width: `${width}%` }}
              />
            ))}
          </div>
        )}

        {result && (
          <>
            <div className="panel p-5">
              <div className="mb-3 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="text-[10px] tracking-widest text-muted uppercase">
                    {showDraft ? "Original draft" : "Final copy"}
                  </span>
                  <span className="rounded-full border border-line px-2 py-0.5 text-[10px] text-muted">
                    {result.tone}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  {result.edits.length > 0 && (
                    <button
                      onClick={() => setShowDraft((v) => !v)}
                      className="btn btn-ghost h-7 px-2.5 text-[11px]"
                    >
                      {showDraft ? "Show cleaned" : "Show original"}
                    </button>
                  )}
                  <button onClick={copy} className="btn btn-ghost h-7 px-2.5 text-[11px]">
                    {copied ? "Copied ✓" : "Copy"}
                  </button>
                </div>
              </div>

              <textarea
                value={showDraft ? result.draft : text}
                onChange={(e) => setText(e.target.value)}
                readOnly={showDraft}
                rows={15}
                className="field w-full resize-y p-4 text-sm leading-7 max-w-[68ch]"
              />
              <div className="mt-2 flex items-center justify-between text-[11px] text-muted">
                <span>
                  {text.trim().split(/\s+/).filter(Boolean).length} words · model{" "}
                  <span className="font-mono">{result.model}</span>
                </span>
                <span>Editable — fix anything before you send it out.</span>
              </div>
            </div>

            <FairHousingPanel edits={result.edits} />
          </>
        )}
      </div>
    </div>
  );
}

function FairHousingPanel({ edits }: { edits: CopyResult["edits"] }) {
  if (edits.length === 0) {
    return (
      <div className="panel border-good/30 bg-good/[0.04] p-4">
        <div className="flex items-center gap-2 text-sm text-good">
          <span>✓</span> Fair housing check passed
        </div>
        <p className="mt-1 text-xs text-muted">
          No phrases that state or imply a preference based on a protected class.
        </p>
      </div>
    );
  }

  return (
    <div className="panel border-warn/30 p-4">
      <div className="mb-3 flex items-center gap-2 text-sm text-warn">
        <span>⚠</span> Fair housing check — {edits.length} phrase
        {edits.length === 1 ? "" : "s"} rewritten
      </div>
      <ul className="space-y-2.5">
        {edits.map((edit, index) => (
          <li key={index} className="panel-2 p-3 text-xs">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="rounded bg-bad/10 px-1.5 py-0.5 text-bad line-through">
                {edit.original}
              </span>
              <span className="text-muted">→</span>
              <span className="rounded bg-good/10 px-1.5 py-0.5 text-good">
                {edit.replacement}
              </span>
              <span className="ml-auto rounded-full border border-line px-2 py-0.5 text-[10px] text-muted">
                {edit.category}
              </span>
            </div>
            {edit.reason && <p className="mt-1.5 text-muted">{edit.reason}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function EmptyState({ property }: { property: string }) {
  return (
    <div className="panel flex min-h-[280px] flex-col items-center justify-center p-8 text-center">
      <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-full border border-line text-muted">
        ✎
      </div>
      <p className="text-sm">No description yet</p>
      <p className="mt-1 max-w-sm text-xs text-muted">
        Pick a tone, add anything the MLS does not say, and hit write. The draft
        gets a fair-housing pass before you see it.
      </p>
      <p className="mt-4 font-mono text-[11px] text-muted">{property}</p>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline gap-3">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 flex-1 text-right break-words">{value}</dd>
    </div>
  );
}
