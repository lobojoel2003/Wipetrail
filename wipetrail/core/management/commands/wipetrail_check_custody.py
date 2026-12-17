from django.core.management.base import BaseCommand

from wipetrail.core.models import Device, verify_chain


class Command(BaseCommand):
    help = "Verify every device's custody hash chain. Exits non-zero if any chain is broken."

    def handle(self, *args, **options):
        broken = 0
        checked = 0
        for device in Device.objects.order_by("pk").iterator():
            checked += 1
            result = verify_chain(device)
            if not result.ok:
                broken += 1
                self.stdout.write(
                    self.style.ERROR(
                        f"{device.serial_number} ({device.batch_id}): event #{result.broken_seq}: {result.problem}"
                    )
                )
        if broken:
            self.stdout.write(self.style.ERROR(f"{broken} of {checked} custody chains are broken."))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(f"All {checked} custody chains are intact."))
