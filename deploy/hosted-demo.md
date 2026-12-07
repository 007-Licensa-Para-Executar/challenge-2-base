# Hosted demo on a small VM

This is a separately opted-in, synthetic-data deployment. Existing staging
continues to use `azure-staging-deploy.sh` and its own container and volume.
Do not point this deployment at a staging or production database.

## DNS and invitation

1. Add `psych.software` to Cloudflare. Compare the imported DNS records with
   Name.com. Preserve any existing mail and verification records before
   replacing the authoritative nameservers at Name.com with the pair
   assigned by Cloudflare.
2. In Cloudflare Zero Trust, enable One-time PIN and create a self-hosted
   Access application covering the whole `psych.software` hostname. Use
   one exact-email Allow policy for the initial reviewer. Record the team
   domain and application audience in the private VM config.
3. Create the named tunnel. Route only `psych.software` to
   `http://127.0.0.1:3001` and enable Protect with Access. Save its
   connector token directly in the private VM config.
4. Verify HTTPS and the sign-in challenge from a private browser window.
   Test the invited identity and an unassigned patient before adding a
   reviewer to both allowlists.

## Private VM configuration

Use a VM with Docker Compose, Python 3.12, the project virtual environment,
and the documented Portuguese Presidio model already installed locally. Keep
the app bound to `127.0.0.1:3001`, the privacy service on
`127.0.0.1:8001`, and allow only SSH in the VM firewall. The Cloudflare
Tunnel container shares the host network and forwards only the configured
public hostname to `http://127.0.0.1:3001`; enable Cloudflare Access for that
hostname and require an explicit email allowlist with one-time PIN. Configure the Access policy before adding the tunnel DNS route.

Create `/etc/diario-hosted-demo.env` on the VM, owned by root, mode `0600`.
Never put its values in Git, image build args, shell history, or CI logs:

```sh
sudo install -o root -g root -m 0600 /dev/null /etc/diario-hosted-demo.env
sudoedit /etc/diario-hosted-demo.env
```

Set these values in that file, substituting secrets generated on the VM or
Cloudflare dashboard:

```sh
DIARY_HOSTED_DEMO=1
DIARY_IMAGE=ghcr.io/ORG/IMAGE@sha256:IMMUTABLE_DIGEST
DIARY_HOSTED_ACCESS_USERS='{"clinician@example.test":{"role":"professional","patientIds":["patient_ana","patient_bruno"]},"patient@example.test":{"role":"patient","patientIds":["patient_ana"]}}'
CF_ACCESS_TEAM_DOMAIN=TEAM.cloudflareaccess.com
CF_ACCESS_AUD=ACCESS_APPLICATION_AUD
CLOUDFLARE_TUNNEL_TOKEN=TOKEN_FROM_CLOUDFLARE
```

The user allowlist must contain only intended demo accounts and synthetic
patient IDs. Do not add real patient identifiers. The script refuses to run
without this named config, `DIARY_HOSTED_DEMO=1`, all required settings, mode
`0600`, and an initialized privacy directory. Cloudflare Access must enforce
identity before traffic reaches the tunnel; app-level allowlisting is an
additional check.

## Privacy service and isolated persistence

Use a dedicated directory at `/srv/diario-hosted-demo` on the existing encrypted OS disk.
Create separate directories for the privacy vault and its generated keys,
owned by the service account and mode `0700`. Initialize a fresh privacy
directory with `uv run python -m privacy --directory /srv/diario-hosted-demo/vault init`.
This generates unique analysis, identity, and vault keys; keep them only on
that VM and back them up encrypted. Do not copy any staging database or keys.

Start the privacy API as a supervised host service, using the privacy extra
and installed Portuguese detector model, bound only to `127.0.0.1:8001`:

```sh
uv sync --extra privacy
uv run python -m privacy --directory /srv/diario-hosted-demo/vault \
  --port 8001 serve --model-path /srv/diario-hosted-demo/models/pt_core_news_lg
```

