import pytest
from django.db import connection

from wipetrail.core import services
from wipetrail.core.models import GENESIS_HASH, CustodyEvent, ImmutableRecordError, verify_chain

pytestmark = pytest.mark.django_db


def test_intake_starts_a_chain(device):
    (event,) = device.events.all()
    assert event.seq == 1
    assert event.kind == CustodyEvent.Kind.INTAKE
    assert event.prev_hash == GENESIS_HASH
    assert event.actor_name == "Sam Ortiz"
    assert verify_chain(device).ok


def test_events_link_to_the_previous_hash(device, technician):
    services.add_note(device, "Sticker damaged, serial read from BIOS", actor=technician)
    services.add_note(device, "Second note", actor=technician)
    events = list(device.events.order_by("seq"))
    assert [e.seq for e in events] == [1, 2, 3]
    assert events[1].prev_hash == events[0].hash
    assert events[2].prev_hash == events[1].hash
    result = verify_chain(device)
    assert result.ok and result.length == 3 and result.head == events[2].hash


def test_events_cannot_be_changed_or_deleted(device):
    event = device.events.first()
    event.summary = "something else"
    with pytest.raises(ImmutableRecordError):
        event.save()
    with pytest.raises(ImmutableRecordError):
        event.delete()


def test_tampering_in_the_database_is_detected(device, technician):
    services.add_note(device, "original", actor=technician)
    with connection.cursor() as cursor:
        cursor.execute("UPDATE core_custodyevent SET summary = 'forged' WHERE device_id = %s AND seq = 2", [device.pk])
    result = verify_chain(device)
    assert not result.ok
    assert result.broken_seq == 2
    assert "altered" in result.problem


def test_deleted_event_is_detected(device, technician):
    services.add_note(device, "one", actor=technician)
    services.add_note(device, "two", actor=technician)
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM core_custodyevent WHERE device_id = %s AND seq = 2", [device.pk])
    result = verify_chain(device)
    assert not result.ok
    assert result.broken_seq == 3


def test_editing_the_serial_keeps_old_events_valid(device, technician):
    services.update_device_details(device, actor=technician, serial_number="5CG1234XYA")
    assert device.events.last().kind == CustodyEvent.Kind.EDITED
    assert verify_chain(device).ok


def test_check_custody_command(device, technician, capsys):
    from django.core.management import call_command

    call_command("wipetrail_check_custody")
    assert "intact" in capsys.readouterr().out
    with connection.cursor() as cursor:
        cursor.execute("UPDATE core_custodyevent SET actor_name = 'Mallory' WHERE device_id = %s", [device.pk])
    with pytest.raises(SystemExit):
        call_command("wipetrail_check_custody")
