#!/usr/bin/env python3
"""Publish the end of CI step logs as GitHub error annotations.

Run in an ``if: failure()`` step so the reason for a failed job shows up on
the pull request and in the check run, without opening the raw log.

    python scripts/ci_annotate.py pytest.log makemigrations.log
"""

import sys
from pathlib import Path

TAIL = 60


def escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(paths: list[str]) -> None:
    for name in paths:
        path = Path(name)
        if not path.exists() or not path.stat().st_size:
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-TAIL:]
        print(f"::error title={escape(path.name)}::{escape(chr(10).join(lines))}")


if __name__ == "__main__":
    main(sys.argv[1:])
