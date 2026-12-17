from django.core.management.base import BaseCommand, CommandError

from wipetrail.erasure.models import Station


class Command(BaseCommand):
    help = "Manage wipe stations: create (prints the token once), list, rotate or disable."

    def add_arguments(self, parser):
        sub = parser.add_subparsers(dest="action", required=True)
        create = sub.add_parser("create", help="Create a station and print its token.")
        create.add_argument("name")
        sub.add_parser("list", help="List stations.")
        rotate = sub.add_parser("rotate", help="Issue a new token for a station.")
        rotate.add_argument("name")
        disable = sub.add_parser("disable", help="Stop accepting a station's token.")
        disable.add_argument("name")

    def _get(self, name):
        try:
            return Station.objects.get(name=name)
        except Station.DoesNotExist as exc:
            raise CommandError(f"No station named '{name}'.") from exc

    def handle(self, *args, action, **options):
        if action == "create":
            if Station.objects.filter(name=options["name"]).exists():
                raise CommandError("A station with that name exists. Use 'rotate' for a new token.")
            _, token = Station.create_with_token(options["name"])
            self.stdout.write(token)
        elif action == "list":
            for s in Station.objects.all():
                seen = s.last_seen_at.isoformat() if s.last_seen_at else "never"
                state = "active" if s.is_active else "disabled"
                self.stdout.write(f"{s.name}\t{s.token_prefix}…\t{state}\tlast seen {seen}")
        elif action == "rotate":
            station = self._get(options["name"])
            token = station.set_new_token()
            station.is_active = True
            station.save()
            self.stdout.write(token)
        elif action == "disable":
            station = self._get(options["name"])
            station.is_active = False
            station.save(update_fields=["is_active"])
            self.stdout.write(f"Disabled {station.name}.")
