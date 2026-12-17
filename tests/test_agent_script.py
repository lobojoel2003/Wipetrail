"""Run the real shell agent against a live server, with a fake /sys and /proc."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from wipetrail.core import services
from wipetrail.core.models import Batch, Device, Donor
from wipetrail.erasure.models import Station

from .conftest import good_log

AGENT = Path(__file__).resolve().parent.parent / "agent" / "wipetrail-agent"

SHELLS = [s for s in ("dash", "bash") if shutil.which(s)]
if shutil.which("busybox"):
    SHELLS.append("busybox")


def make_sysroot(root: Path, serial: str, server: str, token: str) -> Path:
    dmi = root / "sys/class/dmi/id"
    dmi.mkdir(parents=True)
    (dmi / "product_serial").write_text(serial + "\n")
    (dmi / "sys_vendor").write_text("LENOVO\n")
    (dmi / "product_name").write_text("20L5CTO1WW\n")
    (dmi / "product_version").write_text("ThinkPad T480\n")
    (root / "proc").mkdir()
    (root / "proc/cpuinfo").write_text("processor\t: 0\nmodel name\t: Intel(R) Core(TM) i5-8350U CPU @ 1.70GHz\n")
    (root / "proc/meminfo").write_text("MemTotal:        7979432 kB\n")
    (root / "proc/cmdline").write_text(f"BOOT_IMAGE=/boot/shredos wipetrail_server={server} wipetrail_token={token}\n")
    bat = root / "sys/class/power_supply/BAT0"
    bat.mkdir(parents=True)
    (bat / "energy_full").write_text("45000000\n")
    (bat / "energy_full_design").write_text("57000000\n")
    (bat / "cycle_count").write_text("312\n")
    disk = root / "sys/block/nvme0n1"
    (disk / "device").mkdir(parents=True)
    (disk / "queue").mkdir()
    (disk / "device/model").write_text("SAMSUNG MZVLB256HAHQ-000L7\n")
    (disk / "device/serial").write_text("S4ELNX0M123456\n")
    (disk / "size").write_text("500118192\n")
    (disk / "queue/rotational").write_text("0\n")
    (disk / "removable").write_text("0\n")
    (root / "exported").mkdir()
    return root


def run_agent(shell: str, args: list[str], sysroot: Path, state: Path, extra_path: Path | None = None, env_extra=None):
    env = {
        "PATH": (f"{extra_path}:" if extra_path else "") + os.environ.get("PATH", "/usr/bin:/bin"),
        "WIPETRAIL_SYSROOT": str(sysroot),
        "WIPETRAIL_STATE_DIR": str(state),
        "WIPETRAIL_USE_TOOLS": "0",
        "WIPETRAIL_SETTLE_SECONDS": "0",
        "WIPETRAIL_CONF": "/nonexistent",
        **(env_extra or {}),
    }
    command = ["busybox", "sh", str(AGENT), *args] if shell == "busybox" else [shell, str(AGENT), *args]
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)


def test_version_and_help():
    out = subprocess.run(["sh", str(AGENT), "version"], capture_output=True, text=True, check=True).stdout.strip()
    from wipetrail import __version__

    assert out == __version__
    assert "wrap -- CMD" in subprocess.run(["sh", str(AGENT), "help"], capture_output=True, text=True).stdout


@pytest.mark.parametrize("shell", SHELLS)
def test_hwinfo_is_valid_json(shell, tmp_path):
    root = make_sysroot(tmp_path / "root", "PF1TEST9", "http://127.0.0.1:9", "wts_x")
    result = run_agent(shell, ["hwinfo"], root, tmp_path / "state")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["system_serial"] == "PF1TEST9"
    assert data["system_product"] == "ThinkPad T480"
    hw = data["hardware"]
    assert hw["ram_mb"] == 7792
    assert hw["batteries"][0]["health_pct"] == 78.9
    assert hw["disks"][0]["serial"] == "S4ELNX0M123456"
    assert hw["disks"][0]["rotational"] is False


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("shell", SHELLS)
def test_agent_uploads_a_finished_log(shell, live_server, tmp_path):
    donor = Donor.objects.create(name=f"Donor {shell}")
    batch = services.create_batch(donor=donor)
    device, _ = services.add_device(batch, "PF1AGENT")
    station, token = Station.create_with_token(f"Stick {shell}")
    root = make_sysroot(tmp_path / "root", "pf1agent", live_server.url, token)
    (root / "exported" / "nwipe_log_20261201-090000.txt").write_text(good_log())
    (root / "exported" / "notes.txt").write_text("not a log")

    extra_path, env_extra = None, {}
    if shell == "busybox":
        # Exercise the busybox wget code path, as on a minimal ShredOS image.
        extra_path = tmp_path / "bin"
        extra_path.mkdir()
        (extra_path / "wget").symlink_to(shutil.which("busybox"))
        env_extra = {"WIPETRAIL_HTTP": "wget"}

    result = run_agent(shell, ["once"], root, tmp_path / "state", extra_path, env_extra)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ready to wipe" in result.stdout
    assert "Data sanitized" in result.stdout
    device.refresh_from_db()
    assert device.status == Device.Status.ERASED
    assert device.hardware_reports.get().battery_health_pct == 78.9
    session = device.wipe_sessions.get()
    assert session.station == station
    assert session.agent_version
    assert session.log_name == "nwipe_log_20261201-090000.txt"

    again = run_agent(shell, ["once"], root, tmp_path / "state", extra_path, env_extra)
    assert "Data sanitized" not in again.stdout  # nothing new to send
    assert Batch.objects.get(pk=batch.pk).devices.get().drive_wipes.count() == 1


@pytest.mark.django_db(transaction=True)
def test_agent_reports_a_rejected_token(live_server, tmp_path):
    root = make_sysroot(tmp_path / "root", "X", live_server.url, "wts_wrong")
    result = run_agent("sh", ["hello"], root, tmp_path / "state")
    assert result.returncode == 2
    assert "rejected" in result.stdout


def test_agent_without_configuration_fails_clearly(tmp_path):
    root = tmp_path / "root"
    (root / "proc").mkdir(parents=True)
    (root / "proc/cmdline").write_text("quiet\n")
    result = run_agent("sh", ["once"], root, tmp_path / "state")
    assert result.returncode == 1
    assert "no server configured" in result.stderr
