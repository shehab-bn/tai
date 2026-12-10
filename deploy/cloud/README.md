# Fresh Ubuntu Cloud release

This is an operator runbook for an approved target. Run all commands at the
target console. Use a dedicated Cloud host with no Staff files, keys, agent
socket, registry, or routes to Toshost internal networks. Keep web fetch,
Cloud SSH, repository imports, and the Docker socket disabled for initial smoke
checks. A smoke check alone does not authorize customer launch.

## Prepare

1. Provision Ubuntu, a hostname, DNS, and certificates. Allow inbound TCP 443.
   Keep 3090 and 8090 private. Install Nginx, Python 3.12 or later, uv, and
   Node.js 20.9 or later with npm. The web unit expects Node at `/usr/bin/node`.
2. Create distinct system users `tosai-api` and `tosai-web` with no login shell.
   Place a verified release checkout at its **final** path, such as
   `/opt/tosai/releases/RELEASE`. As the unprivileged builder, run
   `sh deploy/cloud/build-release.sh` there. This step can retrieve locked build
   dependencies. Make the completed release root-owned and service-readable,
   then point `/opt/tosai/current` at it. Do not move the built virtualenv.
3. Create `/etc/tosai` owned by root with mode 0700. On a new installation run
   `sudo python3 deploy/cloud/generate-keys.py /etc/tosai/cloud.conf`.
   Review [the environment reference](../../.env.example). Preserve existing
   keys across upgrades and restores. Sessions use random tokens with hashes
   in SQLite and require no persistent signing secret. Never copy a Staff
   environment file to Cloud.
4. Copy the two Cloud units to `/etc/systemd/system/`. Provision
   `/var/lib/tosai` owned by `tosai-api:tosai-api`, mode 0700.
   Open the bootstrap command interactively so the password stays off argv
   and out of shell history.

   ```sh
   cd /opt/tosai/current
   sudo -u tosai-api env -u SSH_AUTH_SOCK TOSAI_MODE=cloud TOSAI_DATA_DIR=/var/lib/tosai \
     .venv/bin/tosai user add ADMIN_EMAIL --role admin --name 'Platform owner'
   sudo -u tosai-api env -u SSH_AUTH_SOCK TOSAI_MODE=cloud TOSAI_DATA_DIR=/var/lib/tosai \
     .venv/bin/tosai user platform-admin ADMIN_EMAIL
   sudo systemctl daemon-reload
   sudo systemctl enable --now tosai-api.service tosai-web.service
   sh deploy/cloud/smoke.sh
   ```

5. Install [the Nginx template](../nginx.conf.example) with the approved
   hostname and certificate paths. Run `sudo nginx -t` before reloading Nginx.
   Check secure cookie flags, the unauthenticated API result, and authenticated
   SSE streaming. Validate the upload-size ceiling against the plans you sell.
   Use the journal for unit logs and enforce disk and retention budgets with
   journald's `SystemMaxUse` and `MaxRetentionSec`. Review proxy access logs
   for sensitive URL parameters before enabling export or forwarding of logs.
6. The [web fetch units](../web-fetch/README.md) are for a **separate** dedicated
   boundary. Never install their host firewall on the API host. Keep the fetch
   socket off pending intended-host egress evidence and chat wiring approval.

For a controlled staging drill, use the executable rollback and offline
preflight in the [staging checklist](../../docs/DEPLOY-CHECKLIST.md#controlled-staging-dry-run).
The staging drop-in is for a dedicated offline rehearsal.

## Backup, upgrade, and rollback

Stop all writers before copying state. The backup holds the API state lock for
the entire copy and refuses while the API is active. Store the state archive
and the Cloud environment key archive in separately controlled encrypted
storage. Both archives require restricted access and an off-host copy. Back up
TLS keys via the certificate system and preserve proxy and runner configuration.

```sh
sudo systemctl stop tosai-api
sudo python3 deploy/cloud/backup.py backup /secure-state/RELEASE.tar.gz \
  /secure-keys/RELEASE.tar.gz /var/lib/tosai /etc/tosai/cloud.conf
sudo python3 deploy/cloud/backup.py restore /secure-state/RELEASE.tar.gz \
  /secure-keys/RELEASE.tar.gz /secure-state/restore-drill
sudo systemctl start tosai-api
```

Restore only trusted archives. A restore stages files in a new directory and
never replaces the running state. Validate SQLite integrity and verify the
org audit chains on a protected restore drill. Confirm the restored key file
decrypts sample records without logging keys or payloads.

Before upgrading, build the new release, stop writers, and take a backup.
Move the `current` symlink to the verified release, start both units, and run
the smoke check. For rollback after a schema change, stop writers and restore
the paired state and keys from the pre-upgrade backup. Preserve the failed
release state for diagnosis. Review data written since the backup before
accepting that rollback, and keep traffic closed until verification passes.

The Cloud API unit permits HTTPS provider destinations on public addresses and
blocks private and link-local ranges. Use a loopback DNS stub or an approved
public resolver. The web unit has loopback-only IP access and a 512 MiB memory
cap. Verify that the target kernel and systemd support IP filtering and that the
configured provider and resolver work under the loaded units during staging.
