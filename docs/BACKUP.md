# Backing up and restoring Planet Hack: the studio and the droplet

Planet Hack runs in two places. The Studio is this repo on the Beelink, in WSL. A push to `local` restarts `tuna-starlink.service`, which serves the Studio. That restart does not post. `SCHEDULE_ENABLED` stays `false`. The timer does not generate or post. A push to `main` publishes the television and does not start the unit. The droplet runs Caddy serving it from `/root/planethack`. `scripts/push-public.sh` is the hand copy used when restoring. This page lists everything git doesn't hold, how each part is copied, where the copies go, and how to rebuild either box from a run.

One run a night on the Beelink takes both (`deploy/backup/backup-run.sh`), read-only against the droplet. The home PC with the USB backup disk pulls each finished run, checks and drills it there, and sends a Telegram message when anything is wrong (`deploy/backup/pull-runs.sh`).

## What a run takes

### The studio (the Beelink, `~/PlanetHack`)

| What | Where it lives | Method | In the run |
|---|---|---|---|
| The plates | `art/<stamp>/` (`art.png`, `meta.json`; a run that failed has only `meta.json`), `art/experiments/` | `rsync -a`. A file unchanged since the previous run is a hard link into it, so a night costs only the new plates | `studio/art/`, `art.files`, `art.tsv` |
| The news and schedule state | `art/.news_stream.json`, `.news_used.json`, `.schedule_counter.json` | with the plates | `studio/art/` |
| Uncommitted work | the checkout | `git diff --binary HEAD`, and a tar of the untracked files that are not ignored (`*.log` aside) | `studio/repo.head`, `repo.patch`, `untracked.tar.gz` |
| The setup | `~/.config/systemd/user/tuna-starlink.service` and the backup units, `~/.ssh/config`, `deploy/public/.env` (`PUBLIC_HOST`, `PUBLIC_SSH`), the Windows `%USERPROFILE%\.wslconfig`, the inbound Windows firewall rules for WSL, the `WSL keep-alive (Ubuntu)` scheduled task, the backend venv's packages | copied; the firewall rules read and the task exported (`Export-ScheduledTask`) through `powershell.exe`; `pip freeze`. `state.tsv` records linger, each unit's state, the task's state and the Python, Node, pnpm and OS versions | `studio/setup.tar.gz` |
| Secrets | `backend/.env.local` (the xAI key and the X tokens), the droplet's SSH private key | tar piped into `gpg --encrypt`, never written in plaintext | `secrets/studio.tar.gz.gpg`, `index.tsv` |

Not backed up, because they come back from git and the package managers: `backend/.venv`, `frontend/node_modules`, `public/node_modules`, `backend/static` and `public/dist` (the builds), and `public/public/media` and `feed.json`, which `scripts/export_public_feed.py` writes from `art/`.

### The droplet (`/root/planethack`)

| What | Where it lives | Method | In the run |
|---|---|---|---|
| Compose file and Caddyfile | `docker-compose.yml`, `Caddyfile`, their `*.bak-*` copies | tar over SSH. Each is compared with `deploy/public/` at this repo's HEAD | `deploy.tar.gz`, `deploy.files`, `drift.tsv` (`same` or `differs`) |
| `.env` | `PUBLIC_HOST`, written by `scripts/push-public.sh` | in `deploy.tar.gz` while it holds `PUBLIC_HOST` alone. Any other key is a secret, so the run leaves `.env` out and exits 6 | `deploy.tar.gz` |
| The television's files | `site/` (bind mount `/srv/site`) | the studio builds and pushes it, so the run lists the droplet's files and takes only the ones the studio's `public/dist` and `public/public` cannot republish, mostly old hashed bundles in `assets/` | `site.tsv`, `site-missing.tar.gz` |
| The Caddy image | `caddy:2.8` | not backed up: pulled again. Its id is recorded | `images.tsv` |
| Caddy `caddy_data`, `caddy_config` | compose volumes | not backed up: Caddy issues a new certificate for `PUBLIC_HOST` on an empty volume | |

