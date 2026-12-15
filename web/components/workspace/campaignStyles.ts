/**
 * Styles for the campaign studio and the Snappy panel.
 *
 * `workspace.css` is the design agent's file, so these two components carry
 * their own scoped sheet instead of editing it. Every selector is prefixed with
 * `ws-camp-` or `ws-snappy-` and reads the shared `--ws-*` tokens, so a palette
 * change in the design system still reaches them.
 *
 * Rendered inside a `<style>` tag by each component (once), not imported from a
 * global file, which keeps the ownership boundary intact.
 */
export const CAMPAIGN_CSS = `
.ws-camp { max-width: 1180px; }
.ws-camp-layout { display: grid; grid-template-columns: 262px minmax(0, 1fr); gap: 28px; margin-top: 26px; }
.ws-camp-list { border-right: 1px solid var(--ws-line); padding-right: 20px; }
.ws-camp-list-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 12px; }
.ws-camp-list ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.ws-camp-item { display: grid; gap: 4px; width: 100%; text-align: left; padding: 10px 12px; border-radius: var(--ws-radius-sm); border: 1px solid transparent; background: transparent; color: var(--ws-ink); cursor: pointer; font: inherit; }
.ws-camp-item:hover { background: var(--ws-soft); }
.ws-camp-item[aria-current="true"] { background: var(--ws-surface); border-color: var(--ws-line); box-shadow: var(--ws-shadow); }
.ws-camp-item-name { font-weight: 600; font-size: 14px; line-height: 1.3; }
.ws-camp-item-meta { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 11.5px; color: var(--ws-muted); }
.ws-camp-main { min-width: 0; }
.ws-camp-brief { margin-top: 0; }
.ws-camp-status, .ws-camp-card-head span { font-size: 11.5px; text-transform: uppercase; letter-spacing: .07em; color: var(--ws-muted); }
.ws-camp-status[data-status="ready"], .ws-camp-card-head span[data-status="ready"] { color: var(--ws-accent); }
.ws-camp-status[data-status="failed"], .ws-camp-card-head span[data-status="failed"] { color: var(--ws-danger); }
.ws-camp-status[data-status="stale"], .ws-camp-card-head span[data-status="stale"] { color: var(--ws-warn); }
.ws-camp-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.ws-camp-wide { grid-column: 1 / -1; }
.ws-camp-field { display: grid; gap: 6px; font-size: 12.5px; color: var(--ws-muted); }
.ws-camp-field input, .ws-camp-field select, .ws-camp-field textarea { width: 100%; padding: 9px 11px; border: 1px solid var(--ws-line); border-radius: var(--ws-radius-sm); background: var(--ws-surface); color: var(--ws-ink); font: inherit; font-size: 14px; }
.ws-camp-field textarea { resize: vertical; }
.ws-camp-field :is(input, select, textarea):focus-visible { outline: 2px solid var(--ws-accent); outline-offset: 1px; }
.ws-camp-channels { border: 0; padding: 16px 0 0; margin: 16px 0 0; border-top: 1px solid var(--ws-line); }
.ws-camp-channels legend { font-size: 12.5px; color: var(--ws-muted); padding: 0; margin-bottom: 10px; }
.ws-camp-chips { display: flex; flex-wrap: wrap; gap: 8px; }
.ws-camp-chips label { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border: 1px solid var(--ws-line); border-radius: 999px; font-size: 13px; cursor: pointer; background: var(--ws-surface); }
.ws-camp-chips label[data-checked="true"] { border-color: var(--ws-accent); background: var(--ws-soft); color: var(--ws-accent); }
.ws-camp-chips input { accent-color: var(--ws-accent); }
.ws-camp-details { margin-top: 16px; border-top: 1px solid var(--ws-line); padding-top: 14px; }
.ws-camp-details summary { cursor: pointer; font-size: 13.5px; color: var(--ws-accent); margin-bottom: 12px; }
.ws-camp-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; align-items: center; }
.ws-camp-actions a.ws-btn-quiet { text-decoration: none; display: inline-flex; align-items: center; }
.ws-btn-danger { color: var(--ws-danger); border-color: color-mix(in srgb, var(--ws-danger) 35%, transparent); }
.ws-note-warn { border-left: 3px solid var(--ws-danger); }
.ws-camp-progress { margin-top: 16px; height: 6px; background: var(--ws-soft); border-radius: 999px; position: relative; }
.ws-camp-progress span { position: absolute; top: 10px; left: 0; font-size: 12px; color: var(--ws-muted); white-space: nowrap; }
.ws-camp-bar { height: 100%; background: var(--ws-accent); border-radius: 999px; transition: width 320ms ease; }
.ws-camp-issues { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.ws-camp-issues li { display: grid; grid-template-columns: 72px minmax(0, 1fr); gap: 10px; padding: 9px 12px; border-radius: var(--ws-radius-sm); background: var(--ws-surface); border: 1px solid var(--ws-line); font-size: 13.5px; }
.ws-camp-issues li[data-level="error"] { border-left: 3px solid var(--ws-danger); }
.ws-camp-issues li[data-level="warning"] { border-left: 3px solid var(--ws-warn); }
.ws-camp-issues strong { font-size: 11.5px; text-transform: uppercase; letter-spacing: .06em; color: var(--ws-muted); }
.ws-camp-plan { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 26px; }
.ws-camp-plan p { font-size: 14px; line-height: 1.55; }
.ws-camp-points { margin: 10px 0 0; padding-left: 18px; display: grid; gap: 6px; font-size: 13.5px; color: var(--ws-ink-soft); }
.ws-camp-schedule { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.ws-camp-schedule li { display: grid; grid-template-columns: 62px 100px minmax(0, 1fr); gap: 10px; font-size: 13px; padding-bottom: 8px; border-bottom: 1px solid var(--ws-line); }
.ws-camp-schedule strong { color: var(--ws-accent); }
.ws-camp-assets { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 16px; }
.ws-camp-card { border: 1px solid var(--ws-line); border-radius: var(--ws-radius); background: var(--ws-surface); overflow: hidden; display: grid; grid-template-rows: auto 1fr; }
.ws-camp-card-media { aspect-ratio: 4 / 3; background: var(--ws-soft); display: grid; place-items: center; overflow: hidden; }
.ws-camp-card-media img { width: 100%; height: 100%; object-fit: cover; }
.ws-camp-card-empty { font-size: 12px; color: var(--ws-muted); }
.ws-camp-card-body { padding: 12px 14px 14px; display: grid; gap: 6px; align-content: start; }
.ws-camp-card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.ws-camp-card-head strong { font-size: 14px; }
.ws-camp-card-meta { margin: 0; font-size: 12px; color: var(--ws-muted); }
.ws-camp-card-error { margin: 0; font-size: 12px; color: var(--ws-danger); }
.ws-camp-card-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.ws-camp-card-actions a { text-decoration: none; display: inline-flex; align-items: center; }
.ws-camp-frame { grid-column: 1 / -1; border-top: 1px solid var(--ws-line); }
.ws-camp-frame iframe { display: block; width: 100%; height: 420px; border: 0; background: #fff; }
.ws-camp-library { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 6px; font-size: 13px; }
.ws-camp-library li { display: flex; flex-wrap: wrap; gap: 4px 12px; padding: 8px 10px; background: var(--ws-surface); border: 1px solid var(--ws-line); border-radius: var(--ws-radius-sm); }
.ws-camp-library span { color: var(--ws-muted); font-size: 12px; }
.ws-camp-brand-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }
.ws-camp-brand-actions .ws-btn-quiet { display: inline-flex; align-items: center; gap: 8px; }
.ws-camp-swatch { width: 12px; height: 12px; border-radius: 3px; border: 1px solid var(--ws-line); }
.ws-camp-meta { font-size: 12.5px; color: var(--ws-muted); }
@media (max-width: 1080px) {
  .ws-camp-layout { grid-template-columns: minmax(0, 1fr); }
  .ws-camp-list { border-right: 0; border-bottom: 1px solid var(--ws-line); padding: 0 0 16px; }
  .ws-camp-grid, .ws-camp-plan { grid-template-columns: minmax(0, 1fr); }
}
`;

