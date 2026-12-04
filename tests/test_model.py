"""Pure model tests: jobs (BR-JOB) and the room project (BR-ROOM)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import importlib.util
import pathlib
import sys
import types

import pytest

_PKG = pathlib.Path(__file__).parents[1] / "custom_components" / "household_management"
pkg = types.ModuleType("hm_pure")
pkg.__path__ = [str(_PKG)]
sys.modules["hm_pure"] = pkg
_spec = importlib.util.spec_from_file_location("hm_pure.model", _PKG / "model.py")
m = importlib.util.module_from_spec(_spec)
sys.modules["hm_pure.model"] = m
_spec.loader.exec_module(m)

AEST = timezone(timedelta(hours=11))


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 12, 3, 9, 0, tzinfo=AEST)

    def now(self) -> datetime:
        return self.t

    def today(self) -> date:
        return self.t.date()

    def advance(self, days: int) -> None:
        self.t += timedelta(days=days)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def events():
    return []


@pytest.fixture
def model(clock, events):
    return m.HouseholdModel(now=clock.now, today=clock.today, fire=lambda e, d: events.append((e, d)))


def test_new_job_is_due_until_done_then_repeats(model, clock, events):  # BR-JOB-01..03
    job = model.add_job("  Change   the sheets ", 7, area_id="bedroom", owner="person.kelsie")
    assert job["name"] == "Change the sheets"
    assert model.status(job) == m.DUE
    model.complete_job("change the SHEETS", by="person.elijah")
    assert job["last_done_by"] == "person.elijah" and events[-1][0] == m.EVENT_JOB_DONE
    d = model.describe_job(job)
    assert d["next_due"] == "2026-12-10" and d["days_until_due"] == 7 and d["status"] == m.DONE
    clock.advance(6)  # one day to go: due soon
    assert model.status(job) == m.SOON
    clock.advance(4)  # three days late: still just due, nothing piles up
    assert model.status(job) == m.DUE and model.describe_job(job)["days_until_due"] == -3
    model.complete_job(job["id"])  # done late: the clock restarts from today
    assert model.describe_job(job)["next_due"] == "2026-12-20"


def test_last_done_and_soon_window(model):
    job = model.add_job("Clean the oven", 30, last_done=datetime(2026, 11, 20, 18, 0, tzinfo=AEST))
    assert model.describe_job(job)["next_due"] == "2026-12-20" and model.status(job) == m.DONE
    assert m.soon_days(1) == 1 and m.soon_days(7) == 1 and m.soon_days(30) == 5 and m.soon_days(365) == 7


def test_job_validation_and_edits(model):
    model.add_job("Wipe the fridge", 7)
    with pytest.raises(m.HouseholdError, match="already"):
        model.add_job("wipe THE fridge", 14)
    with pytest.raises(m.HouseholdError, match="between"):
        model.add_job("Gutters", 0)
    with pytest.raises(m.HouseholdError, match="name"):
        model.add_job("  ", 7)
    job = model.update_job("Wipe the fridge", name="Clean out the fridge", every_days=10, area_id="kitchen", owner=None)
    assert (job["name"], job["every_days"], job["area_id"]) == ("Clean out the fridge", 10, "kitchen")
    model.remove_job(job["id"])
    assert model.jobs == []
    with pytest.raises(m.HouseholdError, match="no job"):
        model.complete_job("Clean out the fridge")


def test_room_project_locks_once_started(model, events):  # BR-ROOM-01..04
    model.set_room("lounge")
    model.add_task("Wipe the skirting boards")
    model.add_task("Sort the cupboard")
    with pytest.raises(m.HouseholdError, match="already"):
        model.add_task("sort the cupboard")
    project = model.start_project(14)
    assert project["state"] == m.ACTIVE and project["deadline"] == "2026-12-17"
    with pytest.raises(m.HouseholdError, match="locked"):
        model.add_task("Clean the windows")
    model.set_task_done("Wipe the skirting boards", True, "person.kelsie")
    model.set_task_done("Sort the cupboard", True)
    assert model.project is not None  # all ticked, but nothing moves on until it's confirmed
    record = model.finish_project("person.elijah")
    assert [d["name"] for d in record["done"]] == ["Wipe the skirting boards", "Sort the cupboard"]
    assert record["done"][0]["by"] == "person.kelsie" and record["not_done"] == []
    assert record["finished_by"] == "person.elijah"
    assert model.project is None and events[-1][0] == m.EVENT_ROOM_FINISHED
    assert "lounge" in model.data["room_history"]


def test_editing_a_started_list(model):  # BR-ROOM-08
    model.set_room("lounge")
    for t in ("Wipe skirting", "Sort cupboard", "Clean windows"):
        model.add_task(t)
    model.start_project()
    model.rename_task("Wipe skirting", "Wipe the skirting boards")
    with pytest.raises(m.HouseholdError, match="already"):
        model.rename_task("Sort cupboard", "wipe the skirting boards")
    model.remove_task("Clean windows")  # taking things off is fine
    assert [t["name"] for t in model.project["tasks"]] == ["Wipe the skirting boards", "Sort cupboard"]
    with pytest.raises(m.HouseholdError, match="locked"):
        model.add_task("Clean windows")  # adding stays locked


def test_not_done_tasks_are_logged(model, clock):  # BR-ROOM-07
    model.set_room("study")
    model.add_task("Clear the desk")
    model.add_task("File the papers")
    model.start_project()
    model.set_task_done("Clear the desk", True)
    record = model.finish_project()
    assert record["not_done"] == ["File the papers"] and record["started"] and record["deadline"]
    clock.advance(1)
    model.set_room("kitchen")
    model.add_task("Oven")
    model.start_project()
    model.finish_project()
    log = model.snapshot()["room_log"]
    assert [r["area_id"] for r in log] == ["kitchen", "study"]  # newest first
    assert log[1]["not_done"] == ["File the papers"] and log[0]["not_done"] == ["Oven"]


def test_cant_start_empty_and_unfinished_tasks_come_back(model):  # BR-ROOM-05
    model.set_room("study")
    with pytest.raises(m.HouseholdError, match="Add some tasks"):
        model.start_project()
    model.add_task("Clear the desk")
    model.add_task("File the papers")
    model.start_project()
    model.set_task_done("Clear the desk", True)
    record = model.finish_project()  # finished early with one left
    assert record["not_done"] == ["File the papers"]
    model.set_room("study")
    assert [t["name"] for t in model.project["tasks"]] == ["File the papers"]
    assert model.project["state"] == m.PLANNING
    # Switching rooms while planning puts this one aside too.
    model.set_room("kitchen")
    assert model.data["room_backlog"]["study"] == ["File the papers"]


def test_next_room_is_the_one_done_longest_ago(model, clock):  # BR-ROOM-06
    rooms = ["kitchen", "lounge", "study"]
    assert model.next_room(rooms) == "kitchen"  # none done yet: list order
    for room in ("kitchen", "lounge"):
        model.set_room(room)
        model.add_task("Tidy")
        model.start_project()
        model.finish_project()
        clock.advance(1)
    assert model.next_room(rooms) == "study"  # never done
    model.set_room("study")
    assert model.next_room(rooms) == "kitchen"  # not the current room; kitchen was first done
    assert model.next_room([]) is None


def test_snapshot_sorts_by_due(model):
    model.add_job("Gutters", 90, last_done=datetime(2026, 11, 1, tzinfo=AEST))
    model.add_job("Sheets", 7)
    snap = model.snapshot()
    assert [j["name"] for j in snap["jobs"]] == ["Sheets", "Gutters"]
    assert snap["project"] is None


def test_normalise_fills_missing():
    data = m.normalise({"jobs": [{"id": "a", "name": "x", "every_days": 7, "last_done": None}]})
    assert data["project"] is None and data["jobs"][0]["owner"] is None
