# Certificates

A Wipetrail certificate is a signed statement, from your organization to a donor, that every storage device
in one pickup was sanitized, with the record for each drive and where each computer went.

## When a batch can be certified

A coordinator can issue the certificate from the batch page once:

- intake is closed, so the certificate lists every device in the pickup;
- every device is **sanitized**: each drive seen on it was erased and verified, physically destroyed, or
  purged, or the device was recorded as arriving without storage;
- every device's custody chain is intact.

You can issue as soon as erasure is done and re-issue later. A new certificate **supersedes** the previous
one and includes the towns reached so far, so the ideal moment is when every device has been handed off or
recycled. Superseded and revoked certificates still verify as authentic, with their status shown.

## What is in it

![Page 1 of a certificate](images/certificate-page1.png)

- **Page 1, the certificate:** donor, pickup, totals, a statement of what was done, the methods used with
  their NIST SP 800-88 category, and the signature block with a QR code to the verification page.
- **Schedule A:** every computer with its serial, model, asset tag, each drive's serial and size, the method,
  rounds, verification, completion date and outcome.
- **Schedule B:** a map and table of the towns the computers went to.

## Sanitization categories

Wipetrail labels each record with the NIST SP 800-88 category it belongs to:

| Recorded as | Category |
| --- | --- |
| nwipe overwrite (PRNG Stream, DoD Short, DoD 5220.22-M, Gutmann, zero or one fill, …) | Clear |
| Firmware sanitize (ATA Secure Erase, NVMe Sanitize) | Purge |
| Degaussing (magnetic drives only) | Purge |
| Shredding, crushing or drilling | Destroy |

An overwrite is a **Clear** for any drive. For solid-state drives, NIST treats overwriting as Clear, not
Purge, because remapped blocks may not be overwritten. If a donor's policy requires Purge for SSDs, run the
drive's own sanitize command (for example `nvme sanitize` or `hdparm --security-erase`) and record it as
*Firmware sanitize*, or destroy the drive. The certificate states the category of every record, so it never
claims more than was done.

## The signature

The payload is the batch's canonical JSON (sorted keys, no whitespace, UTF-8). Wipetrail signs those bytes
with Ed25519 and stores the payload, its SHA-256, the signature, the key id and the public key. The PDF is
rendered from the payload and carries a manifest as an embedded file named `wipetrail-certificate.json`:

```json
{
  "schema": "wipetrail.certificate-manifest/v1",
  "payload": { "number": "WTC-2026-0001", "devices": [ … ], "summary": { … }, … },
  "payload_sha256": "0230688…",
  "signature": { "algorithm": "Ed25519", "key_id": "F297-2EBD-40CE-9F2F", "public_key": "-----BEGIN PUBLIC KEY-----…", "value": "9YHYXPimos…" }
}
```

Each device entry includes `custody.head`: the hash of the last custody event when the certificate was
issued. Anyone with database access can check that the device's chain still contains that hash.

## Verifying

- **Online:** the QR code opens `/verify/<number>/`, which shows status, issuer, donor and totals, and can
  confirm whether a serial is listed. Uploading the PDF at `/verify/` checks the embedded manifest, the
  signature, that the key is one this server has used, and that it matches the record.
- **On the server:** `python manage.py wipetrail_verify certificate.pdf` (exits non-zero if not valid).
- **Offline, without Wipetrail:** extract the attachment (`pdfdetach -saveall certificate.pdf`, or any PDF
  reader's attachments pane), canonicalize `payload`, and verify the Ed25519 signature against the public key
  published at `/verify/keys/`. In Python:

```python
import base64, json
from cryptography.hazmat.primitives.serialization import load_pem_public_key

manifest = json.load(open("wipetrail-certificate.json"))
data = json.dumps(manifest["payload"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
key = load_pem_public_key(open("wipetrail-public-key.pem", "rb").read())  # from /verify/keys/
key.verify(base64.b64decode(manifest["signature"]["value"]), data)  # raises if it does not match
print("valid:", manifest["payload"]["number"])
```

Compare the key id with the one your organization publishes (on its website, or printed in donor
agreements); the public key inside the manifest proves only that the document is internally consistent.

## Managing the signing key

```bash
python manage.py wipetrail_keygen /secure/path/wipetrail-signing.pem
```

Set `WIPETRAIL_SIGNING_KEY_FILE` to that path (or put the PEM in `WIPETRAIL_SIGNING_KEY`). Keep the file
readable only by Wipetrail and back it up with your database backups, separately from them.

- **Rotation:** generate a new key and point the setting at it. Old certificates stay verifiable, because
  each stores its public key and `/verify/keys/` lists every key that has signed a certificate.
- **Compromise:** rotate the key, then re-issue the affected certificates; revoke the old ones with the reason.
- **Development:** with `DJANGO_DEBUG=true` and no key configured, Wipetrail creates `var/dev-signing-key.pem`.
  In production it refuses to issue certificates without a configured key.

## Revoking

A coordinator can revoke a certificate (for example, issued to the wrong donor) from its page, with a reason.
The verification page then shows it as revoked with the reason and date.
