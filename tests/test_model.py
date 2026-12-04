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


def test_rooms_have_lists_and_projects_pick_from_them(model, events):  # BR-ROOM-01..05
    for name in ("Wipe the skirting boards", "Sort the TV cupboard", "Wash the cushion covers"):
        model.add_room_task("lounge", name)
    model.add_room_task("kitchen", "Clean the oven")  # any room, any time
    with pytest.raises(m.HouseholdError, match="already"):
        model.add_room_task("lounge", "sort the tv CUPBOARD")
    project = model.set_room("lounge")
    assert project["task_ids"] == []  # planning starts with nothing picked
    model.select_task("Wipe the skirting boards")
    model.select_task("Sort the TV cupboard")
    model.add_room_task("lounge", "Dust the shelves")  # added while planning: picked too
    model.select_task("Dust the shelves", False)
    with pytest.raises(m.HouseholdError, match="another room"):
        model.select_task(model.find_room_task("Clean the oven", "kitchen")["id"])
    model.start_project()
    # Started: the project can't change.
    with pytest.raises(m.HouseholdError, match="under way"):
        model.select_task("Wash the cushion covers")
    with pytest.raises(m.HouseholdError, match="under way"):
        model.remove_room_task("Sort the TV cupboard")
    with pytest.raises(m.HouseholdError, match="Finish it before"):
        model.set_room("kitchen")
    later = model.add_room_task("lounge", "Clean the windows")  # waits for next time
    assert later["id"] not in model.project["task_ids"]
    model.rename_room_task("Sort the TV cupboard", "Sort the TV unit")  # wording can change
    model.set_task_done("Wipe the skirting boards", True, "person.kelsie")
    d = model.describe_project()
    assert (d["done_count"], d["total"], d["days_since_start"]) == (1, 2, 0)
    assert [t["name"] for t in d["tasks"]] == ["Wipe the skirting boards", "Sort the TV unit"]
    assert model.project is not None  # nothing moves on until finished
    record = model.finish_project("person.elijah")
    assert record["done"] == [{"name": "Wipe the skirting boards", "by": "person.kelsie"}]
    assert record["not_done"] == ["Sort the TV unit"] and record["finished_by"] == "person.elijah"
    assert model.project is None and events[-1][0] == m.EVENT_ROOM_FINISHED
    # The clock reset only on what was done.
    wiped = model.find_room_task("Wipe the skirting boards", "lounge")
    assert wiped["last_done_by"] == "person.kelsie" and wiped["times_done"] == 1
    assert model.find_room_task("Sort the TV unit", "lounge")["last_done"] is None
    # The room's list is still all there, the longest since done first.
    names = [t["name"] for t in model.room_lists()["lounge"]]
    assert names[-1] == "Wipe the skirting boards" and len(names) == 5
    assert model.snapshot()["room_log"][0]["not_done"] == ["Sort the TV unit"]


def test_planning_can_be_swapped_and_tasks_removed(model):
    model.add_room_task("study", "Clear the desk")
    model.set_room("study")
    model.select_task("Clear the desk")
    model.remove_room_task("Clear the desk")  # while planning: just unpicked and gone
    assert model.project["task_ids"] == [] and model.tasks_for("study") == []
    with pytest.raises(m.HouseholdError, match="Pick some tasks"):
        model.start_project()
    model.set_room("kitchen")  # planning can move to another room
    assert model.project["area_id"] == "kitchen"
    model.add_room_task("kitchen", "Oven")  # picked, as the kitchen is being planned
    with pytest.raises(m.HouseholdError, match="Start the room project"):
        model.set_task_done("Oven", True)


def test_next_room_is_the_one_done_longest_ago(model, clock):  # BR-ROOM-07
    rooms = ["kitchen", "lounge", "study"]
    assert model.next_room(rooms) == "kitchen"  # none done yet: list order
    for room in ("kitchen", "lounge"):
        model.add_room_task(room, "Tidy")
        model.set_room(room)
        model.select_task("Tidy")
        model.start_project()
        model.finish_project()
        clock.advance(1)
    assert model.next_room(rooms) == "study"  # never done
    model.set_room("study")
    assert model.next_room(rooms) == "kitchen"  # not the current room; kitchen was first done
    assert model.next_room([]) is None


def test_migrates_0_2_projects_and_backlog():  # NFR-02
    old = {
        "jobs": [],
        "project": {"area_id": "lounge", "state": "active", "created": "2026-12-03T09:00:00+11:00",
                    "started": "2026-12-03T09:00:00+11:00", "deadline": "2026-12-17",
                    "tasks": [{"id": "a", "name": "Wipe skirting", "done": True, "done_by": "person.kelsie"},
                              {"id": "b", "name": "Sort cupboard", "done": False, "done_by": None}]},
        "room_history": {}, "room_backlog": {"kitchen": ["Clean the oven"]}, "room_log": [],
    }
    data = m.normalise(old)
    assert "room_backlog" not in data and "deadline" not in data["project"]
    names = {(t["area_id"], t["name"]) for t in data["room_tasks"]}
    assert names == {("lounge", "Wipe skirting"), ("lounge", "Sort cupboard"), ("kitchen", "Clean the oven")}
    model = m.HouseholdModel(data, now=Clock().now, today=Clock().today)
    d = model.describe_project()
    assert d["state"] == "active" and [t["done"] for t in d["tasks"]] == [True, False]
    assert d["tasks"][0]["done_by"] == "person.kelsie"


def test_notes_on_jobs_and_tasks(model):  # BR-NOTE-01
    job = model.add_job("Clean the oven", 30, note="  Use the Oven Pride kit\nunder the sink   ")
    assert job["note"] == "Use the Oven Pride kit\nunder the sink"
    model.update_job(job["id"], note="")
    assert job["note"] == ""
    task = model.add_room_task("laundry", "Regrout the tub", note="Grout pen in the top drawer")
    model.rename_room_task(task["id"], note="Grout pen: top drawer, left")
    assert task["name"] == "Regrout the tub" and task["note"] == "Grout pen: top drawer, left"
    with pytest.raises(m.HouseholdError, match="500"):
        model.rename_room_task(task["id"], note="x" * 501)
    assert m.normalise({"jobs": [{"id": "a", "name": "x", "every_days": 1, "last_done": None}]})["jobs"][0]["note"] == ""


def test_snapshot_sorts_by_due(model):
    model.add_job("Gutters", 90, last_done=datetime(2026, 11, 1, tzinfo=AEST))
    model.add_job("Sheets", 7)
    snap = model.snapshot()
    assert [j["name"] for j in snap["jobs"]] == ["Sheets", "Gutters"]
    assert snap["project"] is None


def test_normalise_fills_missing():
    data = m.normalise({"jobs": [{"id": "a", "name": "x", "every_days": 7, "last_done": None}]})
    assert data["project"] is None and data["jobs"][0]["owner"] is None
