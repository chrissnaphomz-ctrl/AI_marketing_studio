# The 14-day campaign

The 14-day campaign is the agent-facing marketing plan on `/profile`: an audit of
the agent's own social presence becomes a decision (audience, channels, offer,
success metric), that decision becomes fourteen dated days of exact copy, and
four checkpoints let the agent enter results and revise what has not happened
yet. The first screen answers "what do I do today, why, and what exactly do I
say".

It is additive. The legacy portfolio draft and written strategy still live in
the `marketing` column and still download from their own routes; the campaign is
stored beside them and does not read them.

- The frozen vocabulary and payload shape: [CAMPAIGN-CONTRACT.md](CAMPAIGN-CONTRACT.md).
- The code that owns validation: `api/campaign_model.py`.

## Endpoints

All are agent-scoped. A wrong or unknown id is a 404; an invalid edit, a locked
path or a bad metric is a 422; a second concurrent generation is a 409; a model
or gateway failure is a 502. Errors are always JSON `{"detail": "..."}`.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/agents/{id}/campaign` | – | `{campaign, jobId, jobStatus, proposalJobId, proposalJobStatus}` |
| POST | `/api/agents/{id}/campaign` | `{refresh?, settings?}` | `{jobId, status, reused?}`, or `{campaign, status:"done", cached:true}` |
| POST | `/api/agents/{id}/campaign/settings` | any settings field | `{campaign}` — re-dates, does not regenerate |
| PUT | `/api/agents/{id}/campaign/days/{dayId}` | partial day | `{campaign}` |
| POST | `/api/agents/{id}/campaign/days/{dayId}/status` | `{status, placementId?}` | `{campaign}` |
| POST | `/api/agents/{id}/campaign/days/{dayId}/preview` | `{}` | `{jobId, status, reused?}` or `{status:"ready", cached:true, preview}` |
| GET | `/api/agents/{id}/campaign/days/{dayId}/preview` | – | `{preview, jobId, jobStatus}` |
| POST | `/api/agents/{id}/campaign/checkpoints` | `{day, metrics[], observations}` | `{campaign, deltas, replaced}` |
| POST | `/api/agents/{id}/campaign/proposal` | `{day}` | `{jobId, status}`, joined as `{…, reused:true}` while one runs |
| POST | `/api/agents/{id}/campaign/proposal/apply` | `{accepted: ["days.7.creative.hook"]}` | `{campaign}` |
| DELETE | `/api/agents/{id}/campaign/proposal` | – | `{campaign}` |
| GET | `/api/agents/{id}/campaign/export` | `?download=true` | the HTML document |

Two rules worth knowing before calling them. A revision needs evidence: the
proposal route accepts days 3, 7 and 10 only after their checkpoint exists.
Day 14 records final results but has no remaining work to revise. And applying a proposal accepts only the
accepted, unlocked, future-dated changes — a locked path, a day already marked
done and a path that no longer exists are each refused and reported separately.

Plan generation and preview rendering are separate background jobs, both polled
through `GET /api/jobs/{id}`. Building or editing a plan does not render video.
Opening a day or reloading the page reads preview status and can reattach to a
running job. Only **Render 5-second preview** (the day’s preview `POST`) can start
one. Rendering needs system `ffmpeg` and `ffprobe` on `PATH`. The teaser is
drawn locally — every frame, including the type, comes from the day's own
script, so no generated footage or lettering can appear. If that renderer
fails (a missing font asset, an FFmpeg it cannot use), the day falls back to
the older text-card teaser rather than losing its preview, and the finished
preview's label names the renderer that drew it.

`GET .../campaign/export` is the same document described below, served with the
same headers as the legacy portfolio route: a `default-src 'none'` CSP, `nosniff`
and `no-store`. `download=true` adds
`Content-Disposition: attachment; filename="14-day-campaign-<startDate>.html"`.

## The export

`api/campaign_export.render_campaign_html(campaign, agent)` returns one
self-contained HTML file, in this order:

1. Header — agent, brokerage, area, the first and last date, the named time zone
   with the abbreviations that actually fall inside the window (a campaign over a
   DST change shows both), revision, generation time and progress.
2. Diagnosis — the audit summary, the bottleneck, the one action, the audit's own
   confidence, then what the plan assumes and what is still unknown.
3. Channel audit — one row per channel: identity, observed activity with the
   "last checked" date and sample size, strongest signal, gap, confidence, next
   action. Statuses are printed as words (`Confirmed`, `Unverified match`,
   `Couldn't check`, `No account confirmed`, `No posts observed`, `No
   team/individual attribution`).
4. Campaign decision — audience, area, promise, primary and secondary channel with
   handles, effort, offer, success metric and how it is collected, why, and the
   deliberately deferred items.
5. All fourteen days, each with its date and weekday, minutes, format, channels
   and local posting times, objective, the reason (labelled *from evidence* or
   *as a hypothesis*), preparation, the full creative in the format's own shape
   (timed scenes for a reel, every slide, every frame, headline/body, or the work
   steps and success signal), each placement's native caption, the follow-up
   block and the checklist with its done count.
6. Checkpoints on days 3, 7, 10 and 14 — what to inspect and what to decide, and
   the raw counts the agent entered, with like-for-like deltas from the previous
   checkpoint.
7. Revision log (accepted changes) and a pending proposal, labelled **Not
   applied**.
8. Before publishing — the review checklist.
9. Provenance and limitations.

Properties the tests hold it to:

- **One file.** Inline `<style>` only. No scripts, no external fonts, images,
  stylesheets, CDNs or trackers. Safe to email or open from disk.
- **Escaped once.** Every interpolated value goes through `html.escape`. A
  caption containing `<script>` prints as text, and `&` never becomes `&amp;amp;`.
- **Links are links, text is text.** Only `https?://` values with a host and no
  embedded credentials become an `href`; `javascript:`, `data:`, protocol-relative
  and malformed URLs are dropped. A handle is always plain text.
