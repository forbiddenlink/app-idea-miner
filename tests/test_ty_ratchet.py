import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "ty_ratchet", Path(__file__).resolve().parent.parent / "scripts" / "ty_ratchet.py"
)
assert _spec and _spec.loader
ty_ratchet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ty_ratchet)

SAMPLE = """\
apps/api/app/a.py:1:1: error[invalid-argument-type] Argument is wrong
apps/api/app/b.py:2:1: error[invalid-argument-type] Argument is wrong
packages/core/c.py:3:1: warning[possibly-missing-submodule] Maybe missing
Found 3 diagnostics
"""


def test_count_rules_groups_by_rule():
    assert ty_ratchet.count_rules(SAMPLE) == {
        "invalid-argument-type": 2,
        "possibly-missing-submodule": 1,
    }


def test_no_regression_when_counts_fall_or_hold():
    baseline = {"invalid-argument-type": 3, "possibly-missing-submodule": 1}
    assert ty_ratchet.regressions(ty_ratchet.count_rules(SAMPLE), baseline) == []


def test_rise_and_new_rule_are_regressions():
    baseline = {"invalid-argument-type": 1}
    assert ty_ratchet.regressions(ty_ratchet.count_rules(SAMPLE), baseline) == [
        "invalid-argument-type: 2 (baseline 1)",
        "possibly-missing-submodule: 1 (baseline 0)",
    ]
