# Planet Hack

Cool tech wire (**SpaceX / Tesla / xAI / NVIDIA / AI**) → **newest story first** → **Grok art director** → **xAI Imagine** (neon matrix CGI) → Studio gallery → X.

Series look: hacker-movie **3D digital cyberspace / hacking the planet**.  
Home host: **the Beelink SER9** on Starlink (also runs fine on a laptop).

**Repo:** https://github.com/TunaStarlink/PlanetHack

---

## Product

Each run:

1. **Ingest** lean cool-tech RSS (**3 feeds**, last ~3 days) into `art/.news_stream.json` — drop stories older than **72h**; block soft “photo of the day” features
2. **Single story** — prefer **official X brand posts** (SpaceX / Tesla / NVIDIA / xAI …) when `X_SEARCH_ENABLED`; else newest RSS. Only **visualizable events** (launch, splashdown, chip/silicon, model release) — not games, IR, or academic marketing
3. **Art director** (Grok) metaphors that story into **one neon-night matrix plate** (cyan / magenta / acid-green on void black — not god-ray “heaven” CGI)
4. **Imagine** (`grok-imagine-image-quality`, ~$0.05 1K / ~$0.07 2K, landscape 16:9)
5. Save `art/<run_id>/art.png` + `meta.json`
6. **X post** from Studio tile modal (or `AUTO_PUBLISH`) — image + **Tuna Starlink caption** (~500–1,200 chars: the event, why it matters, the plate as neon art). Facts stay source-only (no invented dates/orbits). **No hashtags**, no reply. Giveaways / air-show ads / IR do not generate.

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

Studio dropdown for manual runs (schedule **off** by default).  
Share new styles: [`docs/STYLE-SEEDS.md`](docs/STYLE-SEEDS.md).

---

## Quick start

