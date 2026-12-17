"""Create the two working roles. Coordinators can also manage donors,
certificates and wipe stations."""

from django.db import migrations


def create_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    batch_type, _ = ContentType.objects.get_or_create(app_label="core", model="batch")
    coordinate, _ = Permission.objects.get_or_create(
        content_type=batch_type,
        codename="coordinate",
        defaults={"name": "Can manage donors, certificates and wipe stations"},
    )
    Group.objects.get_or_create(name="Technician")
    coordinators, _ = Group.objects.get_or_create(name="Coordinator")
    coordinators.permissions.add(coordinate)


def remove_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name__in=["Technician", "Coordinator"]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(create_roles, remove_roles)]
