"""The parser is tested against logs captured from real nwipe runs."""

from datetime import datetime

import pytest

from wipetrail.erasure import nwipe
from wipetrail.erasure.samples import SampleDrive, nwipe_log

from .conftest import FIXTURES


def read(name: str) -> str:
    return (FIXTURES / "nwipe" / name).read_text()


def test_real_dod_short_run_with_verification():
    log = nwipe.parse(read("nwipe-0.33-dodshort-loop.log"))
    assert log.version == "0.33"
    assert len(log.runs) == 1
    run = log.runs[0]
    assert run.method == "DoD Short"
    assert run.outcome == "completed"
    (drive,) = run.drives
    assert drive.device == "loop0"
    assert drive.result == nwipe.PASSED
    assert drive.model == "Loopback device"
    assert drive.bus == "VIRT"
    assert drive.size == "67 MB"
    assert drive.verification == "last pass"
    assert drive.blanking is True
    assert drive.rounds == 1
    assert (drive.pass_errors, drive.verify_errors, drive.sync_errors) == (0, 0, 0)
    assert drive.started_at == datetime(2026, 12, 17, 2, 49, 3)
    assert drive.finished_at == datetime(2026, 12, 17, 2, 49, 6)


def test_real_multi_drive_run_verifying_all_passes():
    log = nwipe.parse(read("nwipe-0.33-prng-multi.log"))
    drives = log.drives
    assert [d.device for d in drives] == ["loop0", "loop1"]
    assert all(d.passed for d in drives)
    assert {d.verification for d in drives} == {"all passes"}
    assert {d.rounds for d in drives} == {2}
    assert {d.blanking for d in drives} == {False}
    assert log.identities["loop1"].size == "33 MB"


def test_real_zero_fill_without_verification_is_flagged():
    (drive,) = nwipe.parse(read("nwipe-0.33-zero-noverify.log")).drives
    assert drive.method == "Fill With Zeros"
    assert drive.verification == "none"
    assert drive.result == nwipe.PASSED  # nwipe says erased; Wipetrail decides if that is enough


def test_real_user_abort():
    log = nwipe.parse(read("nwipe-0.33-gutmann-aborted.log"))
    (drive,) = log.drives
    assert drive.status == "UABORTED"
    assert drive.flagged
    assert drive.result == nwipe.ABORTED
    assert log.runs[0].outcome == "aborted"


def test_failed_verification_is_a_failure_with_error_counts():
    text = nwipe_log(
        [
            SampleDrive(
                "sda", "WDC WD5000LPCX-24C6HT0", "WX51A1234567", "500 GB", "ATA", status="-FAILED-", verify_errors=12
            )
        ],
        started=datetime(2026, 1, 1, 8, 0),
    )
    log = nwipe.parse(text)
    (drive,) = log.drives
    assert drive.result == nwipe.FAILED
    assert drive.verify_errors == 12
    assert drive.serial == "WX51A1234567"
    assert log.runs[0].outcome == "errors"
    assert any("Verification failed" in w for w in log.warnings)


def test_full_serial_comes_from_found_line_not_truncated_table():
    long_serial = "S4ELNX0M1234567890ABCDEF"
    text = nwipe_log([SampleDrive("nvme0n1", "SAMSUNG MZVLB256HAHQ-000L7", long_serial)], started=datetime(2026, 1, 1))
    (drive,) = nwipe.parse(text).drives
    assert drive.serial == long_serial
    assert drive.model == "SAMSUNG MZVLB256HAHQ-000L7"


def test_errors_in_summary_make_an_erased_row_fail():
    text = read("nwipe-0.33-dodshort-loop.log").replace(
        "     loop0 |           0 |                    0 |", "     loop0 |           0 |                    3 |"
    )
    (drive,) = nwipe.parse(text).drives
    assert drive.result == nwipe.FAILED


def test_two_runs_in_one_file():
    first = read("nwipe-0.33-zero-noverify.log")
    second = read("nwipe-0.33-dodshort-loop.log")
    log = nwipe.parse(first + second)
    assert [r.method for r in log.runs] == ["Fill With Zeros", "DoD Short"]


def test_windows_line_endings_and_ansi_codes():
    text = read("nwipe-0.33-dodshort-loop.log").replace("\n", "\r\n").replace("Erased", "\x1b[32mErased\x1b[0m")
    (drive,) = nwipe.parse(text).drives
    assert drive.passed


def test_log_without_summary_has_no_drives():
    text = "\n".join(read("nwipe-0.33-dodshort-loop.log").splitlines()[:20])
    log = nwipe.parse(text)
    assert log.drives == []
    assert not log.is_complete


def test_not_an_nwipe_log():
    with pytest.raises(nwipe.NwipeParseError):
        nwipe.parse("hello world\nthis is a shopping list\n")


def test_verify_only_methods_are_recognised():
    text = nwipe_log([SampleDrive("sda", "X", "Y")], started=datetime(2026, 1, 1), method="Verify Zeros")
    (drive,) = nwipe.parse(text).drives
    assert drive.verify_only
