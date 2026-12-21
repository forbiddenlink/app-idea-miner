"""Vercel installs api/requirements.txt, not uv.lock.

Ranges there let Vercel resolve different releases than CI tests. passlib
resolved to a 1.9.x release in production while CI ran 1.7.4, and password
hashing must run the code CI verified. Exact pins must match uv.lock.
"""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MUST_PIN = {"passlib", "bcrypt"}


def _lock_versions() -> dict[str, str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    return {p["name"].lower(): p["version"] for p in lock["package"]}


def _requirements() -> dict[str, str]:
    reqs = {}
    for line in (ROOT / "api" / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name = re.split(r"[\[<>=!~ ]", line, maxsplit=1)[0].lower()
        reqs[name] = line
    return reqs


def test_auth_packages_are_pinned_to_the_locked_version():
    locked = _lock_versions()
    reqs = _requirements()
    for name in MUST_PIN:
        assert reqs.get(name) == f"{name}=={locked[name]}", reqs.get(name)


def test_every_exact_pin_matches_uv_lock():
    locked = _lock_versions()
    for name, spec in _requirements().items():
        match = re.search(r"==([^,;\s]+)", spec)
        if match and name in locked:
            assert match.group(1) == locked[name], f"{name}: {spec} vs {locked[name]}"
