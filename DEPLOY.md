# Deployment

The app runs as two services:

- `web`: Next.js frontend. It proxies `/api/*` and `/media/*` to the API, so the
  browser only talks to the frontend origin.
- `api`: FastAPI backend with `ffmpeg`. On the free deployment, SQLite,
  downloaded listing photos, edits, and rendered reels use temporary storage.

## Quick local production check

Create `.env` from `.env.example`, fill in the credentials, then run:

```bash
docker compose up --build
```

The agent profile needs a fourth credential, `MONID_API_KEY`, which is billed per
run. It is declared in `render.yaml` and forwarded by `docker-compose.yml` like
the other three, but it is a separate secret — a deployment that has not had it
entered yet still searches the MLS and pulls closed sales, while presence fails
with its own error line naming the missing key.
The public-record path has no search subscription: it uses a self-hosted SearXNG
instance plus the official open-source MCP Fetch server. Docker Compose includes
SearXNG; hosted deployments set `SEARXNG_URL` to an operator-owned instance.

Open <http://localhost:3000>. The API health endpoint is available directly at
<http://localhost:8000/api/health>.

## Deploy on Render

1. Push this repository to GitHub or GitLab.
2. In Render, choose **New > Blueprint** and select the repository.
3. Render reads `render.yaml`. Enter `REAPI_KEY`, `REALESTATE_IMAGE_TOKEN`,
   `API_TEST_KEY` and `MONID_API_KEY` when prompted, then apply the Blueprint.
   Skipping the last one only disables online presence.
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
