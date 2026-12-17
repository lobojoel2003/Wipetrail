# HTTP API

## Agent endpoints

Authenticate with a station token from **Erasure → Wipe stations** (or `manage.py wipetrail_station create`):

```http
Authorization: Bearer wts_…
```

`X-Wipetrail-Token: wts_…` is accepted too. A missing, wrong or disabled token gets `401`.

### `POST /api/v1/agent/hello`

Check in a machine that booted the wipe stick. Marks a matching device **Erasing** and records a hardware
report.

```json
{
  "system_serial": "PF1ABCDE",
  "system_vendor": "LENOVO",
  "system_product": "ThinkPad T480",
  "agent_version": "1.0.0",
  "hardware": {
    "cpu": "Intel(R) Core(TM) i5-8350U CPU @ 1.70GHz",
    "cpu_cores": 8,
    "ram_mb": 8192,
    "chassis_type": "10",
    "batteries": [{ "name": "BAT0", "health_pct": 83.5, "cycles": 211 }],
    "disks": [{ "name": "nvme0n1", "model": "SAMSUNG MZVLB256HAHQ-000L7", "serial": "S4EL…", "size_bytes": 256060514304, "rotational": false, "smart": "PASSED" }]
  }
}
```

Response `200`:

```json
{
  "ok": true,
  "matched": true,
  "device": { "serial": "PF1ABCDE", "batch": "WT-2026-0007", "status": "erasing", "sanitized": false, "url": "https://…/devices/42/" },
  "message": "PF1ABCDE is in WT-2026-0007 (Northwind Logistics). Ready to wipe.",
  "station": "Bench 1",
  "server_version": "1.0.0",
  "server_time": "2026-12-17T09:00:00+00:00",
  "api_version": 1
}
```

### `POST /api/v1/agent/reports`

Upload a finished nwipe log. Send JSON with the same identity fields as `hello` plus `log` (the log text) and
optionally `log_name`, or send the log itself as `text/plain` with the identity in the query string:

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: text/plain" \
  --data-binary @nwipe_log.txt \
  "http://wipetrail.local:8000/api/v1/agent/reports?system_serial=PF1ABCDE"
```

`multipart/form-data` with a `log` file field also works.

Response `201` (or `200` when the identical log was already received):

```json
{
  "ok": true,
  "created": true,
  "session": 118,
  "matched": true,
  "device": { "serial": "PF1ABCDE", "status": "erased", "sanitized": true, … },
  "drives": [
    { "device_path": "nvme0n1", "serial": "S4ELNX0M123456", "model": "SAMSUNG MZVLB256HAHQ-000L7",
      "method": "PRNG Stream", "verification": "last pass", "result": "passed", "sanitized": true }
  ],
  "message": "PF1ABCDE: 1 of 1 drive(s) erased and verified. Data sanitized."
}
```

Drive `result` is one of `passed`, `unverified` (erased without a verification pass), `failed`, `aborted`
or `check_only` (a verify-only nwipe method).

Errors: `400` malformed request, `401` bad token, `409` conflict (for example a log already attached to
another device), `422` the text is not an nwipe log or has no finished run yet.

## Scanner endpoints

Used by the scanner page with the signed-in user's session; they require the `X-CSRFToken` header.

| Method and path | Purpose |
| --- | --- |
| `POST /api/v1/scan/intake` `{"batch", "serial", "make"?, "model"?, "kind"?}` | Add a scanned serial to an open batch. `201` added, `200` already in the batch, `409` intake closed |
| `GET /api/v1/devices/lookup?serial=` | Devices with that serial |
| `GET /api/v1/batches/<reference>/devices` | Count and latest devices of a batch |
| `GET /api/v1/towns/nearest?lat=&lon=` | Nearest known town within `WIPETRAIL_NEAREST_TOWN_MAX_KM` |

## Public endpoints

| Path | Purpose |
| --- | --- |
| `GET /healthz` | `{"status": "ok", "database": "ok"}`, `503` when the database is down |
| `GET /api/v1/version` | Version, build number, commit and build date |
| `GET /verify/<number>/` | Certificate status page |
| `POST /verify/` | Verify an uploaded certificate PDF or manifest |
| `GET /verify/keys/` | Signing public keys (`?format=json` for JSON) |

## Signed-in downloads

| Path | Purpose |
| --- | --- |
| `/certificates/<number>/pdf/` | The certificate PDF exactly as issued |
| `/certificates/<number>/manifest.json` | The signed manifest |
| `/devices/<id>/custody.json` | A device's custody chain with hashes and its verification result |
| `/batches/<reference>/devices.csv` | Devices in a batch |
| `/reports/impact.pdf?donor=&start=&end=` | Impact report |
