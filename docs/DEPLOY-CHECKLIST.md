# Cloud deployment checklist for the owner

Use this checklist only after choosing and approving a dedicated Cloud host.
Allow an hour for the console sequence once DNS, certificates, runtime
packages, and the release artifacts are ready.

- [ ] Acquire the host and domain. Provision DNS and TLS manually and verify
  the target has no Staff credentials, registry, or routes to Toshost networks.
- [ ] Obtain official paid model API accounts. Enter keys through the platform
  admin UI after bootstrap. A Brave key is optional preparation. Leave web
  search and page reading off while intended-host egress verification is pending.
- [ ] Follow the numbered [Cloud runbook](../deploy/cloud/README.md#prepare).
  Build the release, generate keys, provision state, bootstrap the admin, and
  validate the proxy before opening traffic. Do not install the fetch firewall
  on the API host.
- [ ] Run `sh deploy/cloud/smoke.sh`. Over TLS, verify sign-in, secure cookies,
  anonymous API rejection, and streaming with an authorized test account.
  Confirm that app listeners bind to loopback.
- [ ] Run the backup and restore drill in the runbook. Protect both copies and
  verify audit continuity before accepting customer data.
- [ ] Before a customer launch, verify isolated gVisor execution and uploads
  on the intended runner, plus independent server-tool egress and the Cloud
  launch checklist in the service plan. Keep unverified capabilities disabled.
- [ ] Confirm supported providers, plans, pricing, and disclosures. Signup,
  email verification and WHMCS linking require separate owner approval.

## Controlled staging dry run

**Staging server only. Never run these commands on the live Toshost host.**

Use a separate, approved Ubuntu staging host and the
[Cloud runbook](../deploy/cloud/README.md#prepare). The production P2 installer
targets `tai.tos.llc` and checks the live Toshost vhost. Use the staging console
and keep customer traffic closed throughout.

1. **Prepare staging.** Provision staging-only DNS and TLS. Verify adequate
   memory and disk headroom, confirm ports 3090 and 8090 are unused and private,
   and verify the host has no Staff credentials, agent socket, registry, or
   routes to Toshost networks. Use synthetic data and fresh staging keys. Keep
   paid providers, web tools, live connectors, Cloud SSH, repository imports,
   and Cloud sandbox execution disabled. Leave the fetch worker uninstalled.
2. **Install the reviewed release.** Follow steps 1–4 of the Cloud runbook.
   Build at the final release path, create the service users, provision state,
   generate staging keys, and bootstrap a staging admin interactively. Start
   both units only after installing the staging drop-in and passing preflight.
   Follow the provisioning steps in the runbook but defer its service start.
   Keep an independent outbound deny in place throughout the drill, including
   for the browser test environment. Check that the kernel and systemd enforce
   the loopback-only policy. Verify both service users lack access to alternate
   Docker or runner sockets, including via supplementary groups. Use a clean
   browser profile and configure no remote model or mail service.

   ```sh
   cd /opt/tosai/current
   for unit in tosai-api.service tosai-web.service; do
     sudo install -d "/etc/systemd/system/$unit.d"
     sudo install -m 0644 deploy/cloud/staging/90-offline.conf \
       "/etc/systemd/system/$unit.d/90-offline.conf"
   done
   sudo systemctl daemon-reload
   sudo python3 deploy/cloud/staging.py check
   sudo systemctl enable --now tosai-api.service tosai-web.service
   sh deploy/cloud/smoke.sh
   sudo python3 deploy/cloud/staging.py check
   ```

3. **Verify HTTPS and authorization.** Set the staging hostname and certificate
   paths in the Nginx template. Run `sudo nginx -t` before
   `sudo systemctl reload nginx`. Through the staging URL, verify anonymous
   `/api/me` returns 401, sign-in works, the session cookie is `Secure`,
   `HttpOnly`, and `SameSite=Strict`, and an authenticated write without
   `X-TosAI: 1` is rejected.
4. **Exercise the browser paths.** Open Settings and Platform admin →
   Connectors, confirm the model picker loads, and inspect the API journal for
   SQLite lock or duplicate-column errors. With a staging-only simulated model,
   disconnect and reconnect an SSE stream and verify it resumes without missing
   or duplicated events. If a simulated model is unavailable, record SSE
   generation and resume as unverified and keep paid providers off.
5. **Rehearse restore and rollback.** Before upgrading, record the prior
   release path and stop all SQLite writers. From the known-good release,
   back up state and keys to separate restricted, encrypted storage. Replace
   `RELEASE` with the prior revision and use a fresh restore directory.

   ```sh
   cd /opt/tosai/current
   sudo systemctl stop tosai-api.service
   sudo python3 deploy/cloud/backup.py backup /secure-state/RELEASE.tar.gz \
     /secure-keys/RELEASE.tar.gz /var/lib/tosai /etc/tosai/cloud.conf \
     --manifest /secure-keys/RELEASE.json --release /opt/tosai/releases/RELEASE
   sudo python3 deploy/cloud/backup.py restore /secure-state/RELEASE.tar.gz \
     /secure-keys/RELEASE.tar.gz /secure-state/restore-drill-RELEASE \
     --manifest /secure-keys/RELEASE.json --release /opt/tosai/releases/RELEASE
   sudo systemctl start tosai-api.service
   ```

   Verify SQLite integrity, organization audit chains, and decryption of
   synthetic records in the isolated restore drill. On a first install, use
   the verified initial release as the baseline and take its paired backup
   before testing a candidate. Keep the staging units and proxy configuration
   fixed across the drill. Stop other writers and review candidate writes
   before rolling back. From the candidate checkout, run:

   ```sh
   cd /opt/tosai/current
   sudo python3 deploy/cloud/staging.py rollback /opt/tosai/releases/RELEASE \
     /secure-state/RELEASE.tar.gz /secure-keys/RELEASE.tar.gz /secure-keys/RELEASE.json
   cd /opt/tosai/current
   sudo python3 deploy/cloud/staging.py check
   ```

   Keep the manifest with the restricted key archive. It binds both archive
   hashes to the canonical release path. Keep each release directory immutable
   and retain the original manifest on trusted storage.

   Rollback stages and validates the paired backup, stops both services,
   preserves candidate state and configuration at the printed paths, switches
   state, keys, and the release link, then runs the loopback smoke test and
   checks the restored configuration again. On failure, rollback attempts to
   stop both services and checks that each is inactive. If it reports that
   shutdown could not be verified, confirm both units are inactive at the
   console. Keep traffic closed and inspect the preserved files before retrying. Repeat
   the HTTPS sign-in and write-protection checks against the restored release.

6. **Record the result.** Capture the tested revision, service status, peak
   memory, smoke and SSE results, and restore and rollback outcomes. Keep
   customer traffic closed and live integrations disabled. Intended-host
   egress and gVisor verification remain separate gates.

### Staging console commands

Use the sequence below for the full two-release drill. Complete steps 1–4 of
the Cloud runbook first, deferring service start. Use two reviewed releases
built at their final paths from pre-staged dependencies. Keep independent
outbound blocking in place and all live features off throughout. Leave the
fetch worker uninstalled. Keep customer traffic closed.

#### Start the baseline and verify HTTPS

Replace the release placeholders and staging hostname. The state and key
destinations must already exist on separate, restricted encrypted storage.
Run these blocks in the same Bash session.

```bash
set -euo pipefail
umask 077

BASE=/opt/tosai/releases/BASELINE_RELEASE
CANDIDATE=/opt/tosai/releases/CANDIDATE_RELEASE
STAGING_HOST=staging.example.invalid
TAG="$(date -u +%Y%m%dT%H%M%SZ)"
STATE_ARCHIVE="/secure-state/$TAG.tar.gz"
KEY_ARCHIVE="/secure-keys/$TAG.tar.gz"
MANIFEST="/secure-keys/$TAG.json"
RESTORE="/secure-state/restore-drill-$TAG"

test "$(readlink -f /opt/tosai/current)" = "$BASE"
test "$BASE" != "$CANDIDATE"
test -x "$CANDIDATE/.venv/bin/tosai"

cd /opt/tosai/current
for unit in tosai-api.service tosai-web.service; do
  sudo install -d "/etc/systemd/system/$unit.d"
  sudo install -m 0644 deploy/cloud/staging/90-offline.conf \
    "/etc/systemd/system/$unit.d/90-offline.conf"
done

sudo systemctl daemon-reload
sudo python3 deploy/cloud/staging.py check
sudo systemctl start tosai-api.service tosai-web.service
sh deploy/cloud/smoke.sh
sudo python3 deploy/cloud/staging.py check
```

With the staging nginx block and certificate already provisioned, verify HTTPS
on loopback. For a private staging CA, add `--cacert /path/to/staging-ca.pem`.

```bash
sudo nginx -t
sudo systemctl reload nginx
test "$(curl --noproxy '*' --max-time 10 \
  --resolve "$STAGING_HOST:443:127.0.0.1" \
  -sS -o /dev/null -w '%{http_code}' "https://$STAGING_HOST/api/me")" = 401
```

Sign in interactively with a clean browser profile. Confirm that `tosai_sid`
is `Secure`, `HttpOnly`, and `SameSite=Strict`. Run this in the signed-in
browser console and expect 403 with the session still active.

```js
(await fetch("/api/auth/logout", { method: "POST" })).status
```

Open Settings and Platform admin → Connectors, and confirm the model picker
loads. Upload a synthetic text attachment to seed the decryption and audit
checks. If a loopback simulated model is available, verify SSE reconnect
resumes without gaps or duplicates. Otherwise record SSE as unverified.

#### Back up, restore, decrypt, and verify audit chains

Stop both services and any other SQLite writers. Use a fresh restore target.

```bash
cd "$BASE"
sudo systemctl stop tosai-web.service tosai-api.service

sudo python3 deploy/cloud/backup.py backup \
  "$STATE_ARCHIVE" "$KEY_ARCHIVE" /var/lib/tosai /etc/tosai/cloud.conf \
  --manifest "$MANIFEST" --release "$BASE"

sudo python3 deploy/cloud/backup.py restore \
  "$STATE_ARCHIVE" "$KEY_ARCHIVE" "$RESTORE" \
  --manifest "$MANIFEST" --release "$BASE"
```

Run the verification against the isolated restore. It prints counts only.

```bash
sudo env -i "$BASE/.venv/bin/python" -I - "$RESTORE" <<'PYTHON'
import hashlib
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from tosai.core import audit
from tosai.orchestrator.attachment_store import cipher

root = Path(sys.argv[1])
os.environ["TOSAI_DATA_DIR"] = str(root / "state")

try:
    config = (root / "secrets/cloud.conf").read_text(encoding="ascii")
    keys = [
        line.partition("=")[2] for line in config.splitlines()
        if line.startswith("TOSAI_ATTACHMENT_MASTER_KEY=")
    ]
    if len(keys) != 1:
        raise ValueError
    os.environ["TOSAI_ATTACHMENT_MASTER_KEY"] = keys[0]
    decrypt = cipher().decrypt

    database = (root / "state/tosai.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(database, uri=True)) as con:
        if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError
        org_ids = [org for org, in con.execute("SELECT id FROM orgs")]
        attachments = con.execute("""
            SELECT a.sha256, b.content, b.extracted
            FROM chat_attachments AS a
            LEFT JOIN chat_attachment_blobs AS b ON b.id = a.id
        """)
        checked = 0
        for expected, content, extracted in attachments:
            if hashlib.sha256(decrypt(content)).hexdigest() != expected:
                raise ValueError
            if extracted is not None:
                decrypt(extracted)
            checked += 1

    records = 0
    for org_id in org_ids:
        ok, count, _ = audit.verify(org_id=org_id)
        if not ok:
            raise ValueError
        records += count
    if not (checked and records):
        raise ValueError
except Exception:
    sys.exit("Restore verification failed. Keep traffic closed.")

print(f"SQLite integrity OK. Decrypted {checked} attachments. "
      f"Verified {records} audit records across {len(org_ids)} organizations.")
PYTHON
```

#### Start the candidate and rehearse a failed rollback

Keep the units, staging drop-ins, and nginx block fixed across the drill.

```bash
sudo ln -s "$CANDIDATE" "/opt/tosai/.current-$TAG"
sudo mv -Tf "/opt/tosai/.current-$TAG" /opt/tosai/current

cd /opt/tosai/current
sudo python3 deploy/cloud/staging.py check
sudo systemctl start tosai-api.service tosai-web.service
sh deploy/cloud/smoke.sh
sudo python3 deploy/cloud/staging.py check
```

The temporary systemd condition skips web startup so the rollback smoke check
fails. The block verifies the release switch, the failed web startup
condition, and the absence of both services and listeners. The exit trap
removes the temporary condition.

```bash
(
  set -euo pipefail
  DROPIN=/run/systemd/system/tosai-web.service.d/99-staging-rollback-drill.conf
  MISSING="/run/tosai-rollback-drill-$TAG"
  sudo test ! -e "$DROPIN"
  sudo test ! -e "$MISSING"
  sudo install -d "$(dirname "$DROPIN")"
  trap 'sudo rm -f "$DROPIN"; sudo systemctl daemon-reload' EXIT

  printf '[Unit]\nConditionPathExists=%s\n' "$MISSING" |
    sudo tee "$DROPIN" >/dev/null
  sudo systemctl daemon-reload
  sudo python3 "$CANDIDATE/deploy/cloud/staging.py" check

  if sudo python3 "$CANDIDATE/deploy/cloud/staging.py" rollback \
      "$BASE" "$STATE_ARCHIVE" "$KEY_ARCHIVE" "$MANIFEST"; then
    echo "Unexpected success in the failed rollback drill." >&2
    exit 1
  fi

  test "$(readlink -f /opt/tosai/current)" = "$BASE"
  condition="$(systemctl show -p ConditionResult --value tosai-web.service)"
  test "$condition" = no
  for unit in tosai-api.service tosai-web.service; do
    test "$(systemctl show -p ActiveState --value "$unit")" = inactive
  done
  listeners="$(sudo ss -H -ltn '( sport = :8090 or sport = :3090 )')"
  test -z "$listeners"
  echo "Expected rollback failure confirmed. Both services and listeners are stopped."
)
```

If an assertion fails, keep traffic closed. Inspect unit states and the
preserved candidate state and configuration paths before retrying.

#### Rerun rollback and verify recovery

```bash
cd "$BASE"
sudo python3 deploy/cloud/staging.py rollback \
  "$BASE" "$STATE_ARCHIVE" "$KEY_ARCHIVE" "$MANIFEST"

cd /opt/tosai/current
test "$(readlink -f /opt/tosai/current)" = "$BASE"
sudo python3 deploy/cloud/staging.py check
sh deploy/cloud/smoke.sh
sudo systemctl show tosai-api.service tosai-web.service \
  -p ActiveState -p MemoryPeak
```

Repeat HTTPS sign-in and write protection. Download the synthetic attachment
and compare it with the original. Verify the owning organization's audit
chain and JSON export. Check the API journal for SQLite lock and
duplicate-column errors. Record both release paths, smoke and SSE results,
peak memory, and the restore and rollback outcomes. Keep customer traffic
closed and all live integrations off.
