# Beelink install — Planet Hack

Primary home for this app: **the Beelink SER9 MAX (Windows) on Starlink**.

---

## What runs on the Beelink

| Component | Required? | Notes |
|---|---|---|
| Planet Hack (Docker or Python) | **Yes** | Generate + gallery + X post |
| Internet (Starlink) | **Yes** | xAI Imagine + X API |
| `XAI_API_KEY` + the X keys for the posting account | **Yes** | Sealed with `systemd-creds` (`docs/BACKUP.md`, "Secrets register") |
| Local disk for `art/` | **Yes** | PNGs + meta.json |
| Lemonade | Optional | Text only (`EDGE_TEXT=lemonade`) |
| Docker Desktop | Recommended | One-command runtime |

---

## 1. Copy the repo onto the Beelink

Any of:

- `git clone` / pull from your remote  
- USB / network share from the gaming PC  
- `scp -r PlanetHack/` over Tailscale  

Suggested path:

```text
C:\Users\tunas\PlanetHack
```

or WSL:

```text
~/PlanetHack
```

---

## 2. Create art storage

```powershell
mkdir D:\TunaStarLink\art
```

(or `./art` inside the repo)

---

## 3. Environment file

Create `backend/.env.local` with settings only. Keys are sealed with `systemd-creds` and loaded by the unit, never written to an env file (`docs/BACKUP.md`, "Secrets register"):

```env
DRY_RUN=false
ART_STORAGE_PATH=/art
XAI_CHAT_MODEL=grok-4-1-fast-non-reasoning
XAI_IMAGE_MODEL=grok-imagine-image-quality
XAI_IMAGE_RESOLUTION=1k
DEFAULT_STYLE=data-tunnel

# Generate reads queue/ on branch grokbot-news. It does not fetch RSS or search X.
# SCHEDULE_ENABLED stays false. The timer does not generate or post.
# A site deploy does not set it. See docs/DEPLOY-ACTIONS.md.
SCHEDULE_ENABLED=false
# Unused. The Post button is the only way onto X.
AUTO_PUBLISH=false

# X — posting-account user tokens (a developer app shared with another account is OK)
X_ACCOUNT_HANDLE=@<handle>
```

**Do not** reuse another account's *access* tokens. App API key/secret can be the same developer project; access tokens must be for the account in `X_ACCOUNT_HANDLE`.

---

## 4A. Docker (recommended)

Install [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/).

From the repo root:

```powershell
cd C:\Users\tunas\PlanetHack
docker compose up --build -d
```

- UI/API: **http://127.0.0.1:8091**  
- Art volume: `./art` → `/art` in the container  

Logs:

```powershell
docker compose logs -f
```

Stop:

```powershell
docker compose down
```

---

## 4B. Native Python (no Docker)

Needs Python 3.12 + Node 20 if you rebuild the frontend.

```powershell
cd C:\Users\tunas\PlanetHack
# or in WSL:
cd ~/PlanetHack
make install-backend
# production-ish: build frontend once, serve from backend/static
cd frontend && npm install && npm run build
# copy dist into backend/static
mkdir -p ../backend/static && cp -r dist/* ../backend/static/
cd ../backend
# set ART_STORAGE_PATH and env, then:
.venv\Scripts\uvicorn main:app --host 0.0.0.0 --port 8010
```

---

## 4C. Run as a service (survives Grok sessions)

**Do not** rely on `nohup uvicorn` started inside a Grok/agent shell — that dies when the session ends.

### WSL / Linux: systemd user unit (recommended on Beelink WSL)

Unit file in repo: [`deploy/tuna-starlink.service`](../deploy/tuna-starlink.service)  
Installer: [`scripts/install-persist.sh`](../scripts/install-persist.sh)

```bash
cd ~/PlanetHack
# backend/.env.local filled; venv installed (make install-backend)
# frontend built into backend/static if you want UI without Vite
bash scripts/install-persist.sh
```

What it does:

- Installs `~/.config/systemd/user/tuna-starlink.service`
- `systemctl --user enable --now tuna-starlink`
- Enables **linger** so the service keeps running after logout
- Restarts on crash (`Restart=always`)
- Logs to `~/PlanetHack/uvicorn.log` (+ journal)

| Action | Command |
|---|---|
| Status | `systemctl --user status tuna-starlink` |
| Logs | `journalctl --user -u tuna-starlink -f` or `tail -f ~/PlanetHack/uvicorn.log` |
| Restart | `systemctl --user restart tuna-starlink` |
| Stop | `systemctl --user stop tuna-starlink` |
| Disable | `systemctl --user disable --now tuna-starlink` |

**UI:** http://127.0.0.1:8010  

A push to `local` builds the Studio UI, copies it into this checkout, and restarts `tuna-starlink`. See [`DEPLOY-ACTIONS.md`](DEPLOY-ACTIONS.md).

### Docker: restart policy

`docker-compose.yml` already has `restart: unless-stopped`.

```bash
docker compose up --build -d
# http://127.0.0.1:8091
```

Survives container exits; Docker Desktop must be running.

### Windows reboot

| Goal | How |
|---|---|
| WSL service after reboot | Docker Desktop “Start when you log in”, **or** Task Scheduler → `wsl -e systemctl --user start tuna-starlink` at logon |
| Always-on container | Docker Desktop autostart + `docker compose up -d` |

**Data persistence (already on disk):** `art/`, `backend/.env.local`, and `art/.grokbot_queue.json` (queue ids already drawn). Independent of the Grok session. The routine's queue files live on branch `grokbot-news`, not on this disk.

---

## 5. First checks on Starlink

1. Open `http://127.0.0.1:8091` (Docker) or `:8010` (native/service)  
2. Health: **xai** + **x** green  
3. Studio → **Generate** on one plate type. An empty queue does nothing  
4. Gallery → confirm PNG and the queue caption  
5. **Post to X** from the gallery tile when that plate should go out  

Starlink tip: each run downloads **one image** (~0.5 MB). No model weights over the link.

---

## 6. Overnight / schedule

| Env | Meaning |
|---|---|
| `SCHEDULE_ENABLED=false` | Required. The unit serves the Studio. It does not generate or post on a timer. A site deploy does not change this. |
| `SCHEDULE_ENABLED=true` | The timer starts and stays idle. It does not generate and does not post. Leave the flag false. Ask Steven before changing it. |
| `AUTO_PUBLISH` | Unused. Generate does not post. The Post button is the only way onto X. |

**Cost ballpark (cheap Imagine model):**

- ~**$0.05–0.07** xAI per full run (quality Imagine dominates; cheap model still available)  
- X posts use your **X API plan limits**, not xAI credits  

---

## 7. X post behavior

- **Main:** the image, the queue caption, then the plate page on its own line. No hashtags.
- **Reply:** none.
- The picture is the style skin. `art_direction` from the queue file is stored in `meta.json` and is not sent to Imagine.

The routine writes the story. The Studio does not pick one.

---

## 8. Firewall / Tailscale (optional)

- Local UI only: no firewall change  
- Remote from gaming PC: allow inbound on 8091/8010 for Tailscale, or SSH tunnel  

---

## Related

- `docs/DEPLOY-ACTIONS.md` — local and public deploys  
- `docs/BACKUP.md` — backup and restore  
- `docs/STYLE-SEEDS.md` — share a style seed  
