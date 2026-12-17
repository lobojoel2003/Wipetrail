"""Load a realistic demo: three donors, batches at every stage, real-format
nwipe logs, handoffs across North Carolina and a signed certificate."""

from __future__ import annotations

import random
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from wipetrail.core import grading, services
from wipetrail.core.models import Batch, Donor, HardwareReport, Town
from wipetrail.erasure import services as erasure
from wipetrail.erasure.models import Station, WipeSession
from wipetrail.erasure.samples import SampleDrive, nwipe_log

TOWNS = [
    ("Durham", "NC", 35.9940, -78.8986),
    ("Raleigh", "NC", 35.7796, -78.6382),
    ("Chapel Hill", "NC", 35.9132, -79.0558),
    ("Greensboro", "NC", 36.0726, -79.7920),
    ("Rocky Mount", "NC", 35.9382, -77.7905),
    ("Wilson", "NC", 35.7212, -77.9155),
    ("Henderson", "NC", 36.3296, -78.3992),
    ("Sanford", "NC", 35.4799, -79.1803),
    ("Goldsboro", "NC", 35.3849, -77.9928),
    ("Burlington", "NC", 36.0957, -79.4378),
    ("Oxford", "NC", 36.3107, -78.5911),
    ("Roxboro", "NC", 36.3938, -78.9829),
    ("Smithfield", "NC", 35.5085, -78.3394),
    ("Louisburg", "NC", 36.0990, -78.3011),
    ("Warrenton", "NC", 36.3985, -78.1553),
    ("Fayetteville", "NC", 35.0527, -78.8784),
]
TOWN_WEIGHTS = [14, 11, 6, 5, 6, 5, 5, 3, 3, 3, 4, 3, 2, 3, 3, 2]

MODELS = [
    ("Dell", "Latitude 5490", "dell", ("SK hynix PC401 NVMe 256GB", "NVME", "256 GB")),
    ("Dell", "Latitude 7400", "dell", ("TOSHIBA KBG40ZNS256G NVMe", "NVME", "256 GB")),
    ("Lenovo", "ThinkPad T480", "lenovo", ("SAMSUNG MZVLB256HAHQ-000L7", "NVME", "256 GB")),
    ("Lenovo", "ThinkPad T14 Gen 1", "lenovo", ("WDC PC SN520 SDAPNUW-256G", "NVME", "256 GB")),
    ("HP", "EliteBook 840 G6", "hp", ("INTEL SSDPEKKF256G8L", "NVME", "256 GB")),
    ("HP", "ProBook 450 G7", "hp", ("Micron 2200 NVMe 512GB", "NVME", "512 GB")),
    ("Lenovo", "ThinkPad X1 Carbon Gen 7", "lenovo", ("SAMSUNG MZVLB512HBJQ-000L7", "NVME", "512 GB")),
    ("Dell", "Latitude E7470", "dell", ("SAMSUNG SSD PM871b 2.5 7mm 256GB", "ATA", "256 GB")),
]
PARTNERS = ["Durham Public Schools", "Wake County Libraries", "Kramden Family Program", "Habitat Homeowners", ""]

ALPHANUM = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"


def system_serial(rng: random.Random, style: str) -> str:
    if style == "dell":
        return "".join(rng.choice(ALPHANUM) for _ in range(7))
    if style == "lenovo":
        return "PF" + "".join(rng.choice(ALPHANUM) for _ in range(6))
    return "5CG" + "".join(rng.choice("0123456789") for _ in range(4)) + "".join(rng.choice(ALPHANUM) for _ in range(3))


def drive_serial(rng: random.Random, model: str) -> str:
    prefix = {"SAMSUNG": "S4", "SK": "MJ", "TOSHIBA": "Y9", "WDC": "1943", "INTEL": "PHAB", "Micron": "2010"}.get(
        model.split()[0], "SN"
    )
    return prefix + "".join(rng.choice(ALPHANUM) for _ in range(14 - len(prefix)))


@contextmanager
def clock(at: datetime):
    with mock.patch("django.utils.timezone.now", return_value=at):
        yield


