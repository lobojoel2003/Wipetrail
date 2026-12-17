#!/usr/bin/env python3
"""Print the CHANGELOG.md section for a version (used for GitHub release notes).

python scripts/changelog.py 1.0.0
"""

import re
import sys
from pathlib import Path


def section(version: str, text: str) -> str:
    pattern = re.compile(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)", re.S | re.M)
    match = pattern.search(text)
    if not match:
        raise SystemExit(f"CHANGELOG.md has no section for {version}")
    return match.group(1).strip() + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    changelog = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
    sys.stdout.write(section(sys.argv[1].removeprefix("v"), changelog.read_text(encoding="utf-8")))