- **`null` is not `0`.** A metric nobody measured prints "Not checked" or "No
  comparable earlier value"; a measured zero prints `0`. There is no code path
  that defaults one to the other.
- **No invented arithmetic.** A growth rate needs a positive baseline, so growth
  from zero is printed as a count with "no rate". Channels are never summed, and
  no percentage is printed against a zero or missing baseline.
- **Readable anywhere.** Light and dark via `prefers-color-scheme`, a stacked
  labelled layout for the audit table below 760 px so nothing scrolls sideways,
  and `@media print` rules that keep a day card or a placement from breaking
  across pages.
- **Only what was entered.** Private research notes and any analytics the agent
  did not type at a checkpoint never appear.

## Where things live

| What | Where |
|---|---|
| The campaign payload | SQLite `agents.campaign`, a JSON `TEXT` column (`api/store.py`) |
| Preview MP4 and poster | `data/previews/` (override the root with `AMS_DATA_DIR`) |
| Preview URLs | `/media/previews/<fingerprint>.mp4` and `.jpg` |
| The legacy strategy | `agents.marketing` — unchanged, separate |
| The tests | `tests/test_campaign_model.py`, `tests/test_campaign_export.py` |
| Fictional fixtures | `tests/fixtures_campaign.py` |

The preview file name is the campaign's content fingerprint, so a re-render that
produces the same teaser reuses the file and a changed hook produces a new one.
The previous file is kept when a day goes stale, so the player never loses its
last good result.

## Running the tests

The suite is Python's standard `unittest`; there is no test runner configured for
it, and the repository's existing `tests/__pycache__` is all that remains of a
removed feature.

```bash
cd /home/no-good-coder08/work/AI_marketing_studio
.venv/bin/python -m unittest discover -s tests -v
```

Both files also run directly (`.venv/bin/python tests/test_campaign_model.py`).
`test_campaign_export.ExportRouteTest` boots the FastAPI app against a
temporary `AMS_DATA_DIR`/`AMS_DB_PATH` and fails loudly if the app was imported
with a different data directory, so it can never write fixture agents into
`data/app.db`.

The fixtures are fictional by construction: names ending "(fixture)", the street
"100 Example Ave", handles at `*.example.test`, and a `FIXTURE = True` banner.
Nothing in them may be loaded into a demo database as a real agent.

## Regenerating and rebuilding

- **Whole plan:** `POST /api/agents/{id}/campaign` with `{refresh: true}`. A
  failed generation keeps the previous campaign; `store.set_agent_campaign` takes
  the `updatedAt` the caller saw and does a conditional `UPDATE`, so a slow job
  cannot overwrite an edit made while it ran.
- **Dates only:** `POST /api/agents/{id}/campaign/settings`. This moves the
  calendar without re-billing a model call; the audit and strategy were written
  from evidence a date change does not re-earn.
- **One day:** `PUT /api/agents/{id}/campaign/days/{dayId}`.
- **The teaser:** `POST /api/agents/{id}/campaign/days/{dayId}/preview`, then poll
  `GET /api/jobs/{id}`. Requires `ffmpeg`/`ffprobe` on `PATH`.
- **The document:** `GET /api/agents/{id}/campaign/export`. It renders from the
  saved payload, so nothing needs regenerating first.

## Demo walkthrough

1. Open `/profile` for a confirmed agent with sparse evidence. The presence
   audit should show unknown channels as unknown, not as absent.
2. Correct a handle, choose text-only production, build the plan.
3. Open the first video day. Edit the hook and save; reload and confirm the day
   and the text come back.
4. Select **Render 5-second preview**. Navigate away, come back, play it, and
   download it. Check the finished preview’s label to see which renderer drew
   it. Change a visual line and confirm the old preview is marked stale while
   the file still plays.
5. Enter a measured zero at day 7 and leave another metric blank. Propose a
   week-two change, keep one edited line locked, reject one suggestion, apply
   another.
6. Export the campaign and open the file from disk. The page should read on a
   phone, print without a card splitting across pages, and show "Not checked"
   where a metric was skipped and `0` where a zero was entered.

## Known limitations

- **A teaser, not a finished reel.** The five-second MP4 shows selected lines
  from the script. It does not film the agent, use uploaded media, or narrate
  the script. The full spoken copy and filming instructions stay in the
  recording guide.
- **No social integration.** Nothing is posted, scheduled or read back
  automatically. A placement marked posted is the agent's own record. Every
  metric in the document was typed by the agent at a checkpoint.
- **Model-written drafts.** The scripts, captions and follow-up messages are
  drafts produced from the agent's record and the research that was actually
  gathered. They need the agent's review and the brokerage's approval, and the
  export says so in its footer and its "Before publishing" section.
- **Presence is partial by design.** A blocked page, an unreadable account and a
  missing result are all "unknown"; none becomes "no account" or "zero
  followers". A team page is not attributed to an individual.
- **The export is a render, not a store.** There is no saved copy of the
  document: regenerate it from the current revision whenever it is needed. It
  carries no media, so preview files are referenced in the workspace rather than
  embedded.
- **No test runner, no linter.** The campaign tests use `unittest` and pass, but
  nothing runs them on commit.
