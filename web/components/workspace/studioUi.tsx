"use client";

/**
 * Presentation pieces shared by the property, content and website studios.
 *
 * They exist so the three tools agree on a page header, a panel, a labelled
 * field and the vocabulary for "we could not do this": a failure is a red
 * banner with the server's own message, never a guess at what went wrong.
 *
 * Everything uses the workspace tokens (`--ws-*`) so the tools sit inside the
 * shell without touching its stylesheet.
 */

import type { CSSProperties, ReactNode } from "react";

export function StudioPage({
  overline,
  title,
  lede,
  actions,
  children,
}: {
  overline?: string;
  title: string;
  lede?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div style={{ maxWidth: 1200, margin: "0 auto" }}>
      <header>
        {overline && <p className="ws-overline">{overline}</p>}
        <div style={styles.headRow}>
          <div>
            <h1 style={styles.h1}>{title}</h1>
            {lede && <p style={styles.lede}>{lede}</p>}
          </div>
          {actions && <div style={styles.headActions}>{actions}</div>}
        </div>
      </header>
      {children}
    </div>
  );
}

export function Panel({
  title,
  subtitle,
  aside,
  children,
  style,
  id,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
  style?: CSSProperties;
  id?: string;
}) {
  return (
    <section style={{ ...styles.panel, ...style }} id={id}>
      {(title || aside) && (
        <div style={styles.panelHead}>
          <div style={{ minWidth: 0 }}>
            {title && <h2 style={styles.h2}>{title}</h2>}
            {subtitle && <p style={styles.small}>{subtitle}</p>}
          </div>
          {aside && <div style={styles.panelAside}>{aside}</div>}
        </div>
      )}
      <div style={styles.panelBody}>{children}</div>
    </section>
  );
}

export function Banner({
  tone,
  children,
  onDismiss,
}: {
  tone: "error" | "notice" | "info";
  children: ReactNode;
  onDismiss?: () => void;
}) {
  const palette =
    tone === "error"
      ? { border: "#d6a9a1", background: "#f9eeec", color: "var(--ws-danger)" }
      : tone === "notice"
        ? { border: "#b9cdbf", background: "#eef4ef", color: "var(--ws-ink-soft)" }
        : { border: "var(--ws-line)", background: "var(--ws-paper)", color: "var(--ws-ink-soft)" };
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      style={{ ...styles.banner, ...palette }}
    >
      <span style={{ minWidth: 0 }}>{children}</span>
      {onDismiss && (
        <button type="button" aria-label="Dismiss message" onClick={onDismiss} style={styles.bannerClose}>
          ×
        </button>
      )}
    </div>
  );
}

export function Field({
  label,
  hint,
  htmlFor,
  children,
  style,
}: {
  label: string;
  hint?: ReactNode;
  htmlFor?: string;
  children: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <div style={{ ...styles.field, ...style }}>
      <label htmlFor={htmlFor} style={styles.label}>
        {label}
      </label>
      {children}
      {hint && <p style={styles.hint}>{hint}</p>}
    </div>
  );
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} style={{ ...styles.input, ...(props.style ?? {}) }} />;
}

export function TextArea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} style={{ ...styles.textarea, ...(props.style ?? {}) }} />;
}

export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className="ws-select" style={{ ...styles.select, ...(props.style ?? {}) }} />;
}

export function Tag({
  children,
  tone = "neutral",
  title,
}: {
  children: ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "accent";
  title?: string;
}) {
  const palette: Record<string, CSSProperties> = {
    neutral: { borderColor: "var(--ws-line)", color: "var(--ws-muted)", background: "var(--ws-paper)" },
    good: { borderColor: "#b9cdbf", color: "#2b5c43", background: "#eef4ef" },
    warn: { borderColor: "#e0cfa9", color: "var(--ws-warn)", background: "#fbf5e7" },
    bad: { borderColor: "#d6a9a1", color: "var(--ws-danger)", background: "#f9eeec" },
    accent: { borderColor: "transparent", color: "#fff", background: "var(--ws-accent)" },
  };
  return (
    <span style={{ ...styles.tag, ...palette[tone] }} title={title}>
      {children}
    </span>
  );
}

