<p align="center">
  <img src="docs/images/logo-wordmark.svg" alt="Wipetrail" width="300">
</p>

<p align="center">
  <strong>Chain of custody and signed wipe certificates for donated laptops.</strong><br>
  From the donor's loading dock to a family's kitchen table, with proof at every step.
</p>

<p align="center">
  <a href="https://github.com/lobojoel2003/Wipetrail/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/lobojoel2003/Wipetrail/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/lobojoel2003/Wipetrail/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/lobojoel2003/Wipetrail/actions/workflows/codeql.yml/badge.svg"></a>
  <a href="https://github.com/lobojoel2003/Wipetrail/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/lobojoel2003/Wipetrail?sort=semver&color=0f766e"></a>
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-0f766e"></a>
  <img alt="Python 3.12 | 3.13" src="https://img.shields.io/badge/python-3.12%20%7C%203.13-3776ab">
  <img alt="Django 5.2 LTS" src="https://img.shields.io/badge/django-5.2%20LTS-0c4b33">
  <a href="https://github.com/lobojoel2003/Wipetrail/pkgs/container/wipetrail"><img alt="Docker image" src="https://img.shields.io/badge/docker-ghcr.io%2Flobojoel2003%2Fwipetrail-2496ed"></a>
</p>

![The Wipetrail dashboard](docs/images/dashboard.png)

Nonprofit refurbishers take donated laptops from companies, wipe them, repair them and give them to
families. Corporate donors want proof that every drive was erased, and every device needs a trail from
pickup to recipient. **Wipetrail tracks each device through intake, erasure, testing and handoff, and
writes the donor certificates and impact reports.**

