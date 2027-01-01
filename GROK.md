# Read this first (Planet Hack)

## Scope

FastAPI + React Studio. A Grok routine commits `queue/<YYYYMMDD-HHMM>-<slug>.json` on branch `grokbot-news`. Each style's Generate draws the oldest unused file for that plate. The skin in `backend/prompts/styles.yaml` is the picture. The queue caption is the post text. Post to X is one post to `X_ACCOUNT_HANDLE`: the image, the caption, then `https://planethack.space/p/<code>`. Generate does not post.

## Secrets

Settings only in `backend/.env.local`. Keys are sealed with `systemd-creds` (`docs/BACKUP.md`, "Secrets register") and are never committed. X access tokens must belong to the account in `X_ACCOUNT_HANDLE`.

## Hosting

Primary: **the Beelink** on Starlink. See `docs/BEELINK-INSTALL.md`.

## Key paths

| Path | Role |
|---|---|
| `backend/services/grokbot_news.py` | Read `queue/` on `grokbot-news`. Mark a file used only after the image is saved |
| `backend/services/pipeline.py` | One plate from that file. Does not post |
| `backend/services/x_publish.py` | One X post: image, caption, plate page. No reply |
| `backend/prompts/styles.yaml` | The picture |
| `docs/STYLE-SEEDS.md` | How to share a style |
| `art/<run_id>/` | PNG + meta (`planethack_<id>.png` downloads) |
| `art/.grokbot_queue.json` | Ids already drawn. Local. Not committed |

`backend/services/events.py` is the old RSS and X wire. Generate does not read it.

## By hand

```bash
make dry-run          # no API spend
make backend          # http://127.0.0.1:8010, dies with the shell
make frontend         # http://127.0.0.1:5174
```

## Deploy

A push to `local` publishes the Studio and restarts `tuna-starlink.service`. A push to `main` publishes the public page to the droplet. Neither deploy turns posting on. `SCHEDULE_ENABLED` in `backend/.env.local` stays `false`. The timer does not generate and does not post. `AUTO_PUBLISH` does not post. The Post button is the only way onto X. Leave the flag false. Ask Steven before changing it. See `docs/DEPLOY-ACTIONS.md`.

A real image needs the sealed `XAI_API_KEY` and `DRY_RUN=false`.