## The run

```text
~/planethack-backups/runs/<YYYY-MM-DDTHHMMZ>/     on the Beelink, outside the repo
  deploy.tar.gz  deploy.files  drift.tsv  images.tsv  site.tsv  [site-missing.tar.gz]
  studio/art/  art.files  art.tsv  repo.head  repo.patch  untracked.tar.gz  setup.tar.gz
  secrets/studio.tar.gz.gpg  index.tsv
  repos.txt  STATUS  run.log
  MANIFEST.sha256                                 sha256 of every file but run.log, written last
```

The first run is about 220 MB, almost all of it `studio/art/`, and a later one about 4 MB. A run takes about 15 seconds.

`STATUS` holds the exit code and each missing row. Exit 0 means every row landed. Exit 6 means a row is missing and the rest are in the run. Exit 7 means the secrets are missing, which includes no recipient set, and 6 wins over 7. Exit 2 means `deploy/public/.env` has no `PUBLIC_SSH`, and exit 4 that another run holds the lock. The unit treats 6 and 7 as finished (`SuccessExitStatus=6 7`), and the alert comes from the pull, which reads `STATUS`. The Beelink keeps 14 daily and 8 weekly runs (`deploy/backup/backup_prune.py`), so a backup disk that is away for a while loses nothing.

```bash
bash ~/PlanetHack/deploy/backup/backup-run.sh      # one run now
systemctl --user list-timers planethack-backup.timer
journalctl --user -u planethack-backup -n 30
```

`PLANETHACK_SSH`, `STAGE`, `TSA` (the studio checkout) and `RECIPIENT` override the defaults.

## The secrets copy

The run encrypts to a gpg public key whose private half stays with the owner, never on the Beelink. The Beelink reads the fingerprint from `~/.config/planethack-backup/recipient`, and the public key must be in its keyring. Until both are there every run exits 7 and has no `secrets/`. From the box that holds the key:

```bash
FP=<fingerprint>
gpg --armor --export "$FP" | ssh <user>@<beelink> 'gpg --batch --import'
ssh <user>@<beelink> "mkdir -p ~/.config/planethack-backup && echo $FP > ~/.config/planethack-backup/recipient"
```

The drill checks that each `secrets/*.gpg` is encrypted to that key by reading its packets. It never decrypts.

## The destination

The runs go to the USB backup disk on the home PC, mounted at `/mnt/e`, in their own folder `/mnt/e/planethack-backup/runs/`. `pull-runs.sh` runs there and reads the Beelink's `user@host` from `~/.config/planethack-backup/pull.env` (`SRC_HOST=...`). Each night it:

1. lists the Beelink's runs that have a `MANIFEST.sha256` and copies the ones the disk lacks (`rsync -rtH`, unchanged files hard-linked to the disk's newest run, so only new plates cross the link);
2. runs `sha256sum -c` on the disk, then `restore-drill.sh`, which writes `DRILL.txt` beside the run;
3. prunes the disk to 14 daily and 8 weekly;
4. reads the newest run's age and `STATUS`.

