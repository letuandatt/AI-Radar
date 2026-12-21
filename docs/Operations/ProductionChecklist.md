# Release readiness

Use a trusted checkout, a local Linux Docker daemon and the active deployment
directory. Protect the signed release manifest and keep its verification plan
in the same private directory. Use the production env file from that checkout.
The operator owns each check. Re-run after repairs and retain the filtered JSON,
revision, image digests and UTC time. Exit 0 means success in the selected mode,
1 means failure (including warnings in strict mode), 2 means invalid arguments.

Follow the [host runbook](Runbook.md) first.
Create .deploy/verification.json with mode 0600. Copy the approved revision,
application version, canonical IDs of a published and a private record, exact
vector count and required free space for backup and recovery. Supply the latest
verified encrypted backup name and its SHA-256 from the independent inventory.
For upgrades set upgrade_since to the UTC time writers were frozen. The release
file stays unchanged. The two UUIDs must differ. The expected vector count
must be at least two. The encrypted filename follows `radar-YYYYMMDDTHHMMSSffffffZ.gpg`.
Example fields below are placeholders. Replace every value with evidence
from the target environment.

```json
{
  "sha": "<40 hex characters>",
  "version": "1.0.0",
  "public_id": "<uuid>",
  "internal_id": "<uuid>",
  "points": 2,
  "reserve_bytes": 1073741824,
  "warn_bytes": 1073741824,
  "backup": {"name": "<radar timestamp>.gpg", "sha256": "<64 hex characters>"}
}
```

```bash
python -m scripts.production_check --manifest .deploy/release.json --json
python -m scripts.production_check --manifest .deploy/release.json --online --base-url "$HTTPS_ORIGIN" --strict --json
```

Offline inspects already running local containers and mounted files. No outbound
HTTP, worker startup, DB creation or migration. Uncheckpointed WAL blocks an
immutable read. Use online mode for an active WAL with existing shared memory.
Online adds authenticated vector reads and public readiness. It never sends
messages or requests inference. A first installation may use --first-install
before the first backup only. Never use it for upgrades or final sign-off.

| Check | Required evidence and repair |
|---|---|
| Configuration | Fix env mode, account origin, keys and feature flags under the [deployment policy](../../scripts/validate_deployment.py). Keep mail, callbacks and registration disabled pending separate approval. |
| Version and images | Check the release SHA, architecture, exact app and proxy images and mounted volume. Reinstall the approved pair if mismatched. |
| Storage and publication | Resolve integrity, migration, owner, visibility and vector discrepancies before accepting traffic. Allow space for staging a full copy. |
| Search and schedule | Rebuild a missing index, check the job clock and retry under strict mode. Disabled schedules are reported separately. |
| Backup | Validate the off-host mount, protected inventory and checksum. Refresh copies aged seven days or older. |
| Online | Check TLS and readiness. Run role checks separately on isolated staging. Never interpret an offline skip as online evidence. |