Confirm both API and app health locally before starting the tunnel. Persist
the app's auth SQLite in the dedicated Docker volume
`diario_hosted_demo_auth`; it is separate from `diario_staging_sqlite`.
Register only the synthetic demo identities in the new vault with
`uv run python -m privacy --directory /srv/diario-hosted-demo/vault register-demo`.
Expose only the analysis credential and the demo aliases to the app. Keep
the identity credential, vault key and encrypted originals in the vault
directory. Initialize the app directory and copy the two required files:

```sh
install -d -m 0700 /srv/diario-hosted-demo/privacy
for file in analysis.token demo-patients.json; do
  install -m 0600 "/srv/diario-hosted-demo/vault/$file" "/srv/diario-hosted-demo/privacy/$file"
done
```

Seed the protected analytics database from the repository root on the host:

```sh
uv run --no-sync python -m agents.copilot seed --privacy --synthetic --classify \
  --privacy-dir /srv/diario-hosted-demo/privacy
```

Initialize the literature index in the hosted directory. Use the approved
article ingestion procedure in [the literature guide](../docs/rag-literatura-cientifica.md)
with `/srv/diario-hosted-demo/privacy/literature.sqlite3` as its destination.
The Docker image includes the demo diary fixtures, literature sources and the
small offline Whisper model for Portuguese audio.

The app mounts the directory at `/app/data/privacy`, where the integrated
CLI expects its database and token files. The service uses its own `vault.sqlite3`, so neither auth nor identity data
is shared with staging.

## Start, check, and stop

Install this checkout on the VM, set the private config, and use an immutable
image digest that contains the hosted access verification. The separately installed host privacy service owns the detector extra. Start with `sudo deploy/hosted-demo-up.sh`. Configure the named
Cloudflare tunnel's public hostname to the loopback app URL, enforce Access,
then check from the VM:

```sh
curl -fsS http://127.0.0.1:3001/api/health
test "$(curl -sS -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:8001/v1/redact-topic)" = 401
docker compose --env-file /etc/diario-hosted-demo.env \
  -f deploy/hosted-demo-compose.yml ps
```

For Qwen, use the reverse SSH tunnel in [the staging guide](azure-staging.md).
The hosted runtime uses port 11435 for both the case pipeline and technical
support. Verify the technical question mode and diary retrieval separately.
The endpoint for technical questions does not accept diary evidence. Test
that closing the tunnel still leaves cited passages available.

Confirm port 3001 and 8001 are not listening on a public interface and that
unauthenticated requests to the public hostname are denied by Access. Stop
with `docker compose ... down`; keep the dedicated volume for restart. Back
up SQLite databases with SQLite's `.backup` command and test restoration.
Delete the dedicated volume and privacy directory only when retiring the demo.

## Update from GitHub

Run **Deploy Azure staging** manually from `main` with the test switch on.
Confirm the staging smoke, then promote the same image digest on the VM
by updating `DIARY_IMAGE` in the private config and running the startup
script. Record the previous digest so it can be restored if the hosted
smoke fails. The staging workflow only replaces the private staging
container. Test hosted updates and rollback separately before automating
promotion.

## Spend guard

Before creating resources, inspect the subscription's remaining free-tier
credits, VM quota and the selected region's current VM, disk, IPv4, bandwidth,
and tax prices in the Azure calculator. Estimate a full 12 months with the VM
running 24/7, then a separate shutdown schedule estimate. Include managed
disk and static IP charges while the VM is stopped or deallocated. Set a
monthly budget below the remaining credit and alert at 50%, 80%, and 100%;
cost alerts are delayed and do not cap spend. Prefer a small B-series VM only
after measuring memory with Next.js, Python, and the Portuguese detector
loaded together. Schedule deallocation when not needed and verify it acts on
this VM only. When sharing the staging VM, its existing budget shutdown applies to both services.
