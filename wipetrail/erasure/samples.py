"""Generate nwipe logs in the exact format nwipe 0.33+ writes.

Used by the demo data command and the test suite. The layout mirrors logs
captured from real nwipe runs (see ``tests/fixtures/nwipe``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

VERIFY_LEVELS = {"off": 0, "last": 1, "all": 2}
VERIFY_NAMES = {"off": "off", "last": "last pass", "all": "all passes"}
VERIFY_CODES = {"off": "NV", "last": "VL", "all": "VA"}
METHOD_PASSES = {
    "DoD Short": 3,
    "DoD 5220.22-M": 7,
    "PRNG Stream": 1,
    "Fill With Zeros": 1,
    "Gutmann Wipe": 35,
}


@dataclass
class SampleDrive:
    device: str  # e.g. "nvme0n1"
    model: str
    serial: str
    size: str = "256 GB"
    bus: str = "NVME"
    status: str = "Erased"  # "Erased", "-FAILED-" or "UABORTED"
    seconds: int = 1800
    throughput: str = "412 MB/s"
    verify_errors: int = 0


def nwipe_log(
    drives: list[SampleDrive],
    *,
    started: datetime,
    method: str = "PRNG Stream",
    verify: str = "last",
    rounds: int = 1,
    blank: bool = True,
    version: str = "0.36",
) -> str:
    ts = lambda dt: dt.strftime("[%Y/%m/%d %H:%M:%S]")  # noqa: E731
    lines = []
    t = started
    for d in drives:
        lines.append(f"{ts(t)}  notice: Found /dev/{d.device}, {d.bus}, {d.model}, {d.size}, S/N={d.serial}")
    lines += [
        f"{ts(t)}  notice: Opened entropy source '/dev/urandom'.",
        f"{ts(t)}  notice: Program options are set as follows...",
        f"{ts(t)}  notice:   autonuke = 1 (on)",
        f"{ts(t)}  notice:   banner   = nwipe {version}",
        f"{ts(t)}  notice:   prng     = Isaac64",
        f"{ts(t)}  notice:   method   = {method}",
        f"{ts(t)}  notice:   rounds   = {rounds}",
        f"{ts(t)}  notice:   verify   = {VERIFY_LEVELS[verify]} ({VERIFY_NAMES[verify]})",
    ]
    passes = METHOD_PASSES.get(method, 1)
    for d in drives:
        lines += [
            f"{ts(t)}  notice: Invoking method '{method}' on /dev/{d.device}",
            f"{ts(t)}  notice: Starting round 1 of {rounds} on /dev/{d.device}",
        ]
        for p in range(1, passes + 1):
            lines.append(f"{ts(t)}  notice: Starting pass {p}/{passes}, round 1/{rounds}, on /dev/{d.device}")
            lines.append(f"{ts(t)}  notice: Finished pass {p}/{passes}, round 1/{rounds}, on /dev/{d.device}")
        if d.status == "-FAILED-":
            lines.append(f"{ts(t)}   error: Verification failed on /dev/{d.device}: {d.verify_errors} errors")
    end = started + timedelta(seconds=max(d.seconds for d in drives) + 2)
    for d in drives:
        if d.status == "Erased":
            lines.append(f"{ts(end)}  notice: [SUCCESS] Verified that /dev/{d.device} is empty.")
    lines += [
        "",
        "******************************** Error Summary *********************************",
        "!   Device | Pass Errors | Verifications Errors | Fdatasync I\\O Errors",
        "--------------------------------------------------------------------------------",
    ]
    for d in drives:
        flag = "!" if d.status != "Erased" else " "
        lines.append(f"{flag}{d.device:>9} | {0:>11} | {d.verify_errors:>20} | {0:>20}")
    lines += [
        "********************************************************************************",
        "",
        "********************************* Drive Status *********************************",
        "!   Device | Status | Thru-put | HH:MM:SS | Model/Serial Number",
        "--------------------------------------------------------------------------------",
    ]
    for d in drives:
        flag = "!" if d.status != "Erased" else " "
        h, rem = divmod(d.seconds, 3600)
        m, s = divmod(rem, 60)
        status = f" {d.status} " if d.status == "Erased" else d.status
        ident = f"{d.model[:16]}/{d.serial[:20]}"
        lines.append(f"{flag}{d.device:>9} |{status}| {d.throughput:>8} | {h:02d}:{m:02d}:{s:02d} | {ident}")
    flags = f"{rounds}R+{'B' if blank else 'NB'}+{VERIFY_CODES[verify]}"
    lines += [
        "--------------------------------------------------------------------------------",
        f"{ts(end)} Total Throughput {drives[0].throughput}, {method}, {flags}",
        "********************************************************************************",
        "",
    ]
    if all(d.status == "Erased" for d in drives):
        lines.append(f"{ts(end)}    info: Nwipe successfully completed. See summary table for details.")
    else:
        lines.append(
            f"{ts(end)}   error: Nwipe exited with errors, check the log & summary table for individual drive status."
        )
    return "\n".join(lines) + "\n"
