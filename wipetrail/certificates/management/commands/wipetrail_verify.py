import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from wipetrail.certificates.services import verify_document


class Command(BaseCommand):
    help = "Verify a certificate PDF or JSON manifest against its signature and the records."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--json", action="store_true", help="Print the result as JSON.")

    def handle(self, *args, file, **options):
        try:
            data = Path(file).read_bytes()
        except OSError as exc:
            raise CommandError(str(exc)) from exc
        result = verify_document(data)
        if options["json"]:
            self.stdout.write(
                json.dumps(
                    {
                        "ok": result.ok,
                        "number": result.number,
                        "signature_valid": result.signature_valid,
                        "key_id": result.key_id,
                        "key_known": result.key_known,
                        "matches_record": result.matches_record,
                        "status": result.certificate.status if result.certificate else None,
                        "problems": result.problems,
                    },
                    indent=2,
                )
            )
        elif result.ok:
            self.stdout.write(
                self.style.SUCCESS(f"{result.number}: genuine, unchanged and valid (key {result.key_id}).")
            )
        else:
            self.stdout.write(self.style.ERROR(f"{result.number or file}: NOT verified"))
            for problem in result.problems:
                self.stdout.write(f"  - {problem}")
        if not result.ok:
            raise SystemExit(1)
