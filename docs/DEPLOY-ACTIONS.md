# Deploying from GitHub Actions

PlanetHack has a local site and a public site. The local site is the Studio at http://127.0.0.1:8010/, and a push to `local` redeploys it. The public site is https://planethack.space/, and a push to `main` redeploys it. PlanetHack has no dev branch.

PlanetHack-X development is the unit at http://127.0.0.1:8020/x/. Its production site is https://planethack.space/x/.

The droplet PlanetHack-X unit uses the dev X app's client id and secret, and its own Fernet key. A separate prod X app can wait.

## The site is not the poster

Publishing the public page or the Studio does not turn posting on.

`scripts/ci-deploy-public.sh` copies the page. It does not start `tuna-starlink` and it does not post.

`scripts/ci-deploy-local.sh` restarts `tuna-starlink.service` so the Studio on port 8010 comes back. That restart reads `backend/.env.local` and does not change it. `SCHEDULE_ENABLED` stays `false`. When it is `true`, the restarted process posts on its own: minute 0 of every second hour, America/New_York, one plate, then an X post to `X_ACCOUNT_HANDLE`. `AUTO_PUBLISH=false` does not stop that. Before a local deploy, read the flag. If it is `true`, do not restart the unit. Ask Steven. Setting the flag, or starting the unit while it is true, is a separate ask from deploying the site.

## What runs

PlanetHack `.github/workflows/deploy-public.yml`:

- Every push and pull request builds the Studio UI and the public page.
- A push to `local`, or a manual run with target `local`, publishes the Studio onto `~/PlanetHack` and restarts `tuna-starlink.service` (`scripts/ci-deploy-local.sh`). The job runs on a self-hosted runner labeled `starlinkai`. It leaves `.venv`, `art/`, and `.env.local` in place. It stops if that checkout has uncommitted tracked changes. The API is http://127.0.0.1:8010/. `make frontend` on port 5174 is the Vite preview and is separate. The restart does not turn posting on. `SCHEDULE_ENABLED` in that `.env.local` must already be `false`. See "The site is not the poster" above.
- A push to `main`, or a manual run with target `public`, copies `dist/assets/` and then `dist/index.html` to `/root/planethack/site/` (`scripts/ci-deploy-public.sh`).
- The public deploy does not write or delete `feed.json` or `media/`, and it keeps old hashed bundles.
- It does not write the Caddyfile or the compose file. It logs a warning when the droplet copies differ from `deploy/public/`.

PlanetHack-X `.github/workflows/deploy.yml`:

- Every push and pull request builds the frontend and runs the backend tests against that build.
- A push to `dev`, or a manual run with target `development`, updates `~/PlanetHack-X` on StarlinkAI and restarts the user unit (`scripts/ci-deploy-dev.sh`). That job waits for a self-hosted runner labeled `starlinkai`.
- A push to `main`, or a manual run with target `production`, copies the app to `/opt/planethack-x` and restarts `planethack-x.service` (`scripts/ci-deploy-prod.sh`).

`scripts/push-public.sh` still copies this repo's Caddyfile onto the droplet, and it rsyncs `public/dist/` with `--delete`, which removes `feed.json` and `media/` if they were not exported locally first. After a `/x` route is added on the droplet, that script would remove it. Use `scripts/sync-public-site.sh` or this workflow for the page.

## One-time setup

Do this on StarlinkAI. The same deploy key and the same three secrets go on both repos. Each repo needs its own self-hosted runner registration on this machine, both labeled `starlinkai`. A runner registered on one repo does not pick up jobs from the other.

### Prod SSH

The droplet login used by `PUBLIC_SSH` is `~/.ssh/id_ed25519`. `id_ed25519_spark` is not accepted.

1. Deploy key, no passphrase, only for Actions:

```bash
ssh-keygen -t ed25519 -N "" -C "github-actions-deploy@planethack" -f ~/.ssh/planethack_gha_deploy
```

2. Public half on the droplet, as root:

```bash
ssh "$PUBLIC_SSH" 'mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys' < ~/.ssh/planethack_gha_deploy.pub
ssh -i ~/.ssh/planethack_gha_deploy -o IdentitiesOnly=yes "$PUBLIC_SSH" 'echo deploy key works'
```

3. Host key the runner must already trust:

```bash
ssh-keyscan -t ed25519,ecdsa,rsa "$(printf '%s' "$PUBLIC_SSH" | cut -d@ -f2)"
```

`ssh-keygen -F` on that host should show the same keys.

4. Three repository secrets on TunaStarlink/PlanetHack and the same three on TunaStarlink/PlanetHack-X. Settings, Secrets and variables, Actions.

| Secret | Value |
|---|---|
| `DROPLET_HOST` | the host part of `PUBLIC_SSH` |
| `DROPLET_SSH_KEY` | `~/.ssh/planethack_gha_deploy`, BEGIN and END lines included |
| `DROPLET_KNOWN_HOSTS` | the output of step 3 |

To remove access later, delete the `github-actions-deploy@planethack` line from `/root/.ssh/authorized_keys` on the droplet.

### Runners

On StarlinkAI, as tunas, register a runner on TunaStarlink/PlanetHack-X and another on TunaStarlink/PlanetHack. Both use the labels `starlinkai`, `self-hosted`, and `linux`, and both run as user services. The PlanetHack-X dev job publishes the git tree onto `~/PlanetHack-X`, leaves `.venv`, `data/`, and `.env.local` in place, and restarts `planethack-x.service`. The PlanetHack local job publishes the Studio onto `~/PlanetHack` and restarts `tuna-starlink.service`. That restart is safe only while `SCHEDULE_ENABLED` is `false`.
