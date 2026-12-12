# Backing up the Planet Hack droplet

The Planet Hack television runs on one droplet: Caddy serving `site/` from `/root/planethack`. Most of it can be rebuilt from this repo, and this page names the parts that can't, how each one is copied, where the copies go, and how they come back. The Beelink that builds and pushes the television takes one run a night, read-only against the droplet (`deploy/backup/backup-run.sh`). The home PC with the USB backup disk pulls each finished run, checks and drills it there, and sends a Telegram message when anything is wrong (`deploy/backup/pull-runs.sh`).

## What a run takes

| What | Where it lives on the droplet | Method | In the run | Restore |
|---|---|---|---|---|
| Compose file and Caddyfile | `/root/planethack/docker-compose.yml`, `Caddyfile`, their `*.bak-*` copies | tar over SSH. Each is compared with `deploy/public/` at this repo's HEAD | `deploy.tar.gz`, `deploy.files`, `drift.tsv` (`same` or `differs`) | [The deploy files](#the-deploy-files) |
| `.env` | `/root/planethack/.env`: `PUBLIC_HOST`, written by `scripts/push-public.sh` | in `deploy.tar.gz` while it holds `PUBLIC_HOST` alone. Any other key is a secret: the run leaves `.env` out and exits 6 | `deploy.tar.gz` | [The deploy files](#the-deploy-files), or `scripts/push-public.sh` rewrites it |
| The television's files | `site/` (bind mount `/srv/site`: `index.html`, `assets/`, `feed.json`, `media/`) | the Beelink builds and pushes it, so the run lists the droplet's files and takes only the ones the Beelink's `public/dist` and `public/public` cannot republish, which are mostly old hashed bundles in `assets/` that the current build no longer makes | `site.tsv`, `site-missing.tar.gz` | [The television](#the-television) |
| The Caddy image | `caddy:2.8` | not backed up: pulled again. Its id is recorded | `images.tsv` | `docker compose up -d caddy` |
| Caddy `caddy_data`, `caddy_config` | compose volumes | not backed up: Caddy issues a new Let's Encrypt certificate and account key for `PUBLIC_HOST` on an empty volume | | `docker compose up -d caddy` |
| This repo | GitHub | not backed up. The Beelink's HEAD and dirty count are recorded | `repos.txt` | `git clone` |

The Beelink's own `deploy/public/.env` (`PUBLIC_HOST`, `PUBLIC_SSH`) is two lines that are in neither git nor a run, and is rewritten by hand. A run is about 3.3 MB, almost all of it `site-missing.tar.gz`, and takes under 10 seconds.

## The run

```text
~/planethack-backups/runs/<YYYY-MM-DDTHHMMZ>/     on the Beelink, outside the repo
  deploy.tar.gz  deploy.files  drift.tsv  images.tsv  site.tsv  repos.txt  STATUS  run.log
  site-missing.tar.gz                             only when the droplet has a file the build cannot republish
  MANIFEST.sha256                                 sha256 of every file but run.log, written last
```

`STATUS` holds the exit code and each missing row. Exit 0 means every row landed. Exit 6 means a row is missing and the rest are in the run. Exit 2 means `deploy/public/.env` has no `PUBLIC_SSH`, and exit 4 that another run holds the lock. The unit treats 6 as finished (`SuccessExitStatus=6`), and the alert comes from the pull, which reads `STATUS`. The Beelink keeps 14 daily and 8 weekly runs (`deploy/backup/backup_prune.py`), so a backup disk that is away for a while loses nothing.

```bash
bash ~/tuna-starlink-app/deploy/backup/backup-run.sh      # one run now
systemctl --user list-timers planethack-backup.timer
journalctl --user -u planethack-backup -n 30
```

`PLANETHACK_SSH`, `STAGE` and `TSA` (the checkout whose build is pushed) override the defaults.

## The destination

The runs go to the USB backup disk on the home PC, mounted at `/mnt/e`, in their own folder `/mnt/e/planethack-backup/runs/`. `pull-runs.sh` runs there and reads the Beelink's `user@host` from `~/.config/planethack-backup/pull.env` (`SRC_HOST=...`). Each night it:

1. lists the Beelink's runs that have a `MANIFEST.sha256` and copies the ones the disk lacks (`rsync -rt`);
2. runs `sha256sum -c` on the disk, then `restore-drill.sh`, which writes `DRILL.txt` beside the run;
3. prunes the disk to 14 daily and 8 weekly;
4. reads the newest run's age and `STATUS`.

Its exit codes:

| Exit | Meaning |
|---|---|
| 2 | no `SRC_HOST` |
| 3 | the disk is not mounted |
| 5 | a copy failed its manifest |
| 6 | the newest run's `STATUS` names a missing row |
| 8 | the newest run is over 26 hours old (the Beelink's timer did not run) |
| 9 | a run whose `STATUS` was clean failed its drill |
| 10 | the Beelink not reached |

## The schedule

| Unit | Box | When |
|---|---|---|
| `planethack-backup.timer` → `planethack-backup.service` (`backup-run.sh`) | the Beelink | 04:00 local, `Persistent=true` |
| `planethack-backup-pull.timer` → `planethack-backup-pull.service` (`pull-runs.sh`) | the home PC | 05:30 local, `Persistent=true` |
| `planethack-backup-pull-alert.service` (`pull-runs.sh --failed`) | the home PC | `OnFailure=` of the pull |

Any pull exit but 0 sends the exit code, what it means and the last 12 lines of `~/.cache/planethack-backup/pull.log` through the Telegram bot (`TOKEN`, `CHAT_ID` in the home PC's `~/.env`). A run that never started on the Beelink shows up as exit 8 the next morning. Both boxes need linger on for the user (`loginctl enable-linger`) so the timers run with nobody logged in.

On the Beelink:

```bash
cp ~/tuna-starlink-app/deploy/backup/systemd/planethack-backup.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now planethack-backup.timer
```

On the home PC, with a clone of this repo at `~/tuna-starlink-app` and its SSH key in the Beelink's `authorized_keys`:

```bash
mkdir -p ~/.config/planethack-backup
echo 'SRC_HOST=<user>@<beelink>' > ~/.config/planethack-backup/pull.env
cp ~/tuna-starlink-app/deploy/backup/systemd/planethack-backup-pull* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now planethack-backup-pull.timer
bash ~/tuna-starlink-app/deploy/backup/pull-runs.sh --test        # one test message
systemctl --user start planethack-backup-pull.service             # the first pull now
```

## Restore

Pick a run and check it first, on either box:

```bash
RUN=/mnt/e/planethack-backup/runs/<stamp>          # or ~/planethack-backups/runs/<stamp> on the Beelink
(cd $RUN && sha256sum -c --quiet MANIFEST.sha256)
bash ~/tuna-starlink-app/deploy/backup/restore-drill.sh $RUN   # touches nothing live; writes $RUN/DRILL.txt
```

The drill checks the manifest and `STATUS`, unpacks `deploy.tar.gz` into scratch and finds every file `deploy.files` names with `docker-compose.yml` and `Caddyfile` among them and `.env` holding `PUBLIC_HOST` alone, and unpacks `site-missing.tar.gz` and finds every file `site.tsv` names. A row the run's `STATUS` names missing fails it.

### The deploy files

On a new droplet with Docker and the compose plugin:

```bash
ssh $PUBLIC_SSH 'mkdir -p /root/planethack/site'
cat $RUN/deploy.tar.gz | ssh $PUBLIC_SSH 'tar -xzf - -C /root/planethack'
```

On the running droplet, copying them back and running `docker compose up -d caddy` recreates the Caddy container, which is a live restart.

### The television

Push the build first, then the files it cannot make:

```bash
bash ~/tuna-starlink-app/scripts/push-public.sh
cat $RUN/site-missing.tar.gz | ssh $PUBLIC_SSH 'tar -xzf - -C /root/planethack/site'
ssh $PUBLIC_SSH 'cd /root/planethack && docker compose up -d caddy'
```
