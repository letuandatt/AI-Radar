# Release evidence for AI-Radar 1.0.0

## Before the release pull request

- [ ] Identify the candidate commit on `develop`. Check [Python and web quality](../../.github/workflows/quality.yml), OpenAPI and generated client consistency.
- [ ] Review the [product documentation](../README.md), release notes, known limitations and the exact migration path. Keep unverified steps open.

## Evidence for operational approval

- [ ] Record operator, date, escalation contact, SHA, tag candidate, config version,
      architecture and immutable app and proxy digests.
- [ ] Complete container, deployment and production checks on the approved host.
- [ ] Keep accounts, consent, callback, audit and delivery evidence separate.
- [ ] Verify an independent encrypted backup and recovery on a clean host.
- [ ] Record time until ready, last consistent backup and changes at risk.
- [ ] Confirm the previous image and compatible schema, or prepared native
      0.8.0 fallback on first install. Never open older code on newer data.
- [ ] Observe a stable build for 24 hours. Keep incident drills separate.
- [ ] Review the changelog, exclusions and rollback procedure.
- [ ] Owner records a decision with outstanding items and rollout scope.

## Release and promotion

- [ ] Open a pull request from `develop` to `main`. Confirm required checks on the PR before merging. Record the final SHA on `main`.
- [ ] Confirm successful [Container validation](../../.github/workflows/container.yml) on that exact SHA from a push or manual dispatch. A PR run alone does not satisfy the [deployment gate](../../.github/workflows/deploy.yml). Documentation-only pushes may skip the path filter.
- [ ] Stage that exact revision and record the successful run ID, manifest, signatures and platform digests. Repeat affected checks if the build changed.
- [ ] Only on release approval, verify that the owner's stable tag resolves to the chosen main commit. Promote the tested image pair without rebuilding. [Promotion procedure](../Deployment.md#manual-publication-and-promotion).
- [ ] Authorize traffic separately. Registration and external delivery remain disabled under the current deployment policy.

Attach redacted evidence in the private release record. A completed CI run does
not replace an independent restore, the 24-hour window or owner approval.
