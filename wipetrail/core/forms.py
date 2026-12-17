from __future__ import annotations

from django import forms
from django.conf import settings

from . import grading
from .models import Batch, Device, Donor, Town, normalize_serial


class DonorForm(forms.ModelForm):
    class Meta:
        model = Donor
        fields = ["name", "contact_name", "contact_email", "contact_phone", "address", "notes"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3}), "notes": forms.Textarea(attrs={"rows": 3})}


class BatchForm(forms.ModelForm):
    class Meta:
        model = Batch
        fields = ["donor", "pickup_date", "pickup_site", "expected_devices", "notes"]
        widgets = {
            "pickup_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }


class DeviceForm(forms.ModelForm):
    class Meta:
        model = Device
        fields = ["serial_number", "asset_tag", "kind", "make", "model", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def clean_serial_number(self):
        serial = normalize_serial(self.cleaned_data["serial_number"])
        clash = Device.objects.filter(batch=self.instance.batch, serial_number=serial).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("Another device in this batch already has that serial number.")
        return serial


class AddDeviceForm(forms.Form):
    serial = forms.CharField(max_length=100, label="Serial number")
    make = forms.CharField(max_length=100, required=False)
    model = forms.CharField(max_length=150, required=False)
    kind = forms.ChoiceField(choices=Device.Kind.choices, initial=Device.Kind.LAPTOP)
    asset_tag = forms.CharField(max_length=100, required=False, label="Donor asset tag")


class NoteForm(forms.Form):
    text = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), max_length=2000, label="Note")


CHECK_CHOICES = [(grading.PASS, "Pass"), (grading.FAIL, "Fail"), (grading.NOT_APPLICABLE, "N/A")]


class HardwareTestForm(forms.Form):
    cosmetic = forms.TypedChoiceField(
        choices=sorted(grading.COSMETIC_LEVELS.items()), coerce=int, initial=2, label="Cosmetic condition"
    )
    ram_mb = forms.IntegerField(min_value=0, required=False, label="Memory (MB)")
    battery_health_pct = forms.FloatField(min_value=0, max_value=150, required=False, label="Battery health (%)")
    has_battery = forms.BooleanField(required=False, initial=True, label="Has a battery")
    grade = forms.ChoiceField(
        choices=[("", "Use the suggested grade"), *Device.Grade.choices], required=False, label="Grade"
    )
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key, label in grading.CHECKS.items():
            self.fields[f"check_{key}"] = forms.ChoiceField(
                choices=CHECK_CHOICES, initial=grading.PASS, label=label, widget=forms.RadioSelect
            )

    def check_fields(self):
        return [self[f"check_{key}"] for key in grading.CHECKS]

    def checks(self) -> dict[str, str]:
        return {key: self.cleaned_data[f"check_{key}"] for key in grading.CHECKS}

    def measurements(self) -> grading.Measurements:
        return grading.Measurements(
            ram_mb=self.cleaned_data.get("ram_mb"),
            battery_health_pct=self.cleaned_data.get("battery_health_pct"),
            has_battery=self.cleaned_data.get("has_battery", True),
            cosmetic=self.cleaned_data["cosmetic"],
            checks=self.checks(),
        )


class HandoffForm(forms.Form):
    town = forms.CharField(
        max_length=200,
        label="Town",
        help_text="Start typing to pick a known town, or add a new one below.",
        widget=forms.TextInput(attrs={"list": "town-options", "autocomplete": "off"}),
    )
    new_region = forms.CharField(max_length=80, required=False, label="State or region")
    new_country = forms.CharField(max_length=2, required=False, label="Country code")
    latitude = forms.FloatField(min_value=-90, max_value=90, required=False)
    longitude = forms.FloatField(min_value=-180, max_value=180, required=False)
    partner = forms.CharField(max_length=200, required=False, label="Partner organization")
    recipient_reference = forms.CharField(
        max_length=100,
        required=False,
        label="Recipient reference",
        help_text="An anonymous ID from your intake system. Never a name or street address.",
    )
    handed_off_at = forms.DateTimeField(
        required=False, label="Handed off at", widget=forms.DateTimeInput(attrs={"type": "datetime-local"})
    )
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def clean(self):
        data = super().clean()
        label = (data.get("town") or "").strip()
        if not label:
            return data
        town = find_town(label)
        if town is None:
            name, _, region = label.partition(",")
            region = (data.get("new_region") or region).strip()
            if data.get("latitude") is None or data.get("longitude") is None:
                raise forms.ValidationError(
                    f"'{label}' is a new town. Add its latitude and longitude "
                    "(or use your location) so it can be mapped."
                )
            town, _ = Town.objects.get_or_create(
                name=name.strip(),
                region=region,
                country=(data.get("new_country") or settings.WIPETRAIL["DEFAULT_COUNTRY"]).upper()[:2],
                defaults={"latitude": data["latitude"], "longitude": data["longitude"]},
            )
        data["town_obj"] = town
        return data


def find_town(label: str) -> Town | None:
    name, _, region = label.partition(",")
    towns = Town.objects.filter(name__iexact=name.strip())
    if region.strip():
        towns = towns.filter(region__iexact=region.strip())
    return towns.first() if towns.count() == 1 or region.strip() else None


class RecycleForm(forms.Form):
    recycler = forms.CharField(
        max_length=200, required=False, label="Recycler", help_text="e.g. a certified e-waste partner"
    )
    reason = forms.CharField(max_length=300, required=False, label="Why it cannot be reused")


class TownForm(forms.ModelForm):
    class Meta:
        model = Town
        fields = ["name", "region", "country", "latitude", "longitude"]
