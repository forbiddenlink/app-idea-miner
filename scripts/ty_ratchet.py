"""Fail when ty reports more diagnostics of any rule than the committed baseline.

The repo starts with existing type errors, so a plain `ty check` gate would be red on day
one. This ratchet blocks new ones instead: each rule's count may stay or fall, never rise.

    uv run python scripts/ty_ratchet.py            # check against the baseline
    uv run python scripts/ty_ratchet.py --update   # rewrite the baseline after fixing errors
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

BASELINE = Path(__file__).resolve().parent.parent / "tools" / "ty-baseline.json"
RULE = re.compile(r"\b(?:error|warning)\[([a-z0-9-]+)\]")


def count_rules(output: str) -> dict[str, int]:
    return dict(sorted(Counter(RULE.findall(output)).items()))


def regressions(current: dict[str, int], baseline: dict[str, int]) -> list[str]:
    return [
        f"{rule}: {n} (baseline {baseline.get(rule, 0)})"
        for rule, n in current.items()
        if n > baseline.get(rule, 0)
    ]


def main(argv: list[str]) -> int:
    result = subprocess.run(
        ["ty", "check", "--output-format", "concise"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        sys.stderr.write(result.stdout + result.stderr)
        return 2
    current = count_rules(result.stdout)

    if "--update" in argv:
        BASELINE.parent.mkdir(exist_ok=True)
        BASELINE.write_text(json.dumps(current, indent=2) + "\n")
        print(f"baseline written: {sum(current.values())} diagnostics")
        return 0

    baseline = json.loads(BASELINE.read_text())
    bad = regressions(current, baseline)
    if bad:
        print("ty diagnostics rose above tools/ty-baseline.json:")
        print("\n".join(f"  {line}" for line in bad))
        print(result.stdout)
        return 1
    fixed = sum(baseline.values()) - sum(current.values())
    print(f"ty ratchet ok: {sum(current.values())} diagnostics")
    if fixed > 0:
        print(f"{fixed} fewer than the baseline; run with --update to lock that in")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
