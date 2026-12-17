"""A-to-C grading from a short hardware test.

The agent measures what a machine can report about itself (memory, battery
wear, SMART health); the technician adds what only a person can check
(screen, keyboard, Wi-Fi, cosmetic wear). The rules below turn both into a
suggested grade with plain-language reasons. Thresholds live in
``settings.WIPETRAIL["GRADING"]``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.conf import settings

PASS, FAIL, NOT_APPLICABLE = "pass", "fail", "na"

# Checks a recipient cannot work around: failing one means repair or recycle.
ESSENTIAL_CHECKS = {
    "powers_on": "Powers on and boots",
    "screen": "Screen (no dead areas or cracks)",
    "keyboard": "Keyboard",
    "wifi": "Wi-Fi",
}
MINOR_CHECKS = {
    "touchpad": "Touchpad or mouse",
    "webcam": "Webcam",
    "audio": "Speakers and microphone",
    "usb_ports": "USB ports",
    "charger": "Charger included and working",
}
CHECKS = {**ESSENTIAL_CHECKS, **MINOR_CHECKS}

COSMETIC_LEVELS = {
    1: "Like new",
    2: "Light wear",
    3: "Heavy wear",
    4: "Damaged case",
}

FAIL_GRADE = "fail"


@dataclass(frozen=True)
class Measurements:
    ram_mb: int | None = None
    battery_health_pct: float | None = None
    has_battery: bool = True
    smart_ok: bool | None = None
    cosmetic: int | None = None
    checks: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GradeSuggestion:
    grade: str
    reasons: list[str]

    @property
    def is_fail(self) -> bool:
        return self.grade == FAIL_GRADE


def _rules() -> dict[str, dict[str, float]]:
    return settings.WIPETRAIL["GRADING"]


def _shortfalls(m: Measurements, grade: str, rules: dict[str, float]) -> list[str]:
    reasons = []
    if m.ram_mb is not None and m.ram_mb < rules["min_ram_mb"]:
        reasons.append(
            f"{m.ram_mb / 1024:.1f} GB memory is below {rules['min_ram_mb'] / 1024:.1f} GB for grade {grade}"
        )
    if m.has_battery and m.battery_health_pct is not None and m.battery_health_pct < rules["min_battery_pct"]:
        reasons.append(
            f"battery holds {m.battery_health_pct:.0f}% of its design capacity "
            f"(grade {grade} needs {rules['min_battery_pct']:.0f}%)"
        )
    if m.cosmetic is not None and m.cosmetic > rules["max_cosmetic"]:
        reasons.append(f"cosmetic condition is '{COSMETIC_LEVELS.get(m.cosmetic, m.cosmetic)}'")
    minor_failures = [CHECKS[k] for k in MINOR_CHECKS if m.checks.get(k) == FAIL]
    if len(minor_failures) > rules.get("max_minor_failures", 0):
        reasons.append("failed: " + ", ".join(minor_failures))
    return reasons


def suggest_grade(m: Measurements) -> GradeSuggestion:
    essential_failures = [label for key, label in ESSENTIAL_CHECKS.items() if m.checks.get(key) == FAIL]
    if essential_failures:
        return GradeSuggestion(FAIL_GRADE, ["failed: " + ", ".join(essential_failures)])
    if m.smart_ok is False:
        return GradeSuggestion(FAIL_GRADE, ["a drive reports failing SMART health; replace it before handoff"])
    if m.cosmetic is not None and m.cosmetic >= 4:
        return GradeSuggestion(FAIL_GRADE, ["the case is damaged"])

    rules = _rules()
    first_shortfalls: list[str] = []
    for grade in ("A", "B", "C"):
        shortfalls = _shortfalls(m, grade, rules[grade])
        if not shortfalls:
            return GradeSuggestion(grade, first_shortfalls)
        if not first_shortfalls:
            first_shortfalls = shortfalls
    return GradeSuggestion(FAIL_GRADE, _shortfalls(m, "C", rules["C"]))
