# Versions, builds and releases

## Version numbers

Wipetrail uses [Semantic Versioning](https://semver.org):

- **MAJOR** for changes that break deployments, the agent API, or certificate verification;
- **MINOR** for new features that keep compatibility;
- **PATCH** for fixes.

The version appears in two places that must match: `__version__` in `wipetrail/__init__.py` and `VERSION` in
`agent/wipetrail-agent`. CI fails if they differ.

## Build numbers

Every image records:

| Field | Source |
| --- | --- |
| version | `wipetrail/__init__.py` |
| build number | the GitHub Actions run number |
| commit | the Git commit SHA |
| build date | the image creation time |

They are written to `wipetrail/_build.json` in the image (environment variables `WIPETRAIL_BUILD_NUMBER`,
`WIPETRAIL_GIT_SHA` and `WIPETRAIL_BUILD_DATE` override them) and shown in the page footer and at
`GET /api/v1/version`:

```json
{"version": "1.0.0", "build_number": "42", "commit": "3f2c1ab…", "build_date": "2026-12-17T10:00:00Z", "label": "v1.0.0 · build 42 · 3f2c1ab"}
```

The service worker's cache name includes the same values, so installed scanners update with each build.

## Images

| Tag | Built from |
| --- | --- |
| `ghcr.io/lobojoel2003/wipetrail:1.2.3` | the `v1.2.3` tag |
| `:1.2`, `:1` | the latest release in that line |
| `:latest` | the latest stable release |
| `:edge`, `:sha-<commit>` | every push to `main` |

Release images are multi-architecture (`linux/amd64`, `linux/arm64`) and carry a signed build provenance
attestation. Check it with:

```bash
gh attestation verify oci://ghcr.io/lobojoel2003/wipetrail:1.0.0 --owner lobojoel2003
```

## Cutting a release

1. Move the entries under `## [Unreleased]` in `CHANGELOG.md` into a new `## [X.Y.Z] - YYYY-MM-DD` section,
   and update the comparison links at the bottom.
2. Set the version in `wipetrail/__init__.py` and `agent/wipetrail-agent`.
3. Check it:

   ```bash
   python scripts/check_version.py vX.Y.Z
   ```

4. Merge to `main`. When the **Release** workflow sees a version on `main` that has no tag yet, it tags that
   commit `vX.Y.Z` (as the commit's author) and releases it. Pushing the tag yourself works too:

   ```bash
   git tag -a vX.Y.Z -m "Wipetrail X.Y.Z" && git push origin vX.Y.Z
   ```

Either way, the **Release** workflow checks the version against the code and changelog, runs the full CI, and publishes:

- the GitHub release, with notes taken from the changelog section;
- `wipetrail-X.Y.Z-py3-none-any.whl` and `wipetrail-X.Y.Z.tar.gz`;
- `wipetrail-agent-X.Y.Z.tar.gz` (agent, boot script, image build script);
- a sample certificate and impact report generated from the demo data;
- `SHA256SUMS`;
- the Docker images above.

A tag with a suffix (`v1.1.0-rc.1`) is published as a pre-release and does not move `latest`, `X.Y` or `X`.

To re-run a release for an existing tag, start the Release workflow by hand with the tag as input.
