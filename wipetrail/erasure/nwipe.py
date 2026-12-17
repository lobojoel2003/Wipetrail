"""Parser for nwipe log files.

nwipe writes a timestamped log and, at the end of each run, an error summary
and a drive status table::

    ********************************* Drive Status *********************************
    !   Device | Status | Thru-put | HH:MM:SS | Model/Serial Number
    --------------------------------------------------------------------------------
         sda   | Erased | 145 MB/s | 01:36:10 | Samsung SSD 860/S3Z2NB0K123456A
    --------------------------------------------------------------------------------
    [2026/12/17 02:49:06] Total Throughput 145 MB/s, DoD Short, 1R+B+VL
    ********************************************************************************

The parser is deliberately lenient: it reads every run in a file, takes full
drive identities from the ``Found /dev/...`` lines (the table truncates
them), and treats anything other than a clean ``Erased`` row as not erased.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, tzinfo

PASSED, FAILED, ABORTED = "passed", "failed", "aborted"

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_TS = r"\[(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})\]"
_LEVEL_LINE = re.compile(_TS + r"\s+(\w+):\s?(.*)$")
_VERSION = re.compile(r"\bnwipe (?:version )?(\d+\.\d+(?:\.\d+)?)\b")
_FOUND = re.compile(r"Found (/dev/\S+?),\s*(.*)$")
_INVOKE = re.compile(r"Invoking method '(.+?)' on (/dev/\S+)")
_TOTALS = re.compile(
    _TS
    + r"\s+Total Throughput\s+(?P<thru>.+?),\s*(?P<method>.+),\s*(?P<rounds>\d+)R\+(?P<blank>\w+)\+(?P<verify>\w+)\s*$"
)
_STATUS_ROW = re.compile(
    r"^(?P<flag>!)?\s*(?P<dev>[\w./-]+)\s*\|\s*(?P<status>[^|]*?)\s*\|\s*(?P<thru>[^|]*?)\s*\|"
    r"\s*(?P<h>\d+):(?P<m>\d{2}):(?P<s>\d{2})\s*\|\s?(?P<ident>.*?)\s*$"
)
_ERROR_ROW = re.compile(r"^(?P<flag>!)?\s*(?P<dev>[\w./-]+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*$")
_SIZE = re.compile(r"^\d+(?:\.\d+)?\s*[KMGTPE]?i?B$", re.IGNORECASE)

VERIFY_LABELS = {"VL": "last pass", "VA": "all passes", "NV": "none", "NOV": "none"}
BLANK_LABELS = {"B": True, "NB": False, "NOB": False}

# nwipe methods that only read the disk. They prove nothing was written.
VERIFY_ONLY_METHODS = {"verify zeros", "verify ones"}


@dataclass
class DriveIdentity:
    device: str
    bus: str = ""
    model: str = ""
    size: str = ""
    serial: str = ""


@dataclass
class DriveResult:
    device: str
    status: str
    result: str
    model: str = ""
    serial: str = ""
    bus: str = ""
    size: str = ""
    method: str = ""
    rounds: int | None = None
    blanking: bool | None = None
    verification: str = ""
    throughput: str = ""
    duration_seconds: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    pass_errors: int | None = None
    verify_errors: int | None = None
    sync_errors: int | None = None
    flagged: bool = False

    @property
    def passed(self) -> bool:
        return self.result == PASSED

    @property
    def verify_only(self) -> bool:
        return self.method.strip().lower() in VERIFY_ONLY_METHODS


@dataclass
class NwipeRun:
    drives: list[DriveResult] = field(default_factory=list)
    method: str = ""
    finished_at: datetime | None = None
    outcome: str = ""  # "completed", "aborted", "errors" or "" if the log ends early


@dataclass
class NwipeLog:
    version: str = ""
    runs: list[NwipeRun] = field(default_factory=list)
    identities: dict[str, DriveIdentity] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def drives(self) -> list[DriveResult]:
        return [d for run in self.runs for d in run.drives]

    @property
    def is_complete(self) -> bool:
        return bool(self.runs)


class NwipeParseError(ValueError):
    pass


def _short(dev: str) -> str:
    return dev.removeprefix("/dev/")


def _ts(value: str, tz: tzinfo | None) -> datetime:
    parsed = datetime.strptime(value, "%Y/%m/%d %H:%M:%S")
    return parsed.replace(tzinfo=tz) if tz else parsed


def _parse_found(dev: str, rest: str) -> DriveIdentity:
    parts = [p.strip() for p in rest.split(",")]
    ident = DriveIdentity(device=_short(dev))
    if parts and parts[-1].upper().startswith("S/N="):
        ident.serial = parts.pop()[4:].strip()
    if parts and _SIZE.match(parts[-1]):
        ident.size = parts.pop()
    if len(parts) >= 2:
        ident.bus = parts[0]
        ident.model = ", ".join(parts[1:])
    elif parts:
        ident.model = parts[0]
    return ident


def _result_for(status: str, flagged: bool, errors: tuple[int, int, int] | None) -> str:
    normalized = status.strip("- ").upper()
    if normalized == "UABORTED":
        return ABORTED
    if normalized != "ERASED" or flagged:
        return FAILED
    if errors and any(errors):
        return FAILED
    return PASSED


def parse(text: str, tz: tzinfo | None = None) -> NwipeLog:
    """Parse an nwipe log. ``tz`` is the timezone nwipe's clock was in.

    Raises :class:`NwipeParseError` if the text is not an nwipe log at all.
    """
    log = NwipeLog()
    methods: dict[str, str] = {}
    starts: dict[str, datetime] = {}
    errors: dict[str, tuple[int, int, int]] = {}
    pending: list[tuple[bool, str, str, str, int, str]] = []
    in_status = in_errors = False
    saw_nwipe = False

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = _ANSI.sub("", raw).rstrip()
        if not line:
            continue

        if not log.version and (m := _VERSION.search(line)):
            log.version = m.group(1)
            saw_nwipe = True

        if "Pass Errors" in line and "|" in line:
            in_errors, in_status = True, False
            errors = {}
            continue
        if "Thru-put" in line and "|" in line:
            in_status, in_errors = True, False
            pending = []
            continue
        if line.startswith("*"):
            in_errors = False
            continue

        if in_errors and (m := _ERROR_ROW.match(line)):
            errors[m.group("dev")] = (int(m.group(3)), int(m.group(4)), int(m.group(5)))
            continue
        if in_status and (m := _STATUS_ROW.match(line)):
            seconds = int(m.group("h")) * 3600 + int(m.group("m")) * 60 + int(m.group("s"))
            pending.append(
                (bool(m.group("flag")), m.group("dev"), m.group("status"), m.group("thru"), seconds, m.group("ident"))
            )
            continue

        if m := _TOTALS.match(line):
            saw_nwipe = True
            in_status = False
            finished = _ts(m.group(1), tz)
            method = m.group("method").strip()
            rounds = int(m.group("rounds"))
            blanking = BLANK_LABELS.get(m.group("blank").upper())
            verification = VERIFY_LABELS.get(m.group("verify").upper(), m.group("verify"))
            run = NwipeRun(method=method, finished_at=finished)
            for flagged, dev, status, thru, seconds, ident_text in pending:
                ident = log.identities.get(dev, DriveIdentity(device=dev))
                table_model, _, table_serial = ident_text.rpartition("/") if "/" in ident_text else (ident_text, "", "")
                errs = errors.get(dev)
                run.drives.append(
                    DriveResult(
                        device=dev,
                        status=status.strip(),
                        result=_result_for(status, flagged, errs),
                        model=ident.model or table_model.strip(),
                        serial=ident.serial or table_serial.strip(),
                        bus=ident.bus,
                        size=ident.size,
                        method=methods.get(dev, method),
                        rounds=rounds,
                        blanking=blanking,
                        verification=verification,
                        throughput=thru.strip(),
                        duration_seconds=seconds,
                        started_at=starts.get(dev),
                        finished_at=finished,
                        pass_errors=errs[0] if errs else None,
                        verify_errors=errs[1] if errs else None,
                        sync_errors=errs[2] if errs else None,
                        flagged=flagged,
                    )
                )
            log.runs.append(run)
            pending, errors = [], {}
            continue

        m = _LEVEL_LINE.match(line)
        if not m:
            continue
        saw_nwipe = True
        stamp, level, message = m.group(1), m.group(2).lower(), m.group(3)
        if found := _FOUND.search(message):
            ident = _parse_found(found.group(1), found.group(2))
            log.identities[ident.device] = ident
        elif invoke := _INVOKE.search(message):
            dev = _short(invoke.group(2))
            methods[dev] = invoke.group(1)
            starts[dev] = _ts(stamp, tz)
        elif "successfully completed" in message and log.runs:
            log.runs[-1].outcome = "completed"
        elif "aborted by the user" in message and log.runs:
            log.runs[-1].outcome = "aborted"
        elif "exited with errors" in message.lower() and log.runs:
            log.runs[-1].outcome = "errors"
        if level in {"error", "fatal", "sanity"} or "[FAILURE]" in message:
            log.warnings.append(f"[{stamp}] {level}: {message}")

    if not saw_nwipe:
        raise NwipeParseError("This does not look like an nwipe log.")
    return log
