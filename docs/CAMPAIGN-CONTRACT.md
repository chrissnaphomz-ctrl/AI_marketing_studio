# 14-day campaign — shared contract

Everything below is fixed. `api/campaign_model.py` is the executable version of
it and is the single source of truth for validation; this page is the summary
the parallel workstreams code against. If code and page disagree, the code wins
and the page is corrected.

## Vocabulary

- `None` = not checked. `0` = checked and genuinely zero. Never convert one into
  the other, in the API, the types or the UI.
- A **placement** is one channel's copy for one day. `status` is the agent's own
  manual record (`suggested` → `ready` → `copied` → `posted`) and never implies
  an account connection.
- A **preview** is the FFmpeg teaser for one day: `status` is one of `none |
  queued | rendering | ready | stale | failed`.
- A **checkpoint** is a results submission on day 3, 7, 10 or 14.
- **Locked** text is a path *within one day* and is never rewritten by a revision.
  `locked` is stored on the day it protects, so `["creative"]` locks the whole
  creative block of that day and `["placements", 0, "caption"]` locks one caption.
  Prefix matching is on whole segments: `["creative"]` covers `creative.hook` but
  not `creativeNote`. An empty path locks nothing. The helpers are
  `path_is_locked(day.locked, relative)` for a day you already hold,
  `day_is_locked_path(campaign, dayIndex, relative)`, and
  `campaign_path_locked(campaign, ["days", 8, "creative", "hook"])` for a
  campaign-rooted path — only element 1 is the day index, later integers are
  list indexes.

## Campaign payload (GET /api/agents/{id}/campaign → `{campaign, jobId}`)

```json
{
  "schemaVersion": 1,
  "campaignId": "a1b2c3d4e5f6-2026-12-16",
  "agentId": "a1b2c3d4e5f6",
  "agentName": "Kristie Bryant",
  "revision": 1,
  "generatedAt": 1766000000.0,
  "updatedAt": 1766000000.0,
  "settings": {
    "objective": "visibility",
    "audience": "buyers",
    "area": "Austin, TX",
    "channels": ["instagram", "facebook"],
    "primaryChannel": "instagram",
    "secondaryChannel": "facebook",
    "extraChannels": [],
    "dailyMinutes": 20,
    "recordingBlockMinutes": 60,
    "production": "on-camera",
    "startDate": "2026-12-17",
    "timeZone": "America/Chicago",
    "handles": {"instagram": "@kristie.bryant"},
    "notes": ""
  },
  "audit": {
    "summary": "Three sentences, plain.",
    "bottleneck": "consistency",
    "action": "One sentence: the single most important action.",
    "confidence": "low",
    "channels": [
      {
        "channel": "instagram",
        "label": "Instagram",
        "status": "unverified",
        "handle": "@kristie.bryant",
        "url": "",
        "match": "Name matches, no official cross-link found",
        "sampleSize": null,
        "lastChecked": "2026-12-16",
        "observed": "",
        "strength": "",
        "gap": "",
        "confidence": "low",
        "nextAction": "Confirm this handle",
        "sources": [{"title": "...", "url": "https://..."}],
        "missing": ["Posting frequency", "Reach"]
      }
    ],
    "unknowns": ["YouTube access not checked"],
    "assumptions": ["Phone-only production, no listing access"],
    "evidence": [{"label": "MLS record shows 14 listing sides", "source": "MLS"}]
  },
  "strategy": {
    "audience": "Buyers comparing homes in Austin",
    "area": "Austin, TX",
    "promise": "One walkable route test every week.",
    "primaryChannel": "instagram",
    "secondaryChannel": "facebook",
    "offer": {"name": "TOUR comparison sheet", "deliverable": "A two-column sheet...", "keyword": "TOUR"},
    "successMetric": {"metric": "Non-follower reach", "how": "Instagram insights, 48 h after each post", "review": "day 7"},
    "effort": "About 3 hours a week",
    "deferred": ["YouTube Shorts until access is confirmed"],
    "why": "Two or three sentences tying audience, channel and metric to the audit."
  },
  "days": [
    {
      "id": "day-01",
      "day": 1,
      "date": "2026-12-17",
      "weekday": "Thursday",
      "minutes": 30,
      "kind": "work",
      "format": "work",
      "objective": "Fix the bio and save a baseline",
      "rationale": "We are testing whether a clearer profile turns views into follows.",
      "rationaleKind": "hypothesis",
      "evidence": [],
      "prepare": {
        "location": "", "props": [], "shots": [],
        "permission": "", "noFootage": "", "reusedFrom": null
      },
      "creative": {
        "type": "work",
        "steps": [{"id": "day-01-st1", "text": "Open the profile as a visitor would"}],
        "successSignal": "A stranger can find the area and a contact route",
        "destination": "Instagram bio"
      },
      "placements": [],
      "followUp": {"publicReply": "", "privateReply": "", "resource": "", "question": ""},
      "checklist": [{"id": "day-01-c1", "text": "Update the display name", "done": false}],
      "status": "planned",
      "locked": [],
      "preview": {
        "previewId": null, "status": "none", "videoUrl": null, "posterUrl": null,
        "seconds": null, "width": null, "height": null,
        "fingerprint": null, "createdAt": null, "error": null
      }
    }
  ],
  "milestones": [{"day": 3, "label": "First 24-hour check", "date": "2026-12-19"}],
  "checkpoints": [
    {"day": 7, "at": 1766000000.0, "observations": "...",
     "metrics": [{"channel": "instagram", "postId": "", "hoursLive": 48,
                  "reach": 0, "nonFollowerReach": null, "watchTimeSeconds": null,
                  "saves": null, "shares": null, "profileVisits": null,
                  "follows": null, "inquiries": null, "notes": ""}]}
  ],
  "revisions": [],
  "proposal": null
}
```

