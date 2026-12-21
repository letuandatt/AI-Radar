# Isolated recovery

The operator and repository owner record the incident, trusted source and time
in UTC. Isolate ingress and all delivery. Freeze the app, proxy, scheduler,
cron, workers and manual CLI writers. Preserve the incident DB, WAL, SHM,
vectors and last working release together without opening them for writes.
Use a separate Linux recovery host, private app volume and fresh Qdrant
1.19.1 instance. Never point recovery DNS at a shared production cluster.

1. Retrieve a verified encrypted copy and the independently protected receipt
   from the deployment inventory. Check the ciphertext hash against both.
   Decrypt locally under umask 077, without network download by the restore
   tool. Compare the tar SHA-256 against archive_sha256 in the trusted receipt.
   Never trust a checksum from the archive alone. Keep the receipt inventory
   outside the machine as part of disaster recovery. For older archives,
   obtain equivalent independent evidence before attempting a restore.
2. Set RADAR_RESTORE_ROOT to a new private absolute directory (0700) on the
   destination filesystem. Place backup.tar and control.json inside (0600).
   Supply the known source SHA, timestamp, sample IDs and approved tar hash
   from independent records. Do not import credentials from an archive.

```json
{
  "archive": "backup.tar",
  "sha256": "<approved archive digest>",
  "release_sha": "<source revision>",
  "created": "<exact backup UTC timestamp>",
  "sample_ids": ["<published UUID>", "<internal UUID>"]
}
```

3. In the isolated one-shot app environment run the read-only check first.
   The [entrypoint](../../docker/entrypoint.sh) has no restore subcommand.
   Use an isolated Python environment with the release requirements, or override
   the entrypoint with Python and mount the private workspace at the exact
   absolute path visible to the process. Keep the target outside live volumes.

```bash
python -m scripts.restore --manifest "$RADAR_RESTORE_ROOT/control.json" --target "$RADAR_RESTORE_ROOT/recovered" --dry-run
```

4. Verify free space, rollback copy, absence of writers, private TLS, new
   Qdrant key and disabled schedules, registration, callbacks and sends.
   Set RADAR_ISOLATED=yes and RADAR_WRITERS_STOPPED=yes only after checking
   these manually. Run the same command with --yes instead of --dry-run.
   Host-only --stop-app additionally stops Compose app and proxy, and needs
   the trusted checkout and Docker access. It cannot stop outside writers.
   The CLI checks SQLite, schema, foreign keys, counts and IDs, runs
   manage_accounts invalidate-restored on that exact DB, and checks the
   session epoch, sessions and account challenges. It refuses an existing
   destination or collection. It uploads the checked snapshot using snapshot
   priority. Optional URL recovery requires the same dedicated HTTPS URL in
   approved_snapshot_url and RADAR_RESTORE_SNAPSHOT_URL, plus the matching
   file digest. Restrict server egress to the approved host.
5. Any failure leaves the host isolated. A partial remote collection may
   exist. Inspect and retry on another clean instance. Never start from
   partially restored data. On success review recovered/knowledge, state,
   metrics and empty search directory, then provision the fresh app volume
   under UID 10001 while stopped. Point SQLITE_PATH to the restored DB.
   Rotate CSRF and exposed keys. Never merge stale journal files.
6. Verify the owner's identity out of band if access is lost. In a private
   terminal run python -m scripts.manage_accounts recover-admin --admin-id
   ADMIN_UUID against the restored DB only. No automatic user promotion.
   Reconcile changed passwords, locked accounts, roles, feedback owners,
   consent, unsubscribe, bounce, suppression, receipts and missed jobs since
   capture before enabling affected features. Keep delivery off if uncertain.
7. Rebuild BM25 at first isolated startup. Recheck article and vector IDs,
   counts, fresh login, old sessions and codes, two reader profiles, hybrid
   results and admin access. Repeat the [deployment checks](../Deployment.md#validation-from-the-private-edge),
   [production checks](ProductionChecklist.md) and [candidate verification](Runbook.md#candidate-verification). Traffic and delivery require separate decisions.

## Retention

The offline backup takes the deployment lock. Protect seven latest daily
and four latest ISO-week recovery points. The same file can cover both.
Only rotate encrypted files whose local inventory receipt and off-host
checksum still match. Preserve damaged, missing-proof and legacy copies for
manual review. Never rotate the independent recovery workspace. Check
audit_retention_backlog daily. Each audit insertion deletes at most 100 rows
older than 90 days. On quiet systems review overdue records and schedule
owner-approved maintenance with a fresh backup. Assess expired records in
restored copies before reopening. Record deletion, exceptions and owner.