/** A fact that is genuinely absent reads "Not recorded", never a zero. */
export function FactValue({ value, suffix = "" }: { value: number | null | undefined; suffix?: string }) {
  if (value === null || value === undefined) return <span style={styles.absent}>Not recorded</span>;
  return <span>{value.toLocaleString()}{suffix}</span>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p style={styles.empty}>{children}</p>;
}

export function Divider() {
  return <hr style={{ border: 0, borderTop: "1px solid var(--ws-line)", margin: "14px 0" }} />;
}

export const styles: Record<string, CSSProperties> = {
  headRow: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-end",
    justifyContent: "space-between",
    gap: 16,
  },
  h1: {
    margin: 0,
    fontFamily: "var(--ws-serif)",
    fontSize: 32,
    fontWeight: 400,
    letterSpacing: "-0.01em",
  },
  h2: { margin: 0, fontFamily: "var(--ws-serif)", fontSize: 18, fontWeight: 400 },
  h3: {
    margin: "16px 0 8px",
    fontSize: 11,
    fontWeight: 600,
    letterSpacing: "0.12em",
    textTransform: "uppercase",
    color: "var(--ws-muted)",
  },
  lede: { margin: "8px 0 0", maxWidth: 640, color: "var(--ws-muted)", fontSize: 13, lineHeight: 1.6 },
  headActions: { display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" },
  panel: {
    border: "1px solid var(--ws-line)",
    borderRadius: "var(--ws-radius)",
    background: "var(--ws-surface)",
    overflow: "hidden",
    marginTop: 18,
  },
  panelHead: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 10,
    padding: "14px 16px 0",
  },
  panelAside: { display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" },
  panelBody: { padding: "12px 16px 16px" },
  small: { margin: "4px 0 0", color: "var(--ws-muted)", fontSize: 11.5, lineHeight: 1.55 },
  banner: {
    display: "flex",
    alignItems: "center",
    gap: 10,
    marginTop: 12,
    border: "1px solid",
    borderRadius: 10,
    padding: "9px 12px",
    fontSize: 12.5,
    lineHeight: 1.5,
  },
  bannerClose: {
    marginLeft: "auto",
    border: 0,
    background: "none",
    color: "inherit",
    fontSize: 18,
    lineHeight: 1,
    cursor: "pointer",
  },
  field: { display: "flex", flexDirection: "column", gap: 5, minWidth: 0 },
  label: { fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--ws-muted)" },
  hint: { margin: 0, color: "var(--ws-muted)", fontSize: 11, lineHeight: 1.5 },
  input: {
    width: "100%",
    border: "1px solid var(--ws-line)",
    borderRadius: 8,
    background: "#fff",
    padding: "8px 10px",
    fontSize: 13,
    color: "var(--ws-ink)",
    outline: "none",
  },
  textarea: {
    width: "100%",
    border: "1px solid var(--ws-line)",
    borderRadius: 8,
    background: "#fff",
    padding: "9px 11px",
    fontSize: 13,
    lineHeight: 1.6,
    color: "var(--ws-ink)",
    resize: "vertical",
    outline: "none",
  },
  select: {
    width: "100%",
    border: "1px solid var(--ws-line)",
    borderRadius: 8,
    background: "#fff",
    padding: "8px 10px",
    fontSize: 13,
    color: "var(--ws-ink)",
  },
  tag: {
    display: "inline-flex",
    alignItems: "center",
    gap: 5,
    border: "1px solid",
    borderRadius: 999,
    padding: "2px 8px",
    fontSize: 10.5,
    fontWeight: 500,
    letterSpacing: "0.02em",
    whiteSpace: "nowrap",
  },
  absent: { color: "var(--ws-muted)", fontStyle: "italic" },
  empty: { margin: 0, padding: "10px 0", color: "var(--ws-muted)", fontSize: 12.5, lineHeight: 1.6 },
};
