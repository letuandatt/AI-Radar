# Accounts and access

Use this procedure on a native installation. For Docker use the [container
bootstrap](Deployment.md) or [private HTTPS runbook](Operations/Runbook.md)
with the matching volume. Keep the API on loopback. Never reuse an installation
key, cookie, backup or credential in a public demo.

| Starting point | Next step |
| --- | --- |
| Local Basic or no sign-in | Stay on legacy for a private operator, or migrate once using the steps below |
| New SQLite database | Initialize, bootstrap one Admin and activate even with zero feedback |
| Activated accounts from 0.8.0 | Keep accounts mode, owner, keys and storage. Follow steps 1–2 to verify the backup, then step 5. Skip initialization, bootstrap and migration |
| Static mock | Open `/login` directly with fictional input. No real sessions or privileges are created |

## Install or upgrade

1. Follow the repository setup in the [README](../README.md). Run the commands
   below from the root with the Python environment active. Confirm the absolute
   SQLITE_PATH in .env and the OS environment. Restrict the database directory,
   backups and .env files to the operator. Keep them outside Git, web assets,
   CI and shared folders.
2. Stop the API, scheduler, workers, CLI jobs and MCP processes. Record the
   installed code revision, Basic settings, counts of knowledge_objects and
   user_feedback and a list of existing suppression decisions. For a new
   installation with a missing database run `python -m scripts.manage_accounts init-repository`.
   For an upgrade run `python -m scripts.manage_accounts backup --output /private/legacy.db`
   **before bootstrap**. Substitute a private, unused path on your machine.
   The command takes a SQLite snapshot under a writer lock and checks a
   restore with integrity_check and foreign_key_check. Never use a live file copy.
3. Run the following in a private terminal. Enter the owner's email and a unique
   15–128 character password at the hidden prompts. Save the printed UUID.
   Replace OWNER_UUID below. Stop if missing or invalid is nonzero or the count
   disagrees. A new database still needs the migration with zero rows.

```bash
python -m scripts.manage_accounts bootstrap-admin
python -m scripts.manage_accounts migrate-feedback --owner-id OWNER_UUID --dry-run
python -m scripts.manage_accounts migrate-feedback --owner-id OWNER_UUID --backup /private/before-transfer.db
python -m scripts.manage_accounts backup --output /private/after-transfer.db
```

4. Require activated=True, unchanged article count, zero legacy feedback and
   the original count in account_feedback under the owner. Keep the verified
   copies separately. The transfer backup already contains identity tables.
5. In .env.web set WEB_ENABLED=true, WEB_AUTH_MODE=accounts, WEB_HOST=127.0.0.1,
   WEB_PUBLIC_ORIGIN=http://127.0.0.1:5173 and WEB_ORIGINS=["http://127.0.0.1:5173"].
   Clear both Basic fields. Generate WEB_CSRF_SECRET locally with
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Never share it.
   Allow only explicitly reviewed pairs in WEB_PUBLIC_SOURCES. Empty hides all
   sources from guests and regular readers. See the [permission matrix](API.md#danh-mục-http).
6. Run `python -m app.main` and then `npm --prefix web run dev` in a second
   terminal. The full application runs scheduled work too. Visit
   http://127.0.0.1:5173/ in a private window. Check public stories as a guest,
   /login and /admin/accounts as the owner, and /settings with a verified test
   reader when available. Check that the reader cannot access Admin. End that
   session, restart the API and verify sign-in and feedback ownership again.
   A session check error calls for checking backend logs, port 8000 and the
   exact browser origin. A failed API call keeps the reader closed.

## Mail and proxy staging

**The current protected deployment profile requires account mail, registration
and callbacks to stay disabled.** These are application prerequisites for a
separate approved test environment. Changing the flags in .env.production
will fail [deployment validation](../scripts/validate_deployment.py).

Use a single real HTTPS origin, one exact WEB_ALLOWED_HOSTS entry, matching
WEB_ORIGINS and WEB_PUBLIC_ORIGIN, and WEB_TRUSTED_PROXY=true. Restrict access
to the loopback upstream, terminate TLS, preserve Host, strip client-supplied
forwarding headers and supply the verified client IP and scheme. Keep other
local processes untrusted and isolated. Serve SPA deep links and /api/ at the
same origin. Disable request body, cookie, query and token logging and third-party
scripts on authentication pages. Verify Secure cookies and cross-origin denial.

Configure the existing Brevo sender and key in .env.email. Verify plain text
delivery without link rewriting or tracking in a controlled mailbox before
setting WEB_MAIL_TRACKING_DISABLED=true and WEB_ACCOUNT_MAIL_ENABLED=true.
That flag is an operator attestation. Test reset, expired links, delivery failure
and suppression, then explicitly opt into WEB_REGISTRATION_ENABLED if approved.
The in-memory queue is bounded and pending mail can be lost at shutdown.
Leave public signup closed until these checks pass. Disable registration and
account mail separately and restart to discard their outstanding challenges.

Digest delivery separately requires an enabled digest job and email channel,
matching EMAIL_PUBLIC_BASE_URL, authenticated callbacks, a reviewed edition
and reader consent. A verified account never grants mailing consent.

## Operator recovery

Stop all processes and make another verified backup. From an OS account with
exclusive database access run `python -m scripts.manage_accounts recover-admin --admin-id ADMIN_UUID`.
Confirm the administrator's identity independently first. This reactivates an
existing Admin, replaces the password, invalidates all their devices and codes,
and records admin_recovery. There is no web override or automatic promotion.

For an accounts restore, retain the failed database and its WAL separately.
Restore a verified copy to a clean isolated directory with no stale sidecars.
Point SQLITE_PATH there and run `python -m scripts.manage_accounts invalidate-restored`
before any service starts. This increments the epoch and removes every session
and challenge. Rotate the CSRF key and exposed credentials. Reconcile password
changes, disabled users, roles, consent, unsubscribe and bounce records, delivery
receipts and scheduled work since the snapshot. Keep the host isolated and all
sending off until reconciled. Test revoked cookies and links, access controls,
counts and a fresh sign-in before reconnecting.

To roll back to 0.7.1, stop all writers, retain the failed state separately and
restore **legacy.db from before bootstrap**, the old code and Basic settings in
a clean location. Never open the upgraded database with the old binary.
Recheck counts, Basic access and reading before restarting jobs. Later writes
do not replay automatically. Reconcile changes manually before enabling sends.

## Handoff for the 1.0.0 candidate

For a first move from native 0.8.0, retain the stopped original and its
matching SQLite snapshot, Qdrant snapshot, configuration and code together.
If rollback is needed, isolate the new stack and restore the matching
0.8.0 set. The pre-bootstrap legacy rollback above applies only to an actual
legacy migration. Reconcile intervening writes before resuming delivery.

Verify the [session boundary](API.md#phiên-và-tài-khoản) after every restore.
Check that old sessions fail, a public and an internal article have the right
visibility, votes remain separate for two readers and only the Admin can open
the directory. Capture [incident evidence](Operations/IncidentMatrix.md)
without addresses, cookies or one-time links.
