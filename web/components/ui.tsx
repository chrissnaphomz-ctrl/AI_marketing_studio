"use client";

import {
  useEffect,
  useId,
  useRef,
  useSyncExternalStore,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

/**
 * The shared presentation primitives. Every screen builds from these so there
 * is one type scale, one spacing rhythm and one control system; a screen that
 * needs a new shape adds it here rather than inventing a local variant.
 *
 * Nothing here knows about agent data; the honesty rules live in the panels.
 */

/* -------------------------------------------------------------------------- */
/* Layout                                                                      */
/* -------------------------------------------------------------------------- */

/** A page shell: responsive gutters, one content ceiling, full-dvh height. */
export function Page({
  children,
  wide = false,
  className = "",
}: {
  children: ReactNode;
  /** 1400 px ceiling for workspace screens; prose panels stay individually capped. */
  wide?: boolean;
  className?: string;
}) {
  return (
    <main className="flex min-h-dvh flex-1 flex-col">
      <div
        className={`mx-auto w-full ${
          wide ? "max-w-[1400px]" : "max-w-[1200px]"
        } px-4 py-6 sm:px-6 sm:py-8 lg:px-8 ${className}`}
      >
        {children}
      </div>
    </main>
  );
}

/** The page's own title block: eyebrow, 28/32 px title, description, actions. */
export function PageHeader({
  eyebrow,
  title,
  description,
  meta,
  actions,
  className = "",
}: {
  eyebrow?: string;
  title: ReactNode;
  description?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <header className={`flex flex-wrap items-end justify-between gap-3 ${className}`}>
      <div className="min-w-0">
        {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
        <h1 className="mt-1 text-title font-semibold tracking-tight sm:text-[2rem]">
          {title}
        </h1>
        {description && (
          <p className="mt-2 max-w-[68ch] text-body leading-relaxed text-muted">
            {description}
          </p>
        )}
        {meta && <div className="mt-2 flex flex-wrap items-center gap-2">{meta}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** A page section with the shared vertical rhythm. */
export function Section({
  children,
  className = "",
  id,
  labelledBy,
}: {
  children: ReactNode;
  className?: string;
  id?: string;
  labelledBy?: string;
}) {
  return (
    <section id={id} aria-labelledby={labelledBy} className={`space-y-3 ${className}`}>
      {children}
    </section>
  );
}

/**
 * The one section header: a real 20 px heading (not another eyebrow), an
 * optional description and a right-hand slot for the section's action.
 */
export function SectionHead({
  title,
  description,
  meta,
  icon,
  eyebrow,
  id,
  className = "",
}: {
  title: string;
  description?: string;
  meta?: ReactNode;
  icon?: string;
  eyebrow?: string;
  id?: string;
  className?: string;
}) {
  return (
    <div
      className={`flex flex-wrap items-start justify-between gap-x-3 gap-y-2 ${className}`}
    >
      <div className="min-w-0">
        {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
        <div className="flex items-center gap-2">
          {icon && (
            <span
              aria-hidden
              className="inline-flex h-5 w-5 items-center justify-center rounded-control border border-accentsoft/30 bg-accent/15 text-eyebrow text-accentsoft"
            >
              {icon}
            </span>
          )}
          <h2 id={id} className="text-heading font-semibold tracking-tight">
            {title}
          </h2>
        </div>
        {description && (
          <p className="mt-1 max-w-[68ch] text-meta leading-snug text-muted">
            {description}
          </p>
        )}
      </div>
      {meta && <div className="flex shrink-0 flex-wrap items-center gap-2">{meta}</div>}
    </div>
  );
}

/** An 11 px uppercase label. Never used for body copy. */
export function Eyebrow({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <p
      className={`text-eyebrow font-medium tracking-[0.13em] text-muted uppercase ${className}`}
    >
      {children}
    </p>
  );
}

/** A row of actions above or below a section. */
export function Toolbar({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex flex-wrap items-center gap-2 ${className}`}>{children}</div>
  );
}

/** A sticky action bar for the bottom of a column on phones. */
export function BottomBar({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`sticky bottom-0 z-20 mt-4 border-t border-line bg-background/95 px-1 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur md:hidden ${className}`}
    >
      {children}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Controls                                                                    */
/* -------------------------------------------------------------------------- */

type ButtonVariant = "primary" | "secondary" | "quiet" | "danger";

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: "btn btn-primary",
  secondary: "btn btn-ghost",
  quiet: "btn btn-quiet",
  danger: "btn btn-danger",
};

/**
 * The one button. Sizes are 36 (secondary), 44 (primary / all touch); the CSS
 * raises everything to 44 px on a phone. `quiet` is text-only until hovered.
 */
export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
}) {
  const height =
    size === "lg" ? "h-11 px-4 text-body" : size === "sm" ? "h-8 px-2.5 text-meta" : "h-9 px-3 text-meta";
  return (
    <button
      type="button"
      {...props}
      className={`${BUTTON_VARIANTS[variant]} ${height} ${className}`}
    >
      {children}
    </button>
  );
}

/** A square, labelled icon control. 44 px on touch, 32 on desktop. */
export function IconButton({
  label,
  children,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      {...props}
      className={`btn btn-quiet h-11 w-11 shrink-0 lg:h-8 lg:w-8 ${className}`}
    >
      {children}
    </button>
  );
}

/** A labelled field wrapper: label, hint, error and `aria-describedby` wiring. */
export function Field({
  label,
  hint,
  error,
  htmlFor,
  children,
  className = "",
}: {
  label: string;
  hint?: string;
  error?: string | null;
  htmlFor?: string;
  children: ReactNode;
  className?: string;
}) {
  const generated = useId();
  const id = htmlFor ?? generated;
  return (
    <div className={className}>
      <label
        htmlFor={id}
        className="mb-1 block text-eyebrow font-medium tracking-[0.12em] text-muted uppercase"
      >
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${id}-error`} className="mt-1 text-meta leading-snug text-bad">
          {error}
        </p>
      ) : (
        hint && (
          <p id={`${id}-hint`} className="mt-1 text-meta leading-snug text-muted">
            {hint}
          </p>
        )
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Display                                                                     */
/* -------------------------------------------------------------------------- */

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
      ? "h-14 w-14 rounded-panel text-lg"
      : size === "sm"
        ? "h-9 w-9 rounded-control text-eyebrow"
        : "h-11 w-11 rounded-control text-meta";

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
    <section id={id} className={`panel min-w-0 overflow-hidden ${className}`}>
      {children}
    </section>
  );
}

/**
 * A panel's title row. Kept for the profile panels; new screens use
 * `SectionHead`, which is the same role with a real heading size.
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
      className={`flex flex-wrap items-start justify-between gap-x-3 gap-y-2 px-4 py-3 sm:px-6 ${className}`}
    >
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          {icon && (
            <span
              aria-hidden
              className="inline-flex h-5 w-5 items-center justify-center rounded-control border border-accentsoft/30 bg-accent/15 text-eyebrow text-accentsoft"
            >
              {icon}
            </span>
          )}
          <h2 className="text-heading font-semibold tracking-tight">{title}</h2>
        </div>
        {description && (
          <p className="mt-1 max-w-[68ch] text-meta leading-snug text-muted">
            {description}
          </p>
        )}
      </div>
      {meta && <div className="flex shrink-0 flex-wrap items-center gap-2">{meta}</div>}
    </div>
  );
}

export function Stat({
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
    <div className={`rounded-control border border-line bg-card2/60 px-3 py-2.5 ${className}`}>
      <div className="text-eyebrow tracking-[0.12em] text-muted uppercase">{label}</div>
      <div
        title={title}
        className="mt-1 font-mono text-body leading-none font-medium tabular-nums"
      >
        {value}
      </div>
    </div>
  );
}

/** Backwards-compatible name for `Stat`. */
export const StatTile = Stat;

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
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-eyebrow leading-[1.5] font-medium ${TONES[tone]}`}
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
      className={`rounded-control border px-3.5 py-2.5 text-meta leading-relaxed ${styles}`}
    >
      {children}
    </div>
  );
}

/** A one-line placeholder block that matches the height of what will land. */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden className={`shimmer rounded ${className}`} />;
}

export function EmptyState({
  icon,
  title,
  children,
  action,
  className = "",
}: {
  icon?: string;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`flex min-h-[240px] flex-col items-center justify-center rounded-panel border border-line bg-card p-8 text-center ${className}`}
    >
      {icon && (
        <div
          aria-hidden
          className="mb-3 flex h-11 w-11 items-center justify-center rounded-full border border-line text-muted"
        >
          {icon}
        </div>
      )}
      <p className="text-body">{title}</p>
      {children && (
        <div className="mt-1 max-w-[52ch] text-meta leading-relaxed text-muted">
          {children}
        </div>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/**
 * A stacked key/value list. Tables become this below `md` so a measurement is
 * read top-down instead of through a sideways scroll.
 */
export function DataList({
  rows,
  className = "",
}: {
  rows: Array<{ label: string; value: ReactNode; hint?: string }>;
  className?: string;
}) {
  return (
    <dl className={`divide-y divide-line/60 ${className}`}>
      {rows.map((row) => (
        <div key={row.label} className="flex items-baseline justify-between gap-3 py-1.5">
          <dt className="min-w-0 text-meta text-muted">
            {row.label}
            {row.hint && <span className="block text-eyebrow text-muted/70">{row.hint}</span>}
          </dt>
          <dd className="min-w-0 text-right text-meta font-mono tabular-nums">{row.value}</dd>
        </div>
      ))}
    </dl>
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
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 text-eyebrow tracking-[0.06em] text-muted uppercase transition-colors hover:text-foreground lg:min-h-0 [&::-webkit-details-marker]:hidden">
        <span
          aria-hidden
          className="inline-block text-eyebrow transition-transform group-open:rotate-90"
        >
          ▸
        </span>
        <span>{summary}</span>
        {meta && (
          <span className="ml-auto text-eyebrow normal-case tracking-normal text-muted/80">
            {meta}
          </span>
        )}
      </summary>
      <div className="mt-2.5">{children}</div>
    </details>
  );
}

/* -------------------------------------------------------------------------- */
/* Tabs                                                                        */
/* -------------------------------------------------------------------------- */

export type TabItem<T extends string> = {
  id: T;
  label: string;
  hint?: string;
  count?: number;
};

/**
 * A real tab list: roving tabindex, arrow/Home/End keys, `aria-selected`,
 * horizontal snap and an edge fade. The caller renders the panels with
 * `role="tabpanel"` and the ids `${idBase}-panel-${id}`.
 */
export function Tabs<T extends string>({
  items,
  value,
  onChange,
  label,
  idBase,
  className = "",
}: {
  items: ReadonlyArray<TabItem<T>>;
  value: T;
  onChange: (id: T) => void;
  label: string;
  idBase: string;
  className?: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function onKeyDown(event: React.KeyboardEvent) {
    const index = items.findIndex((item) => item.id === value);
    if (index < 0) return;
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % items.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + items.length) % items.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    else return;
    event.preventDefault();
    const target = items[next];
    onChange(target.id);
    refs.current[target.id]?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label={label}
      onKeyDown={onKeyDown}
      className={`scroll-x flex gap-1 ${className}`}
    >
      {items.map((item) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(node) => {
              refs.current[item.id] = node;
            }}
            role="tab"
            type="button"
            id={`${idBase}-tab-${item.id}`}
            aria-selected={selected}
            aria-controls={`${idBase}-panel-${item.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            className={`flex min-h-11 shrink-0 flex-col justify-center rounded-control border px-3 py-1.5 text-left transition-colors lg:min-h-0 ${
              selected
                ? "border-accentsoft/55 bg-accent/15 text-foreground"
                : "border-transparent text-muted hover:bg-card2 hover:text-foreground"
            }`}
          >
            <span className="flex items-center gap-1.5 text-meta font-medium">
              {item.label}
              {item.count !== undefined && item.count > 0 && (
                <span className="font-mono text-eyebrow tabular-nums text-muted">
                  {item.count}
                </span>
              )}
            </span>
            {item.hint && (
              <span className="hidden text-eyebrow font-normal text-muted sm:block">
                {item.hint}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Sheet                                                                       */
/* -------------------------------------------------------------------------- */

const FOCUSABLE =
  'a[href],button:not([disabled]),textarea:not([disabled]),input:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex="-1"])';

/** True after hydration, false during the server render — no setState needed. */
const subscribe = () => () => {};
export function useHydrated(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
}

/**
 * An overlay panel: full-screen below `md`, a side sheet from `md` up. It owns
 * the whole contract — overlay, Escape, focus trap, focus restore, body scroll
 * lock, `100dvh`, safe-area padding — so no caller has to re-implement it.
 */
export function Sheet({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width = "md",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  /** `lg` (720 px) is for a form with a multi-column grid; `md` is a side sheet. */
  width?: "md" | "lg";
}) {
  const mounted = useHydrated();
  const panel = useRef<HTMLDivElement | null>(null);
  const restore = useRef<HTMLElement | null>(null);
  const close = useRef(onClose);
  const titleId = useId();

  // Keep the latest onClose without re-running the trap effect on every render.
  useEffect(() => {
    close.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    restore.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const focusables = () =>
      panel.current
        ? Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
            (element) => element.offsetParent !== null,
          )
        : [];

    focusables()[0]?.focus({ preventScroll: true });

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusables();
      if (items.length === 0) {
        event.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previous;
      restore.current?.focus({ preventScroll: true });
    };
  }, [open]);

  if (!open || !mounted) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex flex-col bg-background/80 backdrop-blur-sm md:flex-row md:justify-end"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`flex h-[100dvh] w-full flex-col overflow-hidden border-line bg-card md:h-[100dvh] md:border-l ${
          width === "lg" ? "md:max-w-[720px]" : "md:max-w-[460px]"
        }`}
      >
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 pt-[calc(0.75rem+env(safe-area-inset-top))] pb-3 sm:px-5">
          <div className="min-w-0">
            <h2 id={titleId} className="text-heading font-semibold tracking-tight">
              {title}
            </h2>
            {subtitle && (
              <div className="mt-0.5 text-meta leading-snug text-muted">{subtitle}</div>
            )}
          </div>
          <IconButton label="Close" onClick={onClose} className="-mr-2">
            ✕
          </IconButton>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 scroll-thin sm:px-5">
          {children}
        </div>
        {footer && (
          <div className="shrink-0 border-t border-line px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] sm:px-5">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
