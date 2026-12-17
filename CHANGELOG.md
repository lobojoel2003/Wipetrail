# Changelog

All notable changes to Wipetrail are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-17

The first release: the complete pipeline from donor pickup to signed certificate.

### Custody

- Donors and pickup batches with sequential references (`WT-2026-0001`), intake by phone camera, USB barcode
  scanner or typing, duplicate-safe scanning and a warning when a serial appeared in an earlier batch.
- An append-only, SHA-256 hash-chained custody log for every device, checked on each device page, exportable
  as JSON, and audited by `manage.py wipetrail_check_custody`.
- Device states from received to erasing, erased, graded, handed off or recycled, enforced in one service layer.
- QR device labels (Avery 5160), CSV export, search by serial or batch reference.

### Erasure

- `wipetrail-agent`, a POSIX shell agent for ShredOS that checks machines in, reports hardware (memory,
  battery wear, drives, SMART health) and uploads finished nwipe logs with curl or busybox wget.
- A ShredOS Buildroot overlay, boot script and image build script.
- An nwipe log parser tested against logs captured from real nwipe 0.33 runs, covering multiple runs per
  file, error summaries, verification, aborted and failed drives.
- Wipe stations with hashed, rotatable tokens; idempotent uploads; an inbox for logs that match no device.
- Drives count as sanitized only when nwipe verified them (configurable). Destruction, degaussing, firmware
  sanitize and "no storage present" can be recorded with a witness.

### Testing and handoff

- A–C grading from agent measurements and a hands-on checklist, with configurable thresholds and reasons.
- Handoffs record the town, partner and an anonymous reference, never a family's name or address.
  "Use my location" finds the nearest known town.

### Certificates and reports

- Ed25519-signed donor certificates: a certificate page, Schedule A listing every computer and drive, and
  Schedule B mapping the towns reached. The signed manifest is embedded in the PDF.
- Public verification by QR code, number, PDF upload or serial check; offline verification with
  `manage.py wipetrail_verify`; superseding and revocation.
- Impact pages and PDF reports per donor and date range.
- Offline maps from bundled public-domain boundaries.

### Operations

- Installable scanner (PWA) with an offline queue.
- Docker image for amd64 and arm64 with build number, commit and date stamped in; Docker Compose setup;
  health and version endpoints; Technician and Coordinator roles; strict security headers.
- CI (lint, tests on Python 3.12 and 3.13 with PostgreSQL, deploy checks, Docker smoke test, packaging),
  CodeQL, Dependabot, and a release workflow that tags and publishes each new version merged to `main`.

[Unreleased]: https://github.com/lobojoel2003/Wipetrail/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/lobojoel2003/Wipetrail/releases/tag/v1.0.0
