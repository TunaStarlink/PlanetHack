# Planet Hack

A Grok routine writes one finished news post onto branch `grokbot-news`. Studio **Generate** draws that story as a plate. **Post to X** sends the image, the caption, and the plate page.

Series look: hacker-movie **3D digital cyberspace / hacking the planet**.  
Home host: **the Beelink SER9** on Starlink (also runs fine on a laptop).

**Repo:** https://github.com/TunaStarlink/PlanetHack

---

## Product

The routine commits `queue/<YYYYMMDD-HHMM>-<slug>.json` on `grokbot-news`. One file is one story: `headline`, `caption`, `plate_type`, `sources`, and `art_direction`. When nothing is worth a plate, it writes nothing. The Studio does not fetch RSS and does not search X.

Each plate type has its own **Generate** button.

1. **Queue.** Generate reads the oldest unused file for that plate type. An empty queue does nothing.
2. **Imagine** (`grok-imagine-image-quality`, ~$0.05 at 1K, landscape 16:9). The picture is that style's skin in `backend/prompts/styles.yaml`. A headline that names a ship or a Tesla puts that object in the frame. `art_direction` is stored on the run and is not sent to Imagine.
3. **Caption.** The queue caption, with the old robot poem taken out. The app does not rewrite it.
4. Save `art/<run_id>/art.png` and `meta.json`. The file is marked used in `art/.grokbot_queue.json` only after the image is saved. A failed image leaves the file in the queue.
5. **Post to X** is a separate button. One post: the image, the caption, then `https://planethack.space/p/<code>` on its own line. Seven letters and digits. **No hashtags.** No reply. Generate does not post.

Downloads: `planethack_<run_id>.png`.

### Styles

| id | Lane | Shot |
|---|---|---|
| `data-space` | space | Deep space — Starship, Falcon 9, or a Starlink satellite train |
| `space-datacenter` | space | Data center in space — Starlink arrays, one satellite close, Earth behind |
| `planet-core` | space | Planetary mainframe / orbital compute |
| `data-tunnel` | ai | Speed data tunnel (classic vanishing-point) |
| `signal-cathedral` | space | Starlink / RF signal cathedral |
| `rootkit-city` | gpu | Luminous digital city inside the computer — one neon-etched hero |

A Cybertruck, Cybercab, FSD cabin, or Optimus story uses the clear plate of Signal Cathedral, Data Space, Data Tunnel, or Rootkit City, and the object is in the frame. The walk is those four clear plates.

Each type's Generate button takes the next queued file for that plate. The schedule stays off.  
Share new styles: [`docs/STYLE-SEEDS.md`](docs/STYLE-SEEDS.md).

---

## Quick start

```bash
cd ~/PlanetHack
cp backend/.env.example backend/.env.local
# settings only — keys are sealed, see the .env section below

make backend     # http://127.0.0.1:8010  (dev only — dies with the shell)
make frontend    # http://127.0.0.1:5174  (proxies /api → :8010)
```

### Run as a service (survives Grok / logout)

On Beelink WSL (recommended):

```bash
cd ~/PlanetHack
make install-backend
# optional UI: cd frontend && npm install && npm run build && cp -r dist/* ../backend/static/
bash scripts/install-persist.sh
# http://127.0.0.1:8010
systemctl --user status tuna-starlink
```

Details: [`docs/BEELINK-INSTALL.md`](docs/BEELINK-INSTALL.md) §4C.  
Docker alternative: `docker compose up --build -d` → **http://127.0.0.1:8091** (`restart: unless-stopped`).

Zero-cost plumbing test:

```bash
make dry-run
```

Docker:

```bash
# put the same vars in .env next to docker-compose.yml
docker compose up --build
# http://127.0.0.1:8091
```

Beelink install: [`docs/BEELINK-INSTALL.md`](docs/BEELINK-INSTALL.md).

### Public television

`public/` is the site visitors see: a tube set in space, tuned to finished plates. It does not generate or post. Prompts and keys stay on the studio machine. Click the picture and that same set fills the screen, satellites still linked, still floating and turning. Click the empty space and it snaps back to the original size. The knobs stay under the screen. `<` on the left steps back toward the newest plate. `>` on the right steps forward through the older plates. On a wide screen the text under the set is the whole post. On a phone, a short window, or the X app browser, that text stays behind a CC button so it does not cover the set. A plate the wire does not have, or a picture that never landed, shows the carrier-lost card on the glass. The way back to the live set is on the page. A post links to `https://planethack.space/p/<code>`, seven letters and digits, and that address opens the same plate. The run id opens it too.

```bash
make public-feed       # art/ → public/public/feed.json and media/*.jpg
make install-public    # pnpm install
make public            # http://127.0.0.1:5175
```

A push to `local` publishes this Studio onto `~/PlanetHack` and restarts `tuna-starlink.service` at http://127.0.0.1:8010/. A push to `main` publishes the public page to the droplet. Neither one turns posting on. `SCHEDULE_ENABLED` stays `false`. The timer does not generate or post. [`docs/DEPLOY-ACTIONS.md`](docs/DEPLOY-ACTIONS.md). `make frontend` stays the Vite preview on port 5174.

