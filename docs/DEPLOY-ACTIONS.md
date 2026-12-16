# Auto-deploy the public site from main

A push to `main` runs `.github/workflows/deploy-public.yml`. It builds the
public television (`public/`, pnpm) on a GitHub runner and runs
`scripts/ci-deploy-public.sh`, which copies `dist/assets/` and then
`dist/index.html` to `/root/planethack/site/` on the droplet over SSH.
It can also be run by hand from the Actions tab (Run workflow).

## What it does not touch

- `feed.json` and `media/`. The studio pushes plates with
  `scripts/sync-public-site.sh feed|plate`, and that stays as it is.
- Old hashed bundles in `assets/`, so a page already open keeps working.
- The Caddyfile, `docker-compose.yml` and `.env`. The script compares the
  droplet's Caddyfile and compose file with `deploy/public/` and logs a
  warning when they differ, but never writes them. The droplet's Caddyfile
  will also hold the PlanetHack-X `/x` route, which is not in this repo.
  Caddy changes stay a manual step, with a backup copy first.

`scripts/push-public.sh` still works for a full manual push, but it uses
`rsync --delete` on `site/`, which removes `feed.json` and `media/` unless
they were exported locally first.

Until the three secrets below exist, the workflow builds and then stops
with a notice. Nothing is deployed.

## One-time setup

Do this on StarlinkAI, which can reach the droplet over SSH.

1. Make a deploy key with no passphrase, used only by GitHub Actions:

   ```bash
   ssh-keygen -t ed25519 -N "" -C "github-actions-deploy@planethack" -f ~/.ssh/planethack_gha_deploy
   ```

2. Let that key log in to the droplet as root. Use the SSH login you
   already use for the droplet:

   ```bash
   ssh $PUBLIC_SSH 'mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys' < ~/.ssh/planethack_gha_deploy.pub
   ssh -i ~/.ssh/planethack_gha_deploy -o IdentitiesOnly=yes $PUBLIC_SSH 'echo deploy key works'
   ```

3. Get the droplet's host key, so the runner only talks to the real droplet:

   ```bash
   ssh-keyscan -t ed25519,ecdsa,rsa <droplet host> 2>/dev/null
   ```

   If StarlinkAI has connected to the droplet before, `ssh-keygen -F <droplet host>`
   shows the key it already trusts. The two should match.

4. In GitHub, open TunaStarlink/PlanetHack, Settings, Secrets and variables,
   Actions, New repository secret. Add three secrets:

   | Secret | Value |
   |---|---|
   | `DROPLET_HOST` | the droplet IP or hostname (the host part of `PUBLIC_SSH`) |
   | `DROPLET_SSH_KEY` | the whole contents of `~/.ssh/planethack_gha_deploy`, including the BEGIN and END lines |
   | `DROPLET_KNOWN_HOSTS` | the output of step 3 |

   `cat ~/.ssh/planethack_gha_deploy` prints the private key for copying.
   Do not paste it anywhere else.

5. The same key and the same three secret names go on
   TunaStarlink/PlanetHack-X (see that repo's `docs/DEPLOY-ACTIONS.md`).

6. After the branch is merged to main, check the run under the Actions tab.
   To redeploy without a commit, use Run workflow on `main`.

## Rollback

Re-run the workflow of an earlier commit from the Actions tab, or revert
the commit on main. The studio can also push the UI with
`scripts/sync-public-site.sh ui`.

## Removing access

Delete the `github-actions-deploy@planethack` line from
`/root/.ssh/authorized_keys` on the droplet, and delete
`~/.ssh/planethack_gha_deploy*` on StarlinkAI.