```bash
cd ~/PlanetHack
cp backend/.env.example backend/.env.local
# fill keys — see .env section below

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

A push to `local` publishes this Studio onto `~/PlanetHack` and restarts `tuna-starlink.service` at http://127.0.0.1:8010/. A push to `main` publishes the public page to the droplet. `make frontend` stays the Vite preview on port 5174.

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

XAI_CHAT_MODEL=grok-4-1-fast-reasoning
XAI_IMAGE_MODEL=grok-imagine-image-quality
XAI_IMAGE_RESOLUTION=1k
XAI_IMAGE_SIZE=1792x1024
XAI_IMAGE_ASPECT_RATIO=16:9

DEFAULT_STYLE=data-tunnel
EVENTS_SOURCE=stream

# Lean free RSS. TTL avoids re-download every generate.
RSS_INGEST_TTL_MINUTES=20
# X Recent Search is PAID. When ON: prefer official brand posts (primary-only).
# Publish still works with search OFF (RSS caption = source text only).
X_SEARCH_ENABLED=false
X_SEARCH_PRIMARY_ONLY=true
X_SEARCH_TTL_MINUTES=120

# optional local text model on Beelink
EDGE_TEXT=xai
LEMONADE_URL=http://127.0.0.1:13305
LEMONADE_MODEL=Qwen3-4B-GGUF

# --- scheduler OFF — you trigger generate; optional auto-post after ---
SCHEDULE_ENABLED=false
AUTO_PUBLISH=true
# Optional if you re-enable scheduler later:
# SCHEDULE_INTERVAL_MINUTES=40
# SCHEDULE_MAX_RUNS_PER_DAY=5
# SCHEDULE_TIMEZONE=America/New_York

# --- X posting account ---
# post+media only by default; search is X_SEARCH_ENABLED (off).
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
| Main | Image + **Tuna Starlink caption** — event + take + plate, ~500–1,200 chars, **no hashtags** |
| Reply | none |

Stored on each run: `x_url`, `x_post_id`, `stream_slug`, `events_source` in `meta.json`.

**Studio** → gallery tile → modal → **Fullscreen** (whole monitor, ← → stack) or **Post to X**, or enable `AUTO_PUBLISH=true` after generate.

---

## Overnight

```env
SCHEDULE_ENABLED=false
AUTO_PUBLISH=true
EVENTS_SOURCE=stream
X_SEARCH_ENABLED=false
```

No background fires. Click **Generate** when you want a piece; with `AUTO_PUBLISH` it posts after success. No X search. **~$0.05–0.07 xAI per intentional generate** (quality Imagine dominates; set `XAI_IMAGE_MODEL=grok-imagine-image` for ~$0.02 cheap runs).

---

## API

| Method | Path | |
|---|---|---|
| GET | `/api/health` | disk, xAI, X |
| GET | `/api/styles` | style list |
| POST | `/api/generate` | `{ "style": "data-tunnel", "wait": false }` |
| GET | `/api/pipeline` | current run + news stream stats |
| GET | `/api/gallery` | runs |
| GET | `/api/gallery/{id}/image` | PNG (`planethack_<id>.png`) |
| GET | `/api/publish/status` | X credentials ready? |
| POST | `/api/publish/x` | `{ "run_id": "…" }` — image + Tuna Starlink caption |

```bash
DRY_RUN=1 ART_STORAGE_PATH=./art python worker/run_once.py --style data-tunnel
```

---

## Build stats (whole repo)

Fourteen Grok Build sessions (S1–S10 **grok-4.5**, S11–S13 **grok-4.6**, S14 **grok-4.7**).  
Index: [`docs/STATS.md`](docs/STATS.md) · [S1](docs/STATS-SESSION-1.md) · [S2](docs/STATS-SESSION-2.md) · [S3](docs/STATS-SESSION-3.md) · [S4](docs/STATS-SESSION-4.md) · [S5](docs/STATS-SESSION-5.md) · [S6](docs/STATS-SESSION-6.md) · [S7](docs/STATS-SESSION-7.md) · [S8](docs/STATS-SESSION-8.md) · [S9](docs/STATS-SESSION-9.md) · [S10](docs/STATS-SESSION-10.md) · [S11](docs/STATS-SESSION-11.md) · [S12](docs/STATS-SESSION-12.md) · [S13](docs/STATS-SESSION-13.md) · [S14](docs/STATS-SESSION-14.md).

### Lines of code (current repo)

| Area | Lines |
|---|---:|
| Python (`backend/`, `worker/`, `scripts/`) | **5,071** |
| Frontend (`frontend/src`) | **1,122** |
| Style seeds + compose YAML | **168** |
| **Application code** | **~6,361** |
| Docs (`docs/`, README, GROK) | **2,725** |
| Makefile / Dockerfile / `.env.example` / samples | **147** |
| **All product files** | **~9,233** |
| Public television (`public/src`, outside the helper) | **1,381** |

(Excludes `node_modules`, `.venv`, generated `art/`, lockfiles, `public/dist`.) S13→S14 ≈ **+293** app / **~+445** product. The app delta is the public-feed exporter. The visitor site itself is the 1,381-line row.

### Combined session activity (S1–S14)

| Metric | Value |
|---|---:|
| Active engineering time | **~12.9–15.2 hours** (excludes idle) |
| User turns | **~140–141** |
| Assistant messages | **~809** |
| Tool calls | **~1,797** |
| Compactions | **2** |
| Files touched (sum of snapshots) | **~191** (S14 signal was 0; git touched 5 public files) |
| Agent lines added | **~11,492** (S14 signal was 0) |
| Agent lines removed | **~2,048** (S14 signal was 0) |

### Tokens

| What | Value |
|---|---:|
| Context window (S14) | **256,000** |
| Context in use at Session 14 wrap | **130,903** (~**51%**) |
| Lifetime billed in/out tokens | **Not exposed** — xAI / Grok Build dashboard |

`contextTokensUsed` is **window occupancy**, not the sum of every turn.

### Product API spend (art, cumulative)

| Item | Estimate |
|---|---:|
| Live gallery Imagine images | **116** (51 quality ~$0.05 + 65 ~$0.02) ≈ **~$3.85** |
| Experiment images (non-field) | **~17** × ~$0.02 ≈ **~$0.34** |
| X Recent Search | **Primary-only when enabled** (official brands; event + fluff gated) |
| Unattended schedule | **OFF** (service keeps API up; generate is manual) |

---

## Docs

| Doc | |
|---|---|
| [`docs/BEELINK-INSTALL.md`](docs/BEELINK-INSTALL.md) | Beelink / Starlink install |
| [`docs/STYLE-SEEDS.md`](docs/STYLE-SEEDS.md) | Add / share style seeds |
| [`docs/CREATIVE-BRIEF.md`](docs/CREATIVE-BRIEF.md) | Series look |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Topology |
| [`docs/DEPLOY-STRIKELIST.md`](docs/DEPLOY-STRIKELIST.md) | Deploy checklist |
| [`docs/BACKUP.md`](docs/BACKUP.md) | Droplet backup and restore |
| [`docs/SESSION-2-PLAN.md`](docs/SESSION-2-PLAN.md) | Session 2 decisions |
| [`docs/STATS.md`](docs/STATS.md) | Whole-repo LOC + spend index |
| [`docs/STATS-SESSION-1.md`](docs/STATS-SESSION-1.md) | Session 1 tallies |
| [`docs/STATS-SESSION-2.md`](docs/STATS-SESSION-2.md) | Session 2 tallies |
| [`docs/STATS-SESSION-3.md`](docs/STATS-SESSION-3.md) | Session 3 tallies (cost control) |
| [`docs/STATS-SESSION-4.md`](docs/STATS-SESSION-4.md) | Session 4 tallies (experiments + restore) |
| [`docs/STATS-SESSION-5.md`](docs/STATS-SESSION-5.md) | Session 5 tallies (cool-tech wire + service) |
| [`docs/STATS-SESSION-6.md`](docs/STATS-SESSION-6.md) | Session 6 tallies (Data Space + art polish) |
| [`docs/STATS-SESSION-7.md`](docs/STATS-SESSION-7.md) | Session 7 tallies (Studio merge + neon + wire) |
| [`docs/STATS-SESSION-8.md`](docs/STATS-SESSION-8.md) | Session 8 tallies (rootkit craft + Grok 4.5 art director) |
| [`docs/STATS-SESSION-9.md`](docs/STATS-SESSION-9.md) | Session 9 tallies (source-only captions + primary X) |
| [`docs/STATS-SESSION-10.md`](docs/STATS-SESSION-10.md) | Session 10 tallies (dense Rootkit + news ledger) |
| [`docs/STATS-SESSION-11.md`](docs/STATS-SESSION-11.md) | Session 11 tallies (magical stills + event wire) |
| [`docs/STATS-SESSION-12.md`](docs/STATS-SESSION-12.md) | Session 12 tallies (native fullscreen + stack walk) |
| [`docs/STATS-SESSION-13.md`](docs/STATS-SESSION-13.md) | Session 13 tallies (Tuna Starlink posts + Imagine API) |
| [`docs/STATS-SESSION-14.md`](docs/STATS-SESSION-14.md) | Session 14 tallies (public television plate + knobs) |
| [`GROK.md`](GROK.md) | Agent rules |

---

## Layout

```text
backend/     FastAPI + pipeline + cool-tech stream + X publish
frontend/    Studio control plane (generate + gallery + Post to X)
worker/      one-shot CLI
deploy/      systemd unit (tuna-starlink.service)
scripts/     install-persist.sh (user service)
docs/        install, styles, creative, stats
art/         generated assets (gitignored content)
scripts/     X OAuth pin finish helper
```
