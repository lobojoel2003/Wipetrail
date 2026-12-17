from __future__ import annotations

from django import forms

from wipetrail.core.models import Device, normalize_serial

from .services import MANUAL_METHODS


class UploadLogForm(forms.Form):
    log_file = forms.FileField(required=False, label="nwipe log file")
    log_text = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "…or paste the log here"}),
        label="Log text",
    )

    def clean(self):
        data = super().clean()
        upload = data.get("log_file")
        if upload:
            if upload.size > 16 * 1024 * 1024:
                raise forms.ValidationError("That file is larger than 16 MB.")
            data["text"] = upload.read().decode("utf-8", "replace")
            data["name"] = upload.name
        elif (data.get("log_text") or "").strip():
            data["text"] = data["log_text"]
            data["name"] = "pasted log"
        else:
            raise forms.ValidationError("Choose a log file or paste the log text.")
        return data


class ManualSanitizationForm(forms.Form):
    method = forms.ChoiceField(choices=[(k, v[0]) for k, v in MANUAL_METHODS.items()])
    drive_serial = forms.CharField(max_length=100, required=False, label="Drive serial")
    drive_model = forms.CharField(max_length=150, required=False, label="Drive model")
    witness = forms.CharField(max_length=150, required=False, help_text="Who else saw it done (recommended).")
    note = forms.CharField(max_length=300, required=False)

    def clean(self):
        data = super().clean()
        if not data.get("drive_serial") and not data.get("drive_model"):
            raise forms.ValidationError("Give the drive's serial number (or at least its model).")
        return data


class AttachSessionForm(forms.Form):
    serial = forms.CharField(max_length=100, label="Device serial number")

    def clean_serial(self):
        serial = normalize_serial(self.cleaned_data["serial"])
        matches = list(Device.objects.filter(serial_number=serial).exclude(status__in=Device.TERMINAL_STATUSES)[:2])
        if not matches:
            raise forms.ValidationError("No open device has that serial number. Scan it into a batch first.")
        if len(matches) > 1:
            raise forms.ValidationError(
                "More than one open device has that serial. Attach from the device page instead."
            )
        self.device = matches[0]
        return serial


class StationForm(forms.Form):
    name = forms.CharField(max_length=100, help_text="e.g. 'Bench 2' or 'Blue USB stick'")
