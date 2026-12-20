# Incident response

The operator coordinates in the private incident channel. The repository
owner approves reopening and records UTC, release SHA, previous digest,
affected features, lost changes, recovery duration and evidence. Store the
actual contact and escalation path privately before rollout.

| Incident | Contain and diagnose | Verify before reopening |
|---|---|---|
| Qdrant offline | Check network, CA, API key and collection. | Ready 200, point IDs and hybrid result match. |
| SQLite locked or disk full | Freeze writers, protect DB and WAL, identify lock holder. | Space, integrity, foreign keys and safe write on a copy. |
| Groq throttled or timeout | Check quota, cap retries and use approved fallback only. | Costs and errors below the agreed budget. |
| Brevo or Zalo failure | Pause sends and check callbacks and receipts. | No duplicate deliveries and suppression respected. |
| Leaked key or lost Admin | Isolate, revoke compromised access and verify ownership. | Old sessions fail, scope and audit checked. |
| Failed deployment | Preserve state. Roll back the image only with a matching schema. | Digest, role tests, data and HTTPS checks pass. |

Rotate only through the secret manager and private env. For Groq and Cohere
validate the replacement key against the approved model and budget. Rotate
Qdrant client and server together while isolated. For Brevo and Zalo rotate
API and webhook secrets, verify signatures, suppression and tracking on an
isolated mailbox before reactivation. Rotate CSRF, revoke sessions and test
old links after account incidents. Revoke replaced keys and audit usage.
Never copy credentials, URLs with tokens or request bodies into a ticket.
