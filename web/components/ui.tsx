"use client";

import type { ReactNode } from "react";

/**
 * Small presentation primitives shared by the profile page's panels. They exist
 * so the five sections agree on heading size, rhythm and status vocabulary --
 * the previous page had three different header treatments and two different
 * ways to say "we could not check this".
 *
 * Nothing here knows about agent data; the honesty rules live in the panels.
 */

export function Monogram({
  name,
  size = "md",
}: {
  name: string;
  size?: "sm" | "md" | "lg";
}) {
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");

  const dimensions =
    size === "lg"
      ? "h-14 w-14 rounded-2xl text-lg"
      : size === "sm"
        ? "h-9 w-9 rounded-xl text-[12px]"
        : "h-11 w-11 rounded-xl text-[13px]";

  return (
    <div
      aria-hidden
      className={`flex shrink-0 items-center justify-center border border-accentsoft/25 bg-gradient-to-br from-accent/30 to-accent/5 font-semibold tracking-wide text-accentsoft ${dimensions}`}
    >
      {initials || "—"}
    </div>
  );
}

export function Panel({
  children,
  className = "",
  id,
}: {
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  return (
    <section id={id} className={`panel overflow-hidden ${className}`}>
      {children}
    </section>
  );
}

/**
 * The one section header. `icon` is a glyph, `meta` the right-hand slot (a
 * count, a button), `description` an optional one-line explanation of what the
 * section is for -- worth the space in a page a first-time user sees once.
 */
export function PanelHead({
  icon,
  title,
  description,
  meta,
  className = "",
}: {
  icon?: string;
  title: string;
  description?: string;
  meta?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`flex flex-wrap items-start justify-between gap-x-3 gap-y-2 px-4 py-3 sm:px-5 ${className}`}
    >
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {icon && (
            <span
              aria-hidden
              className="inline-flex h-5 w-5 items-center justify-center rounded-md border border-accentsoft/30 bg-accent/15 text-[9px] text-accentsoft"
            >
              {icon}
            </span>
          )}
          <h2 className="text-[11px] font-semibold tracking-[0.13em] text-foreground/90 uppercase">
            {title}
          </h2>
        </div>
        {description && (
          <p className="mt-1.5 max-w-md text-[12px] leading-snug text-muted">
            {description}
          </p>
        )}
      </div>
      {meta && <div className="flex shrink-0 items-center gap-2">{meta}</div>}
    </div>
  );
}

export function StatTile({
  label,
  value,
  title,
  className = "",
}: {
  label: string;
  value: string;
  /** Full-precision value when `value` is abbreviated. */
  title?: string;
  className?: string;
}) {
  return (
    <div
      className={`rounded-xl border border-line bg-card2/60 px-3 py-2.5 ${className}`}
    >
      <div className="text-[9.5px] tracking-[0.12em] text-muted uppercase">
        {label}
      </div>
      <div
        title={title}
        className="mt-1 text-[15px] leading-none font-medium tabular-nums"
      >
        {value}
      </div>
    </div>
  );
}

type Tone = "good" | "warn" | "bad" | "muted" | "accent";

const TONES: Record<Tone, string> = {
  good: "border-good/30 bg-good/10 text-good",
  warn: "border-warn/30 bg-warn/10 text-warn",
  bad: "border-bad/30 bg-bad/10 text-bad",
  muted: "border-line bg-card2 text-muted",
  accent: "border-accentsoft/30 bg-accent/15 text-accentsoft",
};

export function StatusChip({
  tone = "muted",
  children,
  title,
}: {
  tone?: Tone;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] leading-[1.5] font-medium ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

/** An inline message. Errors are `bad`, "we could not check" is `warn`. */
export function Alert({
  tone = "bad",
  children,
  role = "alert",
}: {
  tone?: "bad" | "warn";
  children: ReactNode;
  role?: "alert" | "status";
}) {
  const styles =
    tone === "warn"
      ? "border-warn/25 bg-warn/[0.06] text-warn"
      : "border-bad/35 bg-bad/[0.06] text-bad";
  return (
    <div
      role={role}
      className={`rounded-xl border px-3.5 py-2.5 text-[12.5px] leading-relaxed ${styles}`}
    >
      {children}
    </div>
  );
}

/**
 * Native `<details>`: keyboard support and no state. Used for everything that
 * is true but secondary -- sources, warnings, what could not be read -- so the
 * page can be honest without putting caveats above the answer.
 */
export function Disclosure({
  summary,
  meta,
  children,
}: {
  summary: string;
  meta?: ReactNode;
  children: ReactNode;
}) {
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-[11px] tracking-[0.06em] text-muted uppercase transition-colors hover:text-foreground [&::-webkit-details-marker]:hidden">
        <span
          aria-hidden
          className="inline-block text-[9px] transition-transform group-open:rotate-90"
        >
          ▸
        </span>
        <span>{summary}</span>
        {meta && (
          <span className="ml-auto text-[10.5px] normal-case tracking-normal text-muted/80">
            {meta}
          </span>
        )}
      </summary>
      <div className="mt-2.5">{children}</div>
    </details>
  );
}
