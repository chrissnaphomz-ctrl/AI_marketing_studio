# Deployment

The app runs as two services:

- `web`: Next.js frontend. It proxies `/api/*` and `/media/*` to the API, so the
  browser only talks to the frontend origin.
- `api`: FastAPI backend with `ffmpeg`. On the free deployment, SQLite,
  downloaded listing photos, edits, and rendered reels use temporary storage.

## Quick local production check

Create `.env` from `.env.example`, add the three credentials, then run:

```bash
docker compose up --build
```

Open <http://localhost:3000>. The API health endpoint is available directly at
<http://localhost:8000/api/health>.

## Deploy on Render

1. Push this repository to GitHub or GitLab.
2. In Render, choose **New > Blueprint** and select the repository.
3. Render reads `render.yaml`. Enter `REAPI_KEY`, `REALESTATE_IMAGE_TOKEN`, and
   `API_TEST_KEY` when prompted, then apply the Blueprint.
4. Open the URL for `ai-marketing-studio-web` after both services are live.

Both services use Render's free plan. No payment is required, but the free API
spins down after inactivity and its local files are ephemeral. A restart,
redeploy, or spin-down can erase its SQLite database, downloaded photos, edits,
and rendered videos. Treat this deployment as a demo, not permanent storage.

The first request after the API spins down can take about a minute. Video
rendering is also constrained by the free instance's 512 MB memory limit; if a
large reel exceeds that limit, use fewer photos or a smaller output format.

Do not put credentials in `render.yaml` or commit `.env`. Secrets belong in the
Render dashboard. The free deployment does not provide durable application
storage.
