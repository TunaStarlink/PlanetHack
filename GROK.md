# Read this first (Planet Hack)

## Scope

FastAPI + React control plane: news stream, Grok art director, xAI Imagine (16:9 neon matrix CGI), gallery, X post to the account in `X_ACCOUNT_HANDLE` (Tuna Starlink caption on the image; facts from the wire).

## Secrets

Only in `.env` / `backend/.env.local` — never commit. X access tokens must belong to the account in `X_ACCOUNT_HANDLE`.

## Hosting

Primary: **the Beelink** on Starlink. See `docs/BEELINK-INSTALL.md`.

## Key paths

| Path | Role |
|---|---|
| `backend/services/pipeline.py` | Generate orchestration |
| `backend/services/events.py` | News stream ingest + tap |
| `backend/services/x_publish.py` | X image and caption |
| `backend/prompts/styles.yaml` | Style seeds |
| `docs/STYLE-SEEDS.md` | How to share a style |
| `art/<run_id>/` | PNG + meta (`planethack_<id>.png` downloads) |

## By hand

```bash
make dry-run          # no API spend
make backend          # http://127.0.0.1:8010, dies with the shell
make frontend         # http://127.0.0.1:5174
```

## Deploy

A push to `local` publishes the Studio and restarts `tuna-starlink.service`. A push to `main` publishes the public page to the droplet. Neither deploy turns posting on. `SCHEDULE_ENABLED` in `backend/.env.local` stays `false`. `true` makes that restart post a plate every two hours, and `AUTO_PUBLISH` does not stop it. If the flag is `true`, do not restart the unit. Ask Steven. See `docs/DEPLOY-ACTIONS.md`.

Real image: `XAI_API_KEY` + `DRY_RUN=false` in `backend/.env.local`.