export const SNAPPY_CSS = `
.ws-snappy { position: fixed; right: 22px; bottom: 22px; z-index: 60; display: grid; justify-items: end; gap: 10px; font-family: var(--ws-sans); }
.ws-snappy-tab { display: inline-flex; align-items: center; gap: 8px; padding: 10px 16px; border-radius: 999px; border: 1px solid var(--ws-accent); background: var(--ws-accent); color: #fff; font: inherit; font-size: 13.5px; font-weight: 600; cursor: pointer; box-shadow: 0 10px 30px -18px rgb(0 0 0 / 55%); }
.ws-snappy-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ws-soft); box-shadow: 0 0 0 3px rgb(255 255 255 / 25%); }
.ws-snappy-panel { width: min(380px, calc(100vw - 32px)); max-height: min(640px, calc(100vh - 120px)); background: var(--ws-surface); color: var(--ws-ink); border: 1px solid var(--ws-line); border-radius: var(--ws-radius); box-shadow: 0 24px 60px -30px rgb(0 0 0 / 45%); display: grid; grid-template-rows: auto minmax(0, 1fr) auto; overflow: hidden; }
.ws-snappy-head { padding: 14px 16px 12px; border-bottom: 1px solid var(--ws-line); display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.ws-snappy-head strong { font-family: var(--ws-serif); font-size: 16px; font-weight: 400; }
.ws-snappy-head p { margin: 3px 0 0; font-size: 11.5px; color: var(--ws-muted); max-width: 30ch; }
.ws-snappy-ai { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--ws-muted); white-space: nowrap; }
.ws-snappy-ai input { accent-color: var(--ws-accent); }
.ws-snappy-feed { overflow-y: auto; padding: 14px 16px; display: grid; gap: 12px; align-content: start; }
.ws-snappy-hello p { margin: 0 0 10px; font-size: 13.5px; line-height: 1.5; }
.ws-snappy-hello ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.ws-snappy-hello button { width: 100%; text-align: left; padding: 8px 10px; border-radius: var(--ws-radius-sm); border: 1px solid var(--ws-line); background: var(--ws-paper); font: inherit; font-size: 12.5px; cursor: pointer; }
.ws-snappy-hello button:hover { border-color: var(--ws-accent); color: var(--ws-accent); }
.ws-snappy-you { justify-self: end; margin: 0; max-width: 90%; padding: 8px 12px; border-radius: 12px 12px 3px 12px; background: var(--ws-soft); font-size: 13.5px; }
.ws-snappy-reply { display: grid; gap: 8px; }
.ws-snappy-reply > p { margin: 0; font-size: 13.5px; line-height: 1.5; }
.ws-snappy-notice { font-size: 12px; color: var(--ws-warn); margin: 0; }
.ws-snappy-engine { font-size: 11.5px; color: var(--ws-muted); margin: 0; }
.ws-snappy-asset { display: grid; gap: 2px; padding: 8px 10px; border: 1px dashed var(--ws-line); border-radius: var(--ws-radius-sm); font-size: 12.5px; }
.ws-snappy-asset strong { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: var(--ws-accent); }
.ws-snappy-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.ws-snappy-actions button { font: inherit; font-size: 12.5px; padding: 6px 11px; border-radius: 999px; border: 1px solid var(--ws-line); background: var(--ws-surface); cursor: pointer; color: var(--ws-ink); }
.ws-snappy-actions button:hover:not(:disabled) { border-color: var(--ws-accent); color: var(--ws-accent); }
.ws-snappy-actions button[data-confirm="true"] { border-color: var(--ws-accent); background: var(--ws-soft); color: var(--ws-accent); font-weight: 600; }
.ws-snappy-actions button:disabled { opacity: .55; cursor: default; }
.ws-snappy-thinking { margin: 0; font-size: 12.5px; color: var(--ws-muted); }
.ws-snappy-form { display: flex; gap: 8px; padding: 10px 12px; border-top: 1px solid var(--ws-line); background: var(--ws-surface); }
.ws-snappy-form input { flex: 1; min-width: 0; padding: 9px 11px; border: 1px solid var(--ws-line); border-radius: var(--ws-radius-sm); font: inherit; font-size: 13.5px; }
.ws-snappy-form input:focus-visible { outline: 2px solid var(--ws-accent); outline-offset: 1px; }
.ws-snappy-form button { padding: 0 14px; border-radius: var(--ws-radius-sm); border: 0; background: var(--ws-accent); color: #fff; font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; }
.ws-snappy-form button:disabled { opacity: .5; cursor: default; }
.ws-snappy-clear { border: 0; background: none; color: var(--ws-muted); font: inherit; font-size: 11.5px; text-align: left; padding: 6px 12px 10px; cursor: pointer; }
.ws-snappy-foot { margin: 0; padding: 0 12px 10px; font-size: 11px; color: var(--ws-muted); }
@media (max-width: 640px) {
  .ws-snappy { right: 12px; bottom: 12px; left: 12px; justify-items: stretch; }
  .ws-snappy-panel { width: 100%; }
}
`;
