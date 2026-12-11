# Production promotion

The `promote-production` action in **Deploy Azure production** builds and tests
one image on `main`, pushes it to GHCR, and deploys that immutable digest
directly to the hosted demo. There is no staging deployment or staging smoke
step. The production job uses the existing `staging` GitHub environment,
VM run-command path, and pinned Azure login action. It does not provision Azure
resources or alter budget settings.

## GitHub preconditions

The promotion uses the existing `staging` GitHub environment and its OIDC
secrets and VM variables:

- `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`
- `AZURE_RESOURCE_GROUP`, `AZURE_VM_NAME`, `AZURE_LOCATION`

Choose the explicit `promote-production` action on `main` to initiate
promotion. Before starting it, confirm the `backup_verified` input only after current off-VM
backups exist for all hosted data and private recovery files. This workflow
does not create an off-VM destination or send backup contents to Actions.
The build runs the Python, terminal, and frontend contract tests before
publishing; the production job uses the resulting `@sha256:` digest. The
repository's `GITHUB_TOKEN` needs package read access to pull the image.

## VM preconditions

The existing hosted-demo VM must be running, have Docker Compose and Azure VM
run-command access, and have the hosted demo initialized at
`/opt/diario-hosted-demo/app`. Keep `/etc/diario-hosted-demo.env` root-owned
with mode `0600`, and preserve its existing `DIARY_HOSTED_DEMO=1` settings.
The Compose deployment uses the existing `diario_hosted_demo_auth` volume and
`/srv/diario-hosted-demo/privacy` bind mount. The workflow leaves both in
place, and leaves the privacy vault and its keys untouched. It installs the
workflow's Compose file on the VM only after backing up the previous file;
automatic rollback restores that file and the prior privacy service sources if the candidate fails.

The promotion installs the privacy server and CLI from the published image and restarts the existing service. The privacy bootstrap creates
`/srv/diario-hosted-demo/vault/registration.token` as a privacy-service-owned file
with mode `0600`. Compose mounts only that file read-only at
`/app/data/privacy/registration.token`, the app's runtime path. The surrounding
vault directory remains private to the host service. `hosted-demo-up.sh`
checks the token ownership, permissions, and mount before starting the app.

## Promotion behavior

Before switching Compose or images, the VM creates consistent SQLite backups
of auth, analytics, literature, and vault databases with the existing image's Python
SQLite runtime. It runs `PRAGMA integrity_check` on each backup and copies
each into a temporary database for a restore check. Backups and the prior
Compose file are stored under `/srv/diario-hosted-demo/backups`; data files
are mode `0600` and the directory is mode `0700`. The workflow does not delete
older backups. These on-VM backups do not protect against VM or disk loss.
The `backup_verified` precondition also requires off-VM copies of the auth,
analytics, literature, and vault databases, `/srv/diario-hosted-demo/vault/vault.key`,
`/srv/diario-hosted-demo/vault/identity.token`, and
`/etc/diario-hosted-demo.env` using the organization's existing protected
backup procedure. The VM has no configured off-VM storage destination, and
the workflow creates no storage account or other service.

The candidate must be an `@sha256:` image reference. After starting it, the
VM checks that the running container image ID matches the pulled digest and
that `/api/health` responds on loopback port `3001`. If a check fails,
Compose is restarted with the prior image from the private config and health
is checked again. On success, only `DIARY_IMAGE` is updated in the private
config so a later VM restart uses the promoted digest. The last known-good
digest is then atomically written to
`/srv/diario-hosted-demo/rollback-image`; failed promotions do not replace it.
The image retention helper is transferred as a base64 parameter and staged as
a temporary executable before the pull. While holding the same production
flock, promotion runs retention with `--apply --candidate <digest>
--already-locked --require-space` before pulling. It removes unused hosted
GHCR images, preserves the configured and recorded rollback images and all
container-referenced images, and requires 8 GiB free on Docker's data
filesystem. Pull errors are reported by category without printing registry
output that could contain sensitive details. The Cloudflare tunnel container
is not restarted.

## Daily image retention

Promotion installs the reviewed helper at
`/usr/local/sbin/diario-image-retention` after a healthy deployment. The
systemd units are deliberately installed and enabled separately. Before
enabling the timer, run the helper in its default dry-run mode and review its
image list. The scheduled service applies cleanup and acquires the same
production flock as promotion, so it cannot race a deploy.

On the VM, review a dry-run, then install and start the daily cleanup timer:

```bash
cd /opt/diario-hosted-demo/app
/usr/local/sbin/diario-image-retention
install -o root -g root -m 0644 deploy/diario-image-retention.service /etc/systemd/system/
install -o root -g root -m 0644 deploy/diario-image-retention.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now diario-image-retention.timer
systemctl list-timers diario-image-retention.timer
```

Review each run with `journalctl -u diario-image-retention.service`. The
service removes images only after the dry-run has been reviewed. The helper
acquires the production lock for manual runs as well.

This backup is on the same VM disk as the database. Copy verified backups to
the organization's protected backup destination as a separate operational
step if recovery from VM or disk loss is required.

## Access and patient assignment

After a successful promotion, add one approved lab inbox to the existing
Cloudflare Access application's exact-email allow policy. Use the lab inbox
that already exists; this procedure does not create an external account.
Cloudflare Access remains the outer deny-by-default gate.

Then open **Gestão de pacientes** in the hosted app and link that same email
to the intended synthetic patient with the appropriate role. The app stores
and applies live patient assignments and revocations in its existing auth
SQLite database. To revoke access, remove the patient assignment in the app
and remove the email from the Cloudflare Access allow policy. Never enter a
real patient identity or diary in the lab deployment.

## Current read-only baseline

The latest read-only VM probe observed 10 synthetic diaries per patient, zero
analyses per patient, and 6 GiB free disk. The Qwen tunnel endpoint was
unreachable during that probe. The app does not fall back to automatic cloud
inference when the tunnel is unavailable, so this state does not trigger
cloud inference or additional spend.