A live box is refreshed with `scripts/sync-public-site.sh`. It reads `deploy/public/.env` (`PUBLIC_HOST`, `PUBLIC_SSH`), which is not committed. `ui` copies the built page. `plate` copies one plate's feed and image. It does not change Caddy or compose. A push to `main` does the same `ui` copy from GitHub Actions ([`docs/DEPLOY-ACTIONS.md`](docs/DEPLOY-ACTIONS.md)). That workflow also leaves Caddy and compose alone.

The droplet is backed up every night by `deploy/backup/backup-run.sh` on the Beelink, pulled to the USB backup disk: [`docs/BACKUP.md`](docs/BACKUP.md).

---

## Full `.env` / `backend/.env.local`

Settings only. Keys never go in an env file: `XAI_API_KEY` and the X keys are sealed with
`systemd-creds --user encrypt` in `~/.config/credstore.encrypted/` and the unit loads them
(`deploy/tuna-starlink.service`, `docs/BACKUP.md` "Secrets register").

```env
# --- generation ---
DRY_RUN=false
ART_STORAGE_PATH=../art

XAI_CHAT_MODEL=grok-4-1-fast-non-reasoning
XAI_IMAGE_MODEL=grok-imagine-image-quality
XAI_IMAGE_RESOLUTION=1k
XAI_IMAGE_SIZE=1792x1024
XAI_IMAGE_ASPECT_RATIO=16:9

DEFAULT_STYLE=data-tunnel

# Generate reads queue/ on branch grokbot-news.
# These wire settings are still in the env file. Generate does not read them.
EVENTS_SOURCE=stream
RSS_INGEST_TTL_MINUTES=45
X_SEARCH_ENABLED=false
X_SEARCH_PRIMARY_ONLY=true
X_SEARCH_TTL_MINUTES=120

# optional local text model on Beelink
EDGE_TEXT=xai
LEMONADE_URL=http://127.0.0.1:13305
LEMONADE_MODEL=Qwen3-4B-GGUF

# Stays false. The timer does not generate or post.
# A site deploy does not set it. See docs/DEPLOY-ACTIONS.md.
SCHEDULE_ENABLED=false
# Unused. The Post button is the only way onto X.
AUTO_PUBLISH=false

# --- X posting account ---
X_ACCOUNT_HANDLE=@<handle>
```

Signing in the posting account (OAuth 2.0; new X apps have no OAuth 1.0a): BrainShare
`files/issue-750/mint_x_750.py` opens a one-time sign-in and seals the refresh token as
`X_REFRESH_TOKEN`; `services/x_auth.py` refreshes it and reseals each rotated one. No token is
written to an env file.

---

## X

| Step | Content |
|---|---|
| Main | Image, the queue caption, then the plate page on its own line. **No hashtags.** |
| Reply | none |

Stored on each run: `x_url`, `x_post_id`, `grokbot_id`, `events_source` (`grokbot-queue`) in `meta.json`.

**Studio** → gallery tile → modal → **Fullscreen** (whole monitor, ← → stack) or **Post to X**. Generate does not post.

---

## Overnight

```env
SCHEDULE_ENABLED=false
AUTO_PUBLISH=false
```

Leave `SCHEDULE_ENABLED` false. A site deploy does not turn it on. With it true, the timer starts and stays idle: it does not generate and does not post. Click **Generate** on a style when you want a plate. Click **Post to X** when that plate should go out. **~$0.05 xAI per intentional generate** at 1K (quality Imagine; `grok-imagine-image` is the cheap run, about $0.02).

---

## API

| Method | Path | |
|---|---|---|
| GET | `/api/health` | disk, xAI, X |
| GET | `/api/styles` | style list |
| POST | `/api/generate` | `{ "style": "data-tunnel", "wait": false }` |
| GET | `/api/pipeline` | current run |
| GET | `/api/gallery` | runs |
| GET | `/api/gallery/{id}/image` | PNG (`planethack_<id>.png`) |
| GET | `/api/publish/status` | X credentials ready? |
| POST | `/api/publish/x` | `{ "run_id": "…" }` — image, caption, then the plate page |

```bash
DRY_RUN=1 ART_STORAGE_PATH=./art python worker/run_once.py --style data-tunnel
```

---

## Docs

| Doc | |
|---|---|
| [`docs/BEELINK-INSTALL.md`](docs/BEELINK-INSTALL.md) | Studio install |
| [`docs/DEPLOY-ACTIONS.md`](docs/DEPLOY-ACTIONS.md) | Local and public deploys |
| [`docs/BACKUP.md`](docs/BACKUP.md) | Backup and restore |
| [`docs/STYLE-SEEDS.md`](docs/STYLE-SEEDS.md) | Add / share style seeds |
| [`GROK.md`](GROK.md) | Agent rules |

---

## Layout

```text
backend/     FastAPI + pipeline + Grok queue + X publish
frontend/    Studio control plane (generate + gallery + Post to X)
worker/      one-shot CLI
deploy/      systemd unit (tuna-starlink.service)
scripts/     install-persist.sh (user service)
docs/        install, styles, creative
art/         generated assets (gitignored content)
scripts/     X OAuth pin finish helper
```
