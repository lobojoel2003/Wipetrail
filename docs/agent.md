# The Wipetrail agent

`agent/wipetrail-agent` runs on the wipe stick. It is one POSIX shell script that needs only what a minimal
Linux system has: `sh`, `awk`, `sed`, `tr`, `find`, and `curl` or busybox `wget`. If `dmidecode` and
`smartctl` are present it uses them for installed memory, serials and drive health.

## What it does

1. **Check in** (`POST /api/v1/agent/hello`) as soon as the network is up. Wipetrail finds the device by its
   firmware serial number, marks it **Erasing**, and stores a hardware report: CPU, memory, battery wear
   (full capacity against design capacity) and each drive's model, serial, size and SMART health.
2. **Watch** for nwipe logs (`nwipe*.txt`, `nwipe*.log`, `nwipe_log*`) in the log directories. A log is
   uploaded when it gains a finished run (nwipe's `Total Throughput` summary line), so a file that holds
   several runs is sent once per run.
3. **Report** (`POST /api/v1/agent/reports`) the log with the machine's identity. Wipetrail parses it, creates
   a record per drive, and marks the device **Erased** once every drive is erased *and verified*.

Uploads are idempotent: if a response is lost and the agent sends the same log again, Wipetrail returns the
first result. Logs that match no device (a machine with a blank serial, or one not scanned yet) wait in
**Erasure → Inbox** to be attached by hand.

## Configuration

Settings are read in this order, later ones winning:

1. `/etc/wipetrail/agent.conf` (see [`agent.conf.example`](../agent/agent.conf.example))
2. the kernel command line
3. environment variables

| Kernel parameter | Environment variable | Meaning |
| --- | --- | --- |
| `wipetrail_server=` | `WIPETRAIL_SERVER` | Base URL, e.g. `http://192.168.1.20:8000` |
| `wipetrail_token=` | `WIPETRAIL_TOKEN` | The station token from **Erasure → Wipe stations** |
| `wipetrail_station=` | `WIPETRAIL_STATION` | Optional label for this stick |
| `wipetrail_logdirs=` | `WIPETRAIL_LOG_DIRS` | Where to look for logs (`:` separated on the command line) |
| `wipetrail_poweroff=1` | `WIPETRAIL_POWEROFF` | Power off after `wrap` has uploaded the log |

Other environment variables: `WIPETRAIL_POLL_SECONDS` (default 15), `WIPETRAIL_STATE_DIR`
(default `/tmp/wipetrail`), `WIPETRAIL_HTTP` (`curl` or `wget`), `WIPETRAIL_USE_TOOLS=0` (skip dmidecode and
smartctl).

Putting the settings on the kernel command line means one image works for every station: flash the same
image to every stick and edit only the GRUB configuration on each stick's boot partition.

## Commands

```text
wipetrail-agent run            check in, then upload each finished log (what the boot script starts)
wipetrail-agent once           check in and upload pending logs, then exit
wipetrail-agent hello          check in only
wipetrail-agent upload FILE    upload one log
wipetrail-agent wrap -- CMD    run CMD (e.g. nwipe), then upload its log before exiting or powering off
wipetrail-agent hwinfo         print the hardware report as JSON
wipetrail-agent config         print the effective configuration
wipetrail-agent version
```

## Building a Wipetrail-flavored ShredOS image

ShredOS is built with Buildroot. [`agent/shredos/build-image.sh`](../agent/shredos/build-image.sh) clones
ShredOS, adds a root filesystem overlay containing the agent and an init script
([`S99wipetrail`](../agent/shredos/overlay/etc/init.d/S99wipetrail)) to ShredOS's defconfigs, and builds:

```bash
agent/shredos/build-image.sh <shredos-tag>   # a ShredOS release tag; defaults to master
```

The first build downloads toolchains and takes a few hours; follow the ShredOS README for build
prerequisites. The image ends up in `build/shredos/output/images/`.

Then, on each stick's boot partition, add to the kernel command line in the GRUB configuration:

```text
wipetrail_server=http://192.168.1.20:8000 wipetrail_token=wts_... nwipe_options="--method=prng --verify=last"
```

**Use `--verify=last` or `--verify=all`.** Wipetrail only counts an overwrite as sanitizing a drive when nwipe
read the drive back. (A coordinator can relax this with `WIPETRAIL_REQUIRE_VERIFICATION=false`, but donor
certificates are stronger with it.)

**Avoid `--autopoweroff`** unless you run nwipe through `wipetrail-agent wrap`, which uploads the log first
and then powers off when `wipetrail_poweroff=1` is set.

The boot script does nothing on a stick without `wipetrail_server=`, so the same image is still a plain
ShredOS stick.

## Without ShredOS

The agent runs on any live Linux system (as root, for `/sys/class/dmi/id/product_serial`):

```bash
sudo WIPETRAIL_SERVER=http://wipetrail.local:8000 WIPETRAIL_TOKEN=wts_... ./wipetrail-agent wrap -- \
  nwipe --method=prng --verify=last --logfile=/var/log/nwipe_log.txt
```

## Troubleshooting

- `wipetrail-agent config` shows what the agent is using. `/var/log/wipetrail-agent.log` holds the boot
  script's output.
- *"cannot reach"*: the stick has no network, or the server address is wrong. The agent keeps retrying.
- *"the server rejected this station's token"*: the token was mistyped, rotated, or the station is disabled.
- *"No open device has serial …"*: scan the laptop into a batch. The log waits in the inbox meanwhile.
- *"reports no usable serial number"*: some machines ship with `To Be Filled By O.E.M.`. Attach the log from
  the inbox by scanning the sticker.
