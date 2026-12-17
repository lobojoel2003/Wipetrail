from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from wipetrail.core import services
from wipetrail.core.models import Batch, Donor, Town
from wipetrail.erasure.models import Station
from wipetrail.erasure.samples import SampleDrive, nwipe_log

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def technician(db) -> User:
    user = User.objects.create_user("tech", password="pw-tech-123", first_name="Sam", last_name="Ortiz")
    user.groups.add(Group.objects.get(name="Technician"))
    return user


@pytest.fixture
def coordinator(db) -> User:
    user = User.objects.create_user("coord", password="pw-coord-123", first_name="Avery", last_name="Johnson")
    user.groups.add(Group.objects.get(name="Coordinator"))
    return user


@pytest.fixture
def tech_client(technician):
    client = Client()
    client.force_login(technician)
    return client


@pytest.fixture
def coord_client(coordinator):
    client = Client()
    client.force_login(coordinator)
    return client


@pytest.fixture
def donor(db) -> Donor:
    return Donor.objects.create(name="Northwind Logistics", address="1 Harbor Way, Durham, NC")


@pytest.fixture
def batch(donor, coordinator) -> Batch:
    return services.create_batch(donor=donor, actor=coordinator, pickup_site="HQ")


@pytest.fixture
def device(batch, technician):
    device, _ = services.add_device(batch, "5cg 1234 xyz", actor=technician, make="HP", model="EliteBook 840 G6")
    return device


@pytest.fixture
def town(db) -> Town:
    return Town.objects.create(name="Durham", region="NC", country="US", latitude=35.994, longitude=-78.8986)


@pytest.fixture
def station(db) -> tuple[Station, str]:
    return Station.create_with_token("Bench 1")


def good_log(
    serial: str = "S4ELNX0M123456", *, status: str = "Erased", verify: str = "last", method="PRNG Stream"
) -> str:
    return nwipe_log(
        [
            SampleDrive(
                "nvme0n1",
                "SAMSUNG MZVLB256HAHQ-000L7",
                serial,
                "256 GB",
                "NVME",
                status=status,
                seconds=1500,
                verify_errors=5 if status != "Erased" else 0,
            )
        ],
        started=datetime(2026, 12, 1, 9, 0, 0),
        verify=verify,
        method=method,
    )


@pytest.fixture
def make_log():
    return good_log


def sanitize(device, actor=None):
    """Erase a device's drive through the real ingestion path."""
    from wipetrail.erasure import services as erasure
    from wipetrail.erasure.models import WipeSession

    erasure.ingest_log(good_log(f"DRV{device.pk:011d}"), source=WipeSession.Source.UPLOAD, user=actor, device=device)
    device.refresh_from_db()
    return device
