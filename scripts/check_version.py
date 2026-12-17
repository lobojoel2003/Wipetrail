#!/usr/bin/env python3
"""Fail unless a release tag (e.g. v1.2.3) matches wipetrail.__version__,
the agent's VERSION, and has a CHANGELOG section.

    python scripts/check_version.py v1.0.0
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")


def main(tag: str) -> int:
    version = tag.removeprefix("v")
    problems = []
    if not SEMVER.match(version):
        problems.append(f"'{tag}' is not a semantic version tag like v1.2.3")
    package = re.search(r'__version__ = "(.+?)"', (ROOT / "wipetrail/__init__.py").read_text()).group(1)
    agent = re.search(r'^VERSION="(.+?)"', (ROOT / "agent/wipetrail-agent").read_text(), re.M).group(1)
    if package != version:
        problems.append(f"wipetrail/__init__.py says {package}, the tag says {version}")
    if agent != version:
        problems.append(f"agent/wipetrail-agent says {agent}, the tag says {version}")
    if f"## [{version}]" not in (ROOT / "CHANGELOG.md").read_text():
        problems.append(f"CHANGELOG.md has no '## [{version}]' section")
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if not problems:
        print(f"Version {version} is consistent.")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1]))
