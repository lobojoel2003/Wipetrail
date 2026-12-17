# Security policy

Wipetrail holds records that donors rely on as proof of data destruction, so integrity problems matter as
much as confidentiality problems.

## Supported versions

| Version | Supported |
| --- | --- |
| 1.0.x | Yes |

## Reporting a vulnerability

Please report vulnerabilities privately through
[GitHub security advisories](https://github.com/lobojoel2003/Wipetrail/security/advisories/new). Do not open
a public issue.

Include what an attacker could do, the affected version and steps to reproduce. You can expect an
acknowledgement within a week. Fixes are released as patch versions and credited in the changelog unless you
prefer otherwise.

Especially interesting:

- forging or altering a certificate, or making a forged one verify;
- changing custody history without `wipetrail_check_custody` noticing;
- using a station token for anything beyond uploading wipe logs;
- marking a drive as sanitized without a verified erasure;
- exposing donor or recipient data to people who are not signed in.

## Deployment advice

- Serve the web interface over HTTPS (see [docs/deployment.md](docs/deployment.md)).
- Keep the signing key readable only by Wipetrail, back it up separately, and rotate it if it may have leaked.
- Keep wipe stations on a private network, and rotate a station's token if a stick is lost.
- Run `manage.py wipetrail_check_custody` on a schedule.
