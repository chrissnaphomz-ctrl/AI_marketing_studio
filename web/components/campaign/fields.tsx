"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Small editable primitives shared by the format editors. Each one is a
 * labelled, focus-visible control; a `field` textarea grows with its content so
 * a 40-word spoken scene never hides inside a 3-line box.
 */

export function TextField({
  label,
  value,
  onChange,
  hint,
  placeholder,
  rows = 1,
  maxLength,
  disabled,
  mono,
  className = "",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  placeholder?: string;
  rows?: number;
  maxLength?: number;
  disabled?: boolean;
  mono?: boolean;
  className?: string;
}) {
  return (
    <label className={`block ${className}`}>
      <span className="mb-1 flex items-baseline justify-between gap-2">
        <span className="text-eyebrow tracking-[0.12em] text-muted uppercase">
          {label}
        </span>
        {maxLength !== undefined && (
          <span
            className={`font-mono text-eyebrow tabular-nums ${
              value.length > maxLength * 0.95 ? "text-warn" : "text-muted/70"
            }`}
          >
            {value.length}/{maxLength}
          </span>
        )}
      </span>
      <textarea
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        rows={rows}
        maxLength={maxLength}
        disabled={disabled}
        spellCheck
        className={`field w-full resize-y px-3 py-2 text-script leading-relaxed ${mono ? "font-mono text-meta" : ""}`}
      />
      {hint && <span className="mt-1 block text-meta leading-snug text-muted">{hint}</span>}
    </label>
  );
}

/** A one-line input for times, names and short labels. */
export function LineField({
  label,
  value,
  onChange,
  hint,
  placeholder,
  type = "text",
  min,
  max,
  disabled,
  error,
  className = "",
  inputMode,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  placeholder?: string;
  type?: "text" | "time" | "date" | "number";
  min?: number;
  max?: number;
  disabled?: boolean;
  error?: string | null;
  className?: string;
  inputMode?: "numeric" | "text";
}) {
  return (
    <label className={`block ${className}`}>
      <span className="mb-1 block text-eyebrow tracking-[0.12em] text-muted uppercase">
        {label}
      </span>
      <input
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        min={min}
        max={max}
        disabled={disabled}
        inputMode={inputMode}
        aria-invalid={error ? true : undefined}
        className={`field h-10 w-full px-2.5 text-body ${error ? "border-bad/60" : ""}`}
      />
      {error ? (
        <span className="mt-1 block text-meta leading-snug text-bad">{error}</span>
      ) : (
        hint && <span className="mt-1 block text-meta leading-snug text-muted">{hint}</span>
      )}
    </label>
  );
}

/**
 * Copy with an honest fallback: when the clipboard is blocked the text becomes
 * a focused, selectable box instead of a toast that says it worked.
 */
export function CopyButton({
  text,
  label = "Copy",
  copiedLabel = "Copied",
  className = "btn btn-ghost h-11 lg:h-9 px-3 text-meta",
  onCopied,
}: {
  text: string;
  label?: string;
  copiedLabel?: string;
  className?: string;
  onCopied?: () => void;
}) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const box = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (state !== "copied") return;
    const timer = setTimeout(() => setState("idle"), 1800);
    return () => clearTimeout(timer);
  }, [state]);

  useEffect(() => {
    if (state === "failed") box.current?.focus();
  }, [state]);

  async function copy() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        throw new Error("no clipboard api");
      }
      setState("copied");
      onCopied?.();
    } catch {
      setState("failed");
    }
  }

  return (
    <div className="min-w-0">
      <button type="button" onClick={copy} className={className}>
        {state === "copied" ? `✓ ${copiedLabel}` : label}
      </button>
      {state === "failed" && (
        <div className="mt-1.5">
          <p className="text-meta leading-snug text-warn">
            Your browser blocked the clipboard. Select the text below and copy it.
          </p>
          <textarea
            ref={box}
            readOnly
            value={text}
            rows={4}
            aria-label={`${label} — select and copy`}
            onFocus={(event) => event.currentTarget.select()}
            className="field mt-1 w-full resize-y px-2.5 py-2 text-meta leading-relaxed"
          />
        </div>
      )}
    </div>
  );
}

/** A labelled checkbox with a 44 px hit area on touch. */
export function CheckRow({
  checked,
  onChange,
  label,
  detail,
  disabled,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  detail?: string;
  disabled?: boolean;
}) {
  return (
    <label
      className={`flex min-h-11 cursor-pointer items-start gap-3 rounded-control px-1 py-1.5 lg:min-h-9 ${
        disabled ? "opacity-60" : "hover:bg-card2/60"
      }`}
    >
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--accent)]"
      />
      <span className="min-w-0">
        <span
          className={`block text-body leading-snug ${checked ? "text-muted line-through" : ""}`}
        >
          {label}
        </span>
        {detail && (
          <span className="mt-0.5 block text-meta leading-snug text-muted">{detail}</span>
        )}
      </span>
    </label>
  );
}

/** One section of the daily workspace: numbered, titled, with an optional aside. */
export function StepHeading({
  step,
  title,
  aside,
  description,
}: {
  step?: number;
  title: string;
  aside?: React.ReactNode;
  description?: string;
}) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-line/60 pb-1.5">
      <h3 className="flex items-baseline gap-2 text-heading font-semibold tracking-tight">
        {step !== undefined && (
          <span
            aria-hidden
            className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-accentsoft/35 bg-accent/15 text-eyebrow font-medium text-accentsoft"
          >
            {step}
          </span>
        )}
        {title}
      </h3>
      {aside}
      {description && (
        <p className="w-full max-w-[68ch] text-meta leading-snug text-muted">{description}</p>
      )}
    </div>
  );
}
