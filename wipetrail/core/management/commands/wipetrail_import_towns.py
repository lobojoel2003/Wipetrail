import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from wipetrail.core.models import Town


class Command(BaseCommand):
    help = (
        "Import towns from a CSV with columns name, region, country, latitude, longitude "
        "(country is optional). Existing towns keep their coordinates unless --update is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument("--update", action="store_true", help="Update coordinates of existing towns.")

    def handle(self, *args, csv_file, update=False, **options):
        path = Path(csv_file)
        if not path.exists():
            raise CommandError(f"{path} does not exist.")
        created = updated = skipped = 0
        default_country = settings.WIPETRAIL["DEFAULT_COUNTRY"]
        with path.open(newline="", encoding="utf-8-sig") as fh, transaction.atomic():
            reader = csv.DictReader(fh)
            missing = {"name", "latitude", "longitude"} - set(reader.fieldnames or [])
            if missing:
                raise CommandError(f"Missing columns: {', '.join(sorted(missing))}")
            for line, row in enumerate(reader, start=2):
                try:
                    lat, lon = float(row["latitude"]), float(row["longitude"])
                except (TypeError, ValueError):
                    self.stderr.write(f"line {line}: bad coordinates, skipped")
                    skipped += 1
                    continue
                if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not row["name"].strip():
                    skipped += 1
                    continue
                town, was_created = Town.objects.get_or_create(
                    name=row["name"].strip(),
                    region=(row.get("region") or "").strip(),
                    country=((row.get("country") or default_country).strip().upper())[:2],
                    defaults={"latitude": lat, "longitude": lon},
                )
                if was_created:
                    created += 1
                elif update and (town.latitude, town.longitude) != (lat, lon):
                    town.latitude, town.longitude = lat, lon
                    town.save(update_fields=["latitude", "longitude"])
                    updated += 1
        self.stdout.write(self.style.SUCCESS(f"{created} created, {updated} updated, {skipped} skipped."))