### Creative variants

`creative.type` mirrors `day.format`:

- `reel`: `{type, hook, cover, cta, scenes[{id, at, spoken, overlay, shot}], alternativeVisual}`
- `carousel`: `{type, cover, slides[{id, headline, body, imageNote}], finalAction, caption}`
- `story`: `{type, frames[{id, text, sticker, fallback}]}`
- `static`: `{type, headline, body, imageDirection, caption}`
- `work`: `{type, steps[{id, text}], successSignal, destination}`

A publishing day (`format != "work"`) must have ≥ 1 placement with a valid
`HH:MM` local time and a non-empty caption. A work-only day must have none.

### Placement

```json
{"id": "day-02-instagram", "channel": "instagram", "time": "12:15",
 "caption": "One grocery bag, one free hand...", "title": "",
 "action": "Post as a Reel, then pin it", "status": "suggested"}
```

### Proposal (day 7 / 10 revision)

```json
{
  "id": "p-1712345678",
  "at": 1766000000.0,
  "forDay": 8,
  "observation": "Viewers saved the walking checklist. No reliable follow data yet.",
  "hypothesis": "A named series promise gives people a reason to return.",
  "evidence": [{"label": "12 saves, 1 follow reported", "source": "agent-entered"}],
  "changes": [
    {"path": ["days", 7, "creative", "hook"], "current": "Save this for your next tour.",
     "proposed": "Keep your walk time. On Friday I'll compare two routes.",
     "label": "Hook", "reason": "Names the next episode.", "locked": false}
  ],
  "affectedDays": [8, 11],
  "note": "Friday's carousel must include the comparison."
}
```

All integer indexes in `changes[].path` refer to `campaign.days`. Applying a
proposal accepts a subset of `path` strings, skips locked paths and bump the
revision.

## Endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/agents/{id}/campaign` | – | `{campaign, jobId}` |
| POST | `/api/agents/{id}/campaign` | `{refresh?, settings?}` | `{jobId, status, reused?}` or `{campaign, status:"done", cached:true}` |
| PUT | `/api/agents/{id}/campaign/days/{dayId}` | partial day | `{campaign}` |
| POST | `/api/agents/{id}/campaign/days/{dayId}/status` | `{status}` | `{campaign}` |
| POST | `/api/agents/{id}/campaign/days/{dayId}/preview` | `{}` | `{jobId, status}` |
| GET | `/api/agents/{id}/campaign/days/{dayId}/preview` | – | `{preview}` |
| POST | `/api/agents/{id}/campaign/checkpoints` | `{day, metrics[], observations}` | `{campaign, deltas}` |
| POST | `/api/agents/{id}/campaign/proposal` | `{day}` | `{campaign}` |
| POST | `/api/agents/{id}/campaign/proposal/apply` | `{accepted: ["days.7.creative.hook"]}` | `{campaign}` |
| DELETE | `/api/agents/{id}/campaign/proposal` | – | `{campaign}` |
| GET | `/api/agents/{id}/campaign/export` | `?download=true` | HTML |

Errors are JSON `{"detail": "..."}` with 404 for a missing agent/day, 422 for an
invalid edit or a locked path, 409 for a conflicting running job, 502 for a
model/gateway failure.

## Preview payload

```json
{
  "previewId": "day-02-1712345678",
  "status": "ready",
  "mode": "cards",
  "label": "FFmpeg preview • assembled from existing media",
  "width": 720, "height": 1280, "fps": 30, "seconds": 5.0,
  "videoUrl": "/media/previews/day-02-1712345678.mp4",
  "posterUrl": "/media/previews/day-02-1712345678.jpg",
  "fingerprint": "9f2c1a7b3e4d5c6b",
  "createdAt": 1766000000.0,
  "cards": [{"label": "Opening", "headline": "Where would you park?", "overlay": "Walk it with groceries"}],
  "error": null
}
```

`status: "stale"` keeps the old file and URLs; only the label changes.

## Ownership

| Workstream | Files it may write |
|---|---|
| Lead | `api/campaign_model.py`, integration, final verification |
| Planner | `api/campaign_planner.py` |
| API & persistence | `api/store.py`, `api/app.py` |
| Video | `api/campaign_video.py` |
| Frontend | `web/components/campaign/**`, `web/lib/types.ts`, `web/lib/api.ts`, `web/components/AgentMarketing.tsx`, `web/components/AgentProfile.tsx` |
| Exports & QA | `api/campaign_export.py`, `tests/test_campaign_*.py`, `docs/CAMPAIGN.md` |

No workstream runs `next build` or `tsc` — the lead does that once, after
integration, so two builds never share `.next/`.