class Command(BaseCommand):
    help = "Load demo data: donors, batches at every stage, wipe logs, handoffs and a signed certificate."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="wipetrail-demo", help="Password for the demo users.")
        parser.add_argument("--seed", type=int, default=7)
        parser.add_argument("--force", action="store_true", help="Load even if donors already exist.")

    def handle(self, *args, password, seed, force, **options):
        if Donor.objects.exists() and not force:
            raise CommandError("The database already has data. Use --force to add the demo anyway.")
        rng = random.Random(seed)
        with transaction.atomic():
            users = self._users(password)
            stations = [
                Station.create_with_token(name)[0]
                for name in ("Bench 1", "Bench 2")
                if not Station.objects.filter(name=name).exists()
            ]
            stations = stations or list(Station.objects.all()[:2])
            towns = [
                Town.objects.get_or_create(name=n, region=r, country="US", defaults={"latitude": la, "longitude": lo})[
                    0
                ]
                for n, r, la, lo in TOWNS
            ]
            now = timezone.now().replace(microsecond=0)
            self.now = now
            # Pickups happen mid-morning local time.
            morning = timezone.localtime(now).replace(hour=9, minute=40, second=0)
            first = self._batch(
                rng,
                users,
                stations,
                towns,
                donor=("Northwind Logistics", "Facilities IT, 4100 Emperor Blvd, Durham, NC", "Dana Whitfield"),
                site="Northwind regional office, Morrisville",
                picked_up=morning - timedelta(days=52),
                count=24,
                finish=1.0,
                certify=True,
            )
            self._batch(
                rng,
                users,
                stations,
                towns,
                donor=("Bluegrass Credit Union", "220 Fayetteville St, Raleigh, NC", "Marcus Bell"),
                site="Downtown branch",
                picked_up=morning - timedelta(days=16),
                count=16,
                finish=0.45,
                certify=False,
            )
            self._batch(
                rng,
                users,
                stations,
                towns,
                donor=("Pinecrest Engineering", "18 Research Dr, Chapel Hill, NC", "Priya Raman"),
                site="Pinecrest HQ loading dock",
                picked_up=morning - timedelta(days=1),
                count=6,
                finish=0.0,
                certify=False,
                keep_open=True,
                expected=14,
            )
            # A log from a machine nobody scanned in, waiting in the inbox.
            with clock(now - timedelta(hours=3)):
                erasure.ingest_log(
                    nwipe_log(
                        [
                            SampleDrive(
                                "sda",
                                "ST500LM021-1KJ152",
                                drive_serial(rng, "ST"),
                                "500 GB",
                                "ATA",
                                seconds=5400,
                                throughput="98 MB/s",
                            )
                        ],
                        started=timezone.localtime() - timedelta(hours=2),
                        method="DoD Short",
                    ),
                    source=WipeSession.Source.AGENT,
                    station=stations[1],
                    system_serial="TOBEFILLEDBYO.E.M.",
                    system_vendor="To Be Filled By O.E.M.",
                    system_product="Desktop",
                )
        self.stdout.write(self.style.SUCCESS(f"Demo loaded. Certificate {first} issued."))
        self.stdout.write(f"Sign in as 'coordinator' or 'technician' with password '{password}'.")

    def _users(self, password: str):
        user_model = get_user_model()
        out = {}
        for username, first, last, group in (
            ("coordinator", "Avery", "Johnson", "Coordinator"),
            ("technician", "Sam", "Ortiz", "Technician"),
        ):
            user, _ = user_model.objects.get_or_create(
                username=username, defaults={"first_name": first, "last_name": last}
            )
            user.set_password(password)
            user.is_staff = group == "Coordinator"
            user.save()
            user.groups.add(Group.objects.get(name=group))
            out[group] = user
        return out

    def _batch(
        self,
        rng,
        users,
        stations,
        towns,
        *,
        donor,
        site,
        picked_up,
        count,
        finish,
        certify,
        keep_open=False,
        expected=None,
    ):
        name, address, contact = donor
        donor_obj, _ = Donor.objects.get_or_create(
            name=name,
            defaults={
                "address": address,
                "contact_name": contact,
                "contact_email": f"{contact.split()[0].lower()}@{name.split()[0].lower()}.example",
            },
        )
        coordinator, tech = users["Coordinator"], users["Technician"]
        with clock(picked_up):
            batch = services.create_batch(
                donor=donor_obj,
                actor=coordinator,
                pickup_date=timezone.localdate(picked_up),
                pickup_site=site,
                expected_devices=expected or count,
            )
        fleet = rng.sample(MODELS, k=3)
        devices = []
        for i in range(count):
            make, model, style, drive = fleet[i % len(fleet)]
            at = picked_up + timedelta(hours=4, minutes=2 * i)
            with clock(at):
                device, _ = services.add_device(
                    batch, system_serial(rng, style), actor=tech, make=make, model=model, received_at=at
                )
            devices.append((device, drive))
        if keep_open:
            return batch
        with clock(picked_up + timedelta(hours=5)):
            services.close_intake(batch, actor=coordinator)

        processed = round(count * max(finish, 0.75 if finish else 0))
        for i, (device, (drive_model, bus, size)) in enumerate(devices):
            day = picked_up + timedelta(days=2 + i // 6, hours=(i % 6), minutes=20)
            station = stations[i % len(stations)]
            if finish < 1.0 and i >= processed:
                if i == processed:
                    # Booted the stick, wipe still running.
                    with clock(day):
                        erasure.agent_checkin(
                            station,
                            system_serial=device.serial_number,
                            hardware=self._hardware(rng, model=device.model),
                        )
                continue
            failing = finish < 1.0 and i == processed - 1
            hardware = self._hardware(rng, model=device.model)
            with clock(day):
                erasure.agent_checkin(station, system_serial=device.serial_number, hardware=hardware)
            drives = [
                SampleDrive(
                    "nvme0n1" if bus == "NVME" else "sda",
                    drive_model,
                    drive_serial(rng, drive_model),
                    size,
                    bus,
                    seconds=rng.randint(900, 2400),
                    throughput=f"{rng.randint(280, 1450)} MB/s",
                )
            ]
            if failing:
                drives[0].status = "-FAILED-"
                drives[0].verify_errors = 128
            started = timezone.localtime(day + timedelta(minutes=2))
            done = day + timedelta(seconds=drives[0].seconds + 240)
            with clock(done):
                erasure.ingest_log(
                    nwipe_log(drives, started=started, method="PRNG Stream" if i % 3 else "DoD Short"),
                    source=WipeSession.Source.AGENT,
                    station=station,
                    system_serial=device.serial_number,
                    system_vendor=device.make,
                    system_product=device.model,
                    hardware=hardware,
                    log_name=f"nwipe_log_{started:%Y%m%d-%H%M%S}.txt",
                    agent_version="1.0.0",
                )
            device.refresh_from_db()
            if not device.is_sanitized:
                continue
            graded_at = done + timedelta(days=1, hours=1)
            with clock(graded_at):
                if finish < 1.0 and i % 4 == 3:
                    continue  # erased, waiting for the bench test
                if i in (5, 17):
                    services.recycle(
                        device, actor=tech, recycler="Triangle E-Cycle (R2 certified)", reason="Cracked motherboard"
                    )
                    continue
                checks = dict.fromkeys(grading.CHECKS, grading.PASS)
                cosmetic = rng.choice([1, 1, 2, 2, 2, 3])
                if rng.random() < 0.15:
                    checks["webcam"] = grading.FAIL
                agent = device.hardware_reports.filter(source=HardwareReport.Source.AGENT).first()
                m = grading.Measurements(
                    ram_mb=agent.ram_mb,
                    battery_health_pct=agent.battery_health_pct,
                    smart_ok=agent.smart_ok,
                    cosmetic=cosmetic,
                    checks=checks,
                )
                suggestion = grading.suggest_grade(m)
                report = HardwareReport.objects.create(
                    device=device,
                    source=HardwareReport.Source.TECHNICIAN,
                    created_by=tech,
                    cpu=agent.cpu,
                    ram_mb=m.ram_mb,
                    battery_health_pct=m.battery_health_pct,
                    battery_cycles=agent.battery_cycles,
                    storage=agent.storage,
                    smart_ok=m.smart_ok,
                    checks=checks,
                    cosmetic=cosmetic,
                    suggested_grade=suggestion.grade,
                    reasons=suggestion.reasons,
                )
                if suggestion.is_fail:
                    continue
                services.grade_device(device, report, suggestion.grade, actor=tech)
            if finish < 1.0 and i % 3 == 0:
                continue  # graded, waiting for a family
            handed = graded_at + timedelta(days=rng.randint(3, 20), hours=rng.randint(0, 6))
            if handed > self.now - timedelta(hours=2):
                handed = self.now - timedelta(hours=rng.randint(2, 30))
            if handed <= graded_at:
                continue  # graded too recently: still waiting for a family
            town = rng.choices(towns, weights=TOWN_WEIGHTS, k=1)[0]
            with clock(handed):
                services.hand_off(
                    device,
                    town=town,
                    actor=coordinator,
                    partner=rng.choice(PARTNERS),
                    recipient_reference=f"FAM-{rng.randint(1000, 9999)}",
                    handed_off_at=handed,
                )
        if certify:
            from wipetrail.certificates.services import issue_certificate

            last = max(d.events.order_by("-occurred_at").first().occurred_at for d, _ in devices)
            with clock(last + timedelta(days=1)):
                return issue_certificate(Batch.objects.get(pk=batch.pk), actor=coordinator).number
        return batch

    @staticmethod
    def _hardware(rng: random.Random, model: str) -> dict:
        ram = rng.choice([8192, 8192, 16384, 4096, 8192, 16384])
        health = round(rng.uniform(46, 97), 1)
        cpu = rng.choice(
            [
                "Intel(R) Core(TM) i5-8350U CPU @ 1.70GHz",
                "Intel(R) Core(TM) i5-10310U CPU @ 1.70GHz",
                "Intel(R) Core(TM) i7-8665U CPU @ 1.90GHz",
                "AMD Ryzen 5 PRO 4650U with Radeon Graphics",
            ]
        )
        return {
            "cpu": cpu,
            "cpu_cores": 8,
            "ram_mb": ram,
            "chassis_type": "10",
            "batteries": [{"name": "BAT0", "health_pct": health, "cycles": rng.randint(40, 900)}],
            "disks": [{"name": "nvme0n1", "smart": "PASSED", "rotational": False}],
        }
