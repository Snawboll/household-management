"""Every requirement in docs/REQUIREMENTS.md is tested, or says here why not.

A test names the requirements it checks in a comment or a case name: one ID
("BR-JOB-05"), a run ("BR-SES-12..15") or a list ("BR-DUE-01/04/05").
"""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "REQUIREMENTS.md"

# Requirements no test checks, and why. Keep this short: a test is better.
NOT_TESTED = {
    "BR-ADHOC-05": "Owner handling is shared code with recurring jobs (BR-UI-01 checks the owner card).",
    "BR-DUE-03": "A rule for people writing automations, not behaviour of the integration.",
}

ID = r"(?:BR-[A-Z]+|NFR)-\d+[a-z]?"


def _spec_ids() -> list[str]:
    return re.findall(rf"^\| ({ID}) \|", SPEC.read_text(), re.M)


def _expand(match: re.Match) -> list[str]:
    """BR-SES-12..15 and BR-DUE-01/04/05 into the IDs they name."""
    prefix, first, rest = match.group(1), match.group(2), match.group(3) or ""
    width = len(first)
    if rest.startswith(".."):
        return [f"{prefix}-{n:0{width}d}" for n in range(int(first), int(rest[2:]) + 1)]
    return [f"{prefix}-{first}"] + [f"{prefix}-{n}" for n in rest.split("/")[1:]]


def _tested_ids() -> set[str]:
    found: set[str] = set()
    pattern = re.compile(r"((?:BR-[A-Z]+|NFR))-(\d+[a-z]?)((?:\.\.\d+)|(?:/\d+)+)?")
    for path in (ROOT / "tests").rglob("*"):
        if path.suffix in (".py", ".js") and path.name != Path(__file__).name:
            for match in pattern.finditer(path.read_text()):
                found.update(_expand(match))
    return found


def test_every_requirement_is_tested_or_excused():
    missing = [i for i in _spec_ids() if i not in _tested_ids() and i not in NOT_TESTED]
    assert not missing, f"no test names these requirements (add one, or a reason to NOT_TESTED): {missing}"


def test_tests_name_only_real_requirements():
    unknown = _tested_ids() - set(_spec_ids())
    assert not unknown, f"tests name requirements that aren't in the spec: {sorted(unknown)}"
    stale = set(NOT_TESTED) - set(_spec_ids())
    assert not stale, f"NOT_TESTED names requirements that aren't in the spec: {sorted(stale)}"
    both = set(NOT_TESTED) & _tested_ids()
    assert not both, f"tested, so take these out of NOT_TESTED: {sorted(both)}"


def test_ids_are_unique():
    ids = _spec_ids()
    assert len(ids) == len(set(ids)), "an ID is used twice in the spec"


def test_every_feature_is_tested_switched_off():
    """BR-FEAT-02: each feature has a test showing it changes nothing while off, marked
    `feature off: <id>` in a comment or case name."""
    from custom_components.household_management.features import FEATURES

    text = "".join(p.read_text() for p in (ROOT / "tests").rglob("*") if p.suffix in (".py", ".js"))
    missing = [f for f in FEATURES if f"feature off: {f}" not in text]
    assert not missing, f"no test shows these features changing nothing while off: {missing}"
