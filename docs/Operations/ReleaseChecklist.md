# Release evidence

- [ ] Record operator, date, escalation contact, SHA, tag candidate, config version,
      architecture and immutable app and proxy digests.
- [ ] Complete container, deployment and production checks on the approved host.
- [ ] Keep accounts, consent, callback, audit and delivery evidence separate.
- [ ] Verify an independent encrypted backup and recovery on a clean host.
- [ ] Record time until ready, last consistent backup and changes at risk.
- [ ] Confirm the previous image and compatible schema, or prepared native
      0.8.0 fallback on first install. Never open older code on newer data.
- [ ] Observe a stable build for 24 hours. Keep incident drills separate.
- [ ] Review documentation, changelog, exclusions and rollback procedure.
- [ ] Owner signs off with outstanding items and rollout scope. Use a pull
      request from develop into main. Rerun staging for the exact release SHA.
      Tagging, production access, registration and delivery are separate decisions.
