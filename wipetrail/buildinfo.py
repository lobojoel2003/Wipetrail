"""Version and build metadata.

The version lives in ``wipetrail.__version__`` and follows Semantic Versioning.
Build metadata (CI build number, commit, build date) is stamped into
``_build.json`` by the Docker build and can be overridden with environment
variables, so every running instance can say exactly which build it is.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from . import __version__

BUILD_FILE = Path(__file__).with_name("_build.json")


@dataclass(frozen=True)
class BuildInfo:
    version: str
    build_number: str = ""
    commit: str = ""
    build_date: str = ""

    @property
    def short_commit(self) -> str:
        return self.commit[:7]

    @property
    def label(self) -> str:
        parts = [f"v{self.version}"]
        if self.build_number:
            parts.append(f"build {self.build_number}")
        if self.short_commit:
            parts.append(self.short_commit)
        return " · ".join(parts)

    def as_dict(self) -> dict[str, str]:
        data = asdict(self)
        data["label"] = self.label
        return data


def _read_build_file() -> dict[str, str]:
    try:
        data = json.loads(BUILD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in data.items() if v is not None}


@lru_cache(maxsize=1)
def get_build_info() -> BuildInfo:
    stamped = _read_build_file()
    return BuildInfo(
        version=__version__,
        build_number=os.environ.get("WIPETRAIL_BUILD_NUMBER") or stamped.get("build_number", ""),
        commit=os.environ.get("WIPETRAIL_GIT_SHA") or stamped.get("commit", ""),
        build_date=os.environ.get("WIPETRAIL_BUILD_DATE") or stamped.get("build_date", ""),
    )
