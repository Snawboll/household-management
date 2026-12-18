"""The card's pure rules for which jobs show where (BR-UI-05, BR-UI-10), checked
case by case in Chromium by tests/e2e/logic.js. Skipped without Node and Playwright."""

from __future__ import annotations

import json
import subprocess

import pytest

from .test_card_e2e import CARD, ROOT, _playwright_available

pytestmark = pytest.mark.skipif(not _playwright_available(), reason="needs node + playwright")


@pytest.fixture(scope="module")
def results() -> list[dict]:
    proc = subprocess.run(
        ["node", str(ROOT / "tests" / "e2e" / "logic.js"), str(CARD)], capture_output=True, text=True, timeout=60
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    assert lines, proc.stderr[-2000:]
    return json.loads(lines[-1])["results"]


def test_card_logic(results: list[dict]) -> None:
    failed = [f"{r['name']}: {r.get('error')}" for r in results if not r["ok"]]
    assert len(results) >= 15
    assert not failed, "\n".join(failed)


def test_card_logic_names_a_requirement(results: list[dict]) -> None:
    """Every case says which requirement it checks (see tests/test_traceability.py)."""
    assert all(r["name"].startswith(("BR-", "NFR-")) or r["name"] == "logic.js" for r in results)
