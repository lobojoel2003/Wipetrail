import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from wipetrail.certificates.signing import _load_pem, generate_private_key_pem


class Command(BaseCommand):
    help = "Generate an Ed25519 certificate signing key (PEM). Keep it secret and back it up."

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?", help="Where to write the key. Prints to stdout when omitted.")
        parser.add_argument("--force", action="store_true", help="Overwrite an existing file.")

    def handle(self, *args, path=None, force=False, **options):
        pem = generate_private_key_pem()
        key = _load_pem(pem, "generated key")
        if not path:
            self.stdout.write(pem.decode("ascii"), ending="")
            self.stderr.write(f"Key id {key.key_id}")
            return
        target = Path(path)
        if target.exists() and not force:
            raise CommandError(
                f"{target} exists. Use --force to replace it (certificates signed with it stay verifiable)."
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(pem)
        self.stdout.write(self.style.SUCCESS(f"Wrote {target} (key id {key.key_id})."))
        self.stdout.write(f"Set WIPETRAIL_SIGNING_KEY_FILE={target.resolve()}")