- [Why](#why) · [How it works](#how-it-works) · [Features](#features) · [Screenshots](#screenshots)
- [Quick start](#quick-start) · [The ShredOS agent](#the-shredos-agent) · [Certificates](#certificates-and-verification)
- [Configuration](#configuration) · [Releases and builds](#releases-versions-and-build-numbers) · [Development](#development)

## Why

Digitunity estimates that 32.9 million people in the U.S. have no computer at home
([Digitunity release, September 2026](https://www.financialcontent.com/article/accwirecq-2026-9-7-digitunity-releases-national-framework-to-address-computer-ownership-gap-affecting-329-million-people-in-the-us)),
and the refurbishing alliance it led had more than 100 member organizations
([Digitunity](https://digitunity.org/our-programs/supporting-technology-reuse/)). Supply depends on corporate
donors, and donors depend on proof: a North Carolina refurbisher told an erasure vendor that "many companies
will not donate devices unless we can erase them"
([Blancco case study](https://www.blancco.com/wp-content/uploads/2023/04/cs-computers-for-community.pdf)).

Erasure itself is solved in the open: [ShredOS](https://github.com/PartialVolume/shredos.x86_64) and
[nwipe](https://github.com/martijnvanbrummelen/nwipe) wipe drives well. What was missing is everything around
them: the pickup record, matching each wipe log to the right machine, testing, the handoff, and a signed
certificate a donor's compliance team will accept. Wipetrail is that pipeline, open source and self-hosted.

## How it works

![Pickup, scan, erase, test, hand off, certify: every step lands in one tamper-evident custody log](docs/images/architecture.svg)

1. **Pickup.** A pickup creates a donor batch (`WT-2026-0007`).
2. **Scan.** Scanning each serial number with a phone, or a USB barcode scanner, adds the device. The
   scanner is an installable web app that keeps working offline and syncs when it reconnects.
3. **Erase.** Booting the laptop from a Wipetrail-flavored ShredOS stick checks it in, measures its
   hardware, and when nwipe finishes sends the wipe log straight to the device record. Logs that match no
   device wait in an inbox.
4. **Test.** The agent's measurements (memory, battery wear, drive SMART health) and a short hands-on
   checklist grade the machine **A**, **B** or **C**, or flag it for recycling.
5. **Hand off.** A partner records the handoff. Wipetrail stores the **town**, never a family's name or
   address.
6. **Certify.** When the batch is done, the donor gets one **Ed25519-signed PDF certificate** listing every
   serial and erasure method, plus a **map of the towns** the machines went to.

Every step appends to the device's **custody log**, where each event carries the SHA-256 of the one before.
Editing or deleting history breaks the chain, and the certificate commits to each chain's head.

## Features

**Custody**
- Donor batches with gap-free references, intake by barcode (camera, USB scanner or typing), duplicate-safe
  scanning, and a warning when a serial was seen in an earlier batch.
- An append-only, hash-chained custody log per device, verified on every device page and by
  `manage.py wipetrail_check_custody` (cron-friendly, exits non-zero on tampering).
- Printable QR labels (Avery 5160 layout), CSV export, and full-text search by serial or batch.

**Erasure**
- A POSIX-shell agent for ShredOS that runs on busybox alone: no Python, no jq.
- A lenient nwipe log parser, tested against logs captured from real nwipe runs: every run in a file, the
  error summary, verification passes, aborted and failed drives, full serials.
- A drive only counts as sanitized when nwipe **verified** it (configurable). Physical destruction, degaussing,
  firmware sanitize and "no storage present" can be recorded with a witness.
- Idempotent uploads: an agent retrying after a timeout never creates duplicate records.

**Testing and handoff**
- Suggested A–C grades with plain-language reasons; thresholds live in settings.
- "Use my location" finds the nearest known town; new towns can be added during the handoff.

**Certificates and reports**
- Page 1 is the certificate; Schedule A lists every computer and drive; Schedule B maps where they went.
- The signed manifest is embedded in the PDF. A public page verifies uploaded PDFs, looks certificates up by
  number, and confirms whether a serial is covered, without exposing serials to strangers.
- Re-issuing supersedes the old certificate; certificates can be revoked with a reason.
- Impact reports per donor and date range: towns map, grades, partners, handoffs per month.
- Maps are drawn from bundled public-domain boundaries: no tile server, no third-party requests.

**Operations**
- One Docker image (amd64 and arm64), PostgreSQL, WhiteNoise, health and version endpoints.
- Roles: technicians run the workshop; coordinators also manage donors, stations and certificates.
- Content Security Policy, permissions policy, hashed station tokens, CSRF on every form and scanner call.

## Screenshots

<table>
  <tr>
    <td width="34%"><img src="docs/images/scanner.png" alt="The scanner on a phone, reading a serial number label through the camera"></td>
    <td><img src="docs/images/device.png" alt="A device record with its erasure, hardware test, handoff and intact custody chain"></td>
  </tr>
  <tr>
    <td><sub><b>Scanner.</b> A real camera scan: the barcode was decoded from a live video feed.</sub></td>
    <td><sub><b>Device record.</b> Erasure, hardware test, handoff, and the custody chain with its hashes.</sub></td>
  </tr>
</table>

![A certificate: page 1, Schedule A and Schedule B](docs/images/certificate.png)
<sub><b>Donor certificate.</b> Signed, with every serial, drive, method and verification, and the towns map.
Download the <a href="https://github.com/lobojoel2003/Wipetrail/releases/latest">sample PDF from the latest release</a>.</sub>

<table>
  <tr>
    <td><img src="docs/images/batch.png" alt="A pickup batch in processing"></td>
    <td><img src="docs/images/impact.png" alt="The impact page with a map of towns"></td>
  </tr>
  <tr>
    <td><sub><b>Batch.</b> Progress by stage, and what still blocks the certificate.</sub></td>
    <td><sub><b>Impact.</b> Where computers went, their grades, and handoffs over time.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/erasure-inbox.png" alt="The erasure inbox"></td>
    <td><img src="docs/images/verify.png" alt="The public certificate verification page"></td>
  </tr>
  <tr>
    <td><sub><b>Erasure inbox.</b> Wipe logs that matched no device wait here to be attached.</sub></td>
    <td><sub><b>Public verification.</b> Anyone holding a certificate can check it.</sub></td>
  </tr>
</table>

## Quick start

### Try it with demo data (Docker)

```bash
git clone https://github.com/lobojoel2003/Wipetrail.git && cd Wipetrail
cp .env.example .env
```

Set `DJANGO_SECRET_KEY` in `.env` to a long random string, and `DJANGO_ALLOWED_HOSTS` to the names you will
use. Then create the certificate signing key and start Wipetrail with PostgreSQL:

```bash
mkdir -p keys && docker compose run --rm --no-deps web python manage.py wipetrail_keygen > keys/signing.pem
```

```bash
docker compose up -d
```

```bash
docker compose exec web python manage.py wipetrail_demo
```

Open <http://localhost:8000> and sign in as `coordinator` (or `technician`) with the password
`wipetrail-demo`. For a real deployment, skip the demo and create an administrator instead:

```bash
docker compose exec web python manage.py createsuperuser
```

The image is also published for every release:

```bash
docker pull ghcr.io/lobojoel2003/wipetrail:latest
```

See [docs/deployment.md](docs/deployment.md) for HTTPS, backups, roles and upgrades.

### First steps after installing

1. In the admin (`/admin/`), add your staff and put them in the **Technician** or **Coordinator** group.
2. Under **Erasure → Wipe stations**, create a station for each wipe bench or USB stick and copy its token.
3. Build or configure a ShredOS stick with that token (next section).
4. Create a donor and a pickup batch, then open **Scan** on a phone.

## The ShredOS agent

[`agent/wipetrail-agent`](agent/wipetrail-agent) is a single POSIX shell script. On boot it checks the
machine in (serial, CPU, memory, battery wear, drives, SMART health), then posts every finished nwipe log to
Wipetrail over the local network. It works with busybox `wget` or `curl`, so it runs on a stock ShredOS
image.

Configure it on the stick's kernel command line, so one image serves every station:

```text
wipetrail_server=http://192.168.1.20:8000 wipetrail_token=wts_... nwipe_options="--method=prng --verify=last"
```

```bash
agent/shredos/build-image.sh   # builds ShredOS with the agent started at boot
```

The agent also runs on any Linux live system (`wipetrail-agent once`), can wrap nwipe so the log is sent
before an automatic power-off (`wipetrail-agent wrap -- nwipe ...`), and can upload a single log by hand. A
log can always be uploaded from the device page too. Details: [docs/agent.md](docs/agent.md).

## Certificates and verification

Each certificate is the canonical JSON of the batch (donor, every device, each drive's sanitization record,
the custody chain head, outcomes and towns), signed with the organization's Ed25519 key. The PDF is rendered
from that payload and carries it as an embedded file, so the document and the signature cannot disagree.

Donors can verify a certificate three ways:

- **Online:** scan the QR code, or upload the PDF at `/verify/`.
- **By serial:** on the certificate's public page, check whether a given serial is listed.
- **Offline:** extract `wipetrail-certificate.json` from the PDF and check the signature against the public
  key published at `/verify/keys/`, or run `manage.py wipetrail_verify certificate.pdf`.

Methods are reported with their NIST SP 800-88 category: nwipe overwrites are **Clear**, firmware sanitize
and degaussing are **Purge**, and physical destruction is **Destroy**. See
[docs/certificates.md](docs/certificates.md), including key rotation and what to say about SSDs.

## Configuration

Everything is set through environment variables; [`.env.example`](.env.example) lists them all.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | required | Django secret key |
| `DJANGO_ALLOWED_HOSTS` | | Host names Wipetrail answers to |
| `DATABASE_URL` | `postgres://wipetrail:wipetrail@localhost:5432/wipetrail` | PostgreSQL connection |
| `WIPETRAIL_ORG_NAME`, `_ADDRESS`, `_EMAIL`, `_WEBSITE` | | Printed on certificates and reports |
| `WIPETRAIL_PUBLIC_URL` | `http://localhost:8000` | Base of verification links and QR codes |
| `WIPETRAIL_SIGNING_KEY_FILE` / `WIPETRAIL_SIGNING_KEY` | | Ed25519 key from `wipetrail_keygen` |
| `WIPETRAIL_REQUIRE_VERIFICATION` | `true` | Only verified overwrites count as sanitized |
| `WIPETRAIL_PAPER` | `letter` | `letter` or `a4` |
| `WIPETRAIL_TIME_ZONE` | `America/New_York` | Time zone for dates and nwipe timestamps |
| `WIPETRAIL_BEHIND_PROXY`, `_SSL_REDIRECT`, `_HSTS_SECONDS` | off | HTTPS behind a reverse proxy |

## API

Agents use `POST /api/v1/agent/hello` and `POST /api/v1/agent/reports` with
`Authorization: Bearer <station token>`. The reports endpoint also takes a raw log, so this works from any
machine:

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: text/plain" \
  --data-binary @nwipe.log "http://wipetrail.local:8000/api/v1/agent/reports?system_serial=PF1ABCDE"
```

`GET /healthz` and `GET /api/v1/version` are public. Full reference: [docs/api.md](docs/api.md).

## Privacy and security

- Wipetrail stores the **town** a device went to, a partner name and an optional anonymous reference. It has
  no field for a family's name or address.
- Public verification pages show counts, never serial numbers; checking a serial requires knowing it.
- Station tokens are stored as SHA-256 hashes and shown once. Disabling a station revokes its token.
- The custody log is append-only in code, read-only in the admin, and tamper-evident in the database.
- Strict Content Security Policy (no inline scripts), `Permissions-Policy` limited to camera and location.

Please report vulnerabilities privately: see [SECURITY.md](SECURITY.md).

## Releases, versions and build numbers

Wipetrail follows [Semantic Versioning](https://semver.org). The version lives in
[`wipetrail/__init__.py`](wipetrail/__init__.py) (and the agent's `VERSION`), changes are recorded in
[CHANGELOG.md](CHANGELOG.md), and each release is a `vX.Y.Z` tag. Bumping the version on `main` releases it.

Every build is stamped with its **build number** (the CI run number), commit and build date. The footer of
every page and `GET /api/v1/version` report it, e.g. `v1.0.0 · build 42 · 3f2c1ab`.

| Workflow | Trigger | What it does |
| --- | --- | --- |
| [CI](.github/workflows/ci.yml) | push, pull request | Ruff, ShellCheck, version check, tests on Python 3.12 and 3.13 with PostgreSQL (including the agent under dash and busybox), `check --deploy`, Docker build and smoke test, wheel and agent bundle; pushes `ghcr.io/…/wipetrail:edge` from `main` |
| [CodeQL](.github/workflows/codeql.yml) | push, pull request, weekly | Code scanning for Python, JavaScript and workflows |
| [Release](.github/workflows/release.yml) | a new version on `main`, or a `vX.Y.Z` tag | Tags the version, checks it against the code and changelog, runs CI, builds the wheel, sdist, agent bundle, sample certificate and checksums, publishes multi-arch images (`X.Y.Z`, `X.Y`, `X`, `latest`) with build provenance, and creates the GitHub release |

How to cut a release: [docs/releasing.md](docs/releasing.md).

## Development

You need Python 3.12+ and PostgreSQL.

```bash
make install
```

```bash
export DATABASE_URL=postgres://postgres@localhost:5432/wipetrail
```

```bash
make demo && make run
```

```bash
make check   # ruff, shellcheck and the test suite
```

Project layout:

```text
wipetrail/
  core/           donors, batches, devices, custody log, grading, handoffs, web UI
  erasure/        nwipe parser, wipe stations, agent API, sanitization rules
  certificates/   Ed25519 signing, PDF certificates, public verification
  reports/        impact figures and PDF reports
  geo/            offline maps from bundled TopoJSON
  pwa/            the installable scanner, manifest and service worker
agent/            the ShredOS agent and image build files
tests/            pytest suite, with real nwipe logs in tests/fixtures
docs/             deployment, agent, API, certificates and release guides
```

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Wipetrail is free software under the [GNU Affero General Public License v3.0 or later](LICENSE). If you run
a modified version for others over a network, you must offer them its source. Bundled third-party data and
code are listed in [NOTICE](NOTICE).

Wipetrail works alongside nwipe and ShredOS but is not affiliated with either project, or with Digitunity or
Blancco.