| Exit | Meaning |
|---|---|
| 2 | no `SRC_HOST` |
| 3 | the disk is not mounted |
| 5 | a copy failed its manifest |
| 6 | the newest run's `STATUS` names a missing row |
| 7 | the newest run has no secrets copy |
| 8 | the newest run is over 26 hours old (the Beelink's timer did not run) |
| 9 | a run whose `STATUS` was clean failed its drill |
| 10 | the Beelink not reached |

## The schedule

| Unit | Box | When |
|---|---|---|
| `planethack-backup.timer` → `planethack-backup.service` (`backup-run.sh`) | the Beelink | 04:00 local, `Persistent=true` |
| `planethack-backup-pull.timer` → `planethack-backup-pull.service` (`pull-runs.sh`) | the home PC | 05:30 local, `Persistent=true` |
| `planethack-backup-pull-alert.service` (`pull-runs.sh --failed`) | the home PC | `OnFailure=` of the pull |

Any pull exit but 0 sends the exit code, what it means and the last 12 lines of `~/.cache/planethack-backup/pull.log` through the Telegram bot (`TOKEN`, `CHAT_ID` in the home PC's `~/.env`). A run that never started on the Beelink shows up as exit 8 the next morning. Both boxes need linger on (`loginctl enable-linger`) so the timers run with nobody logged in.

On the Beelink linger is not enough: WSL stops the distro a few seconds after its last `wsl.exe` client exits, so with the WSL window closed there is no systemd, no 04:00 run and no sshd for the pull (exit 10 the next morning). [`deploy/backup/wsl-keepalive.ps1`](../deploy/backup/wsl-keepalive.ps1) registers the `WSL keep-alive (Ubuntu)` scheduled task for the Windows user: from logon on it holds one hidden `wsl.exe` (`conhost.exe --headless`) running `sleep infinity` in Ubuntu, checks every 5 minutes that it still runs, and restarts it on failure. The trigger is the logon, so after a reboot nothing runs until that user logs on. A timer missed while WSL was down runs when it comes back (`Persistent=true`). The home PC has no task: its WSL is kept up by a terminal that starts with the user's session.

On the Beelink:

```bash
cp ~/PlanetHack/deploy/backup/systemd/planethack-backup.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now planethack-backup.timer
cd ~/PlanetHack && powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w deploy/backup/wsl-keepalive.ps1)"   # the keep-alive task
```

On the home PC, with a clone of this repo at `~/PlanetHack` and its SSH key in the Beelink's `authorized_keys`:

```bash
mkdir -p ~/.config/planethack-backup
echo 'SRC_HOST=<user>@<beelink>' > ~/.config/planethack-backup/pull.env
cp ~/PlanetHack/deploy/backup/systemd/planethack-backup-pull* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now planethack-backup-pull.timer
bash ~/PlanetHack/deploy/backup/pull-runs.sh --test        # one test message
systemctl --user start planethack-backup-pull.service             # the first pull now
```

## Restore

Pick a run and check it first, on either box:

```bash
RUN=/mnt/e/planethack-backup/runs/<stamp>          # or ~/planethack-backups/runs/<stamp> on the Beelink
(cd $RUN && sha256sum -c --quiet MANIFEST.sha256)
bash ~/PlanetHack/deploy/backup/restore-drill.sh $RUN   # touches nothing live; writes $RUN/DRILL.txt
```

The drill checks the manifest and `STATUS`. It unpacks `deploy.tar.gz` and `site-missing.tar.gz` into scratch and finds every file they should hold. It finds every file `art.files` names, reads every `meta.json`, every `art.png` of a plate that did not fail and the news state, checks out `repo.head` into scratch and applies `repo.patch` to it, unpacks `setup.tar.gz`, and reads the recipient of each `secrets/*.gpg`. The setup must hold the keep-alive task's XML, and that XML must name `wsl.exe`; runs from before 2026-12-13 have no XML and fail that line. A row the run's `STATUS` names missing fails it.

### The studio on a new Beelink

The Windows side first, in an admin PowerShell. WSL runs Ubuntu with mirrored networking, and its sshd needs an inbound rule so the home PC can pull. `setup.tar.gz` holds the old `windows/.wslconfig`, `windows/firewall.tsv` and `windows/wsl-keepalive.xml` (the keep-alive task, registered again from WSL at the end).

```powershell
wsl --install -d Ubuntu
Set-Content "$env:USERPROFILE\.wslconfig" "[wsl2]`nnetworkingMode=mirrored"
New-NetFirewallRule -DisplayName "WSL2 SSH 22" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 22
```

Then in WSL, with `$RUN` copied onto the box. Install Tailscale, `openssh-server`, Python, Node and pnpm at the versions in `state.tsv`, and enable systemd in `/etc/wsl.conf`.

```bash
mkdir -p /tmp/setup && tar -xzf $RUN/studio/setup.tar.gz -C /tmp/setup
cat /tmp/setup/state.tsv

# the checkout at the backed-up HEAD, its uncommitted work and untracked files
git clone https://github.com/TunaStarlink/PlanetHack.git ~/PlanetHack
cd ~/PlanetHack
git checkout -b restored "$(cat $RUN/studio/repo.head)"
git apply $RUN/studio/repo.patch
tar -xzf $RUN/studio/untracked.tar.gz

# the plates and the news state
rsync -a $RUN/studio/art/ ~/PlanetHack/art/

# the setup
cp /tmp/setup/deploy-public/.env deploy/public/.env
mkdir -p ~/.ssh && cp /tmp/setup/ssh/config ~/.ssh/config

# the secrets, on a box that holds the private key, then copied over
gpg -d $RUN/secrets/studio.tar.gz.gpg | tar -xzPf -     # backend/.env.local and ~/.ssh/<droplet key>, at their old paths
chmod 600 ~/.ssh/id_* backend/.env.local

# the builds
make install-backend
backend/.venv/bin/pip install -r /tmp/setup/pip-freeze.txt
(cd frontend && npm install && npm run build && mkdir -p ../backend/static && cp -r dist/* ../backend/static/)
make install-public

# the services
bash scripts/install-persist.sh                          # tuna-starlink.service on :8010, linger on
cp deploy/backup/systemd/planethack-backup.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now planethack-backup.timer
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w deploy/backup/wsl-keepalive.ps1)"   # WSL stays up with no window open
curl -s http://127.0.0.1:8010/api/health
```

`state.tsv` records whether `tuna-starlink.service` was enabled; `install-persist.sh` enables it. The secrets tar holds absolute paths under the old home, so a different user name means extracting it into a scratch folder and copying the two files.

### The droplet's deploy files

On a new droplet with Docker and the compose plugin:

```bash
ssh $PUBLIC_SSH 'mkdir -p /root/planethack/site'
cat $RUN/deploy.tar.gz | ssh $PUBLIC_SSH 'tar -xzf - -C /root/planethack'
```

On the running droplet, copying them back and running `docker compose up -d caddy` recreates the Caddy container, which is a live restart.

### The television

Push the build first, then the files it cannot make:

```bash
bash ~/PlanetHack/scripts/push-public.sh
cat $RUN/site-missing.tar.gz | ssh $PUBLIC_SSH 'tar -xzf - -C /root/planethack/site'
ssh $PUBLIC_SSH 'cd /root/planethack && docker compose up -d caddy'
```

## Secrets register

Names and places only.

| Secret | Where it lives | In a run | If it is lost |
|---|---|---|---|
| `XAI_API_KEY` | sealed: `~/.config/credstore.encrypted/XAI_API_KEY.cred` (`systemd-creds --user`, this Beelink's host key) | no: a sealed file opens only on this box | a new key on the TunaStarlink team in the xAI console, then seal it (BrainShare #750) |
| `X_API_KEY`, `X_API_SECRET`, `X_BEARER_TOKEN` | sealed, the same folder | no | console.x.com, app "TunaStarlink Planet Hack" (owned by @TunaStarlink): Keys and Tokens, regenerate, then seal each |
| `X_CLIENT_ID`, `X_CLIENT_SECRET` | sealed, the same folder | no | the same app's OAuth 2.0 settings (Automated App / Bot, callback `http://127.0.0.1:8765/callback`) |
| `X_REFRESH_TOKEN` | sealed, the same folder; X rotates it on every refresh and `services/x_auth.py` reseals it | no | sign in again as @TunaStarlink with BrainShare `files/issue-750/mint_x_750.py` |
| The droplet's SSH private key | `~/.ssh/`, named in `~/.ssh/config` | `secrets/studio.tar.gz.gpg` | a new key added to the droplet's `authorized_keys` from the DigitalOcean console |
