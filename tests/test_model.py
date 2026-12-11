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


# ===================================================================== 0.5.0
# Ad hoc jobs (BR-ADHOC), estimates (BR-TIME-01), minutes taken (BR-JOB-06), jobs by room (BR-JOB-05).
# AT-nn are the acceptance tests in the Jobs system specification, section 11.


def test_new_recurring_job_with_no_last_done_is_due_today(model):  # AT-01, BR-JOB-02
    job = model.add_job("Mop the floors", 7)
    d = model.describe_job(job)
    assert job["kind"] == m.RECURRING and d["status"] == m.DUE
    assert d["next_due"] == "2026-12-03" and d["days_until_due"] == 0 and d["raised_days"] is None


def test_new_adhoc_job_is_needed_with_no_due_date(model, clock):  # AT-02, BR-ADHOC-01/03/04
    job = model.add_job("Clean the windows", kind="adhoc", area_id="lounge")
    d = model.describe_job(job)
    assert job["kind"] == m.ADHOC and job["every_days"] is None
    assert d["status"] == m.NEEDED and d["next_due"] is None and d["days_until_due"] is None
    assert job["raised"] == clock.now().isoformat() and d["raised_days"] == 0
    clock.advance(4)  # how long ago it was raised shows; nothing happens on its own
    assert model.describe_job(job)["raised_days"] == 4 and model.status(job) == m.NEEDED
    quiet = model.add_job("Defrost the freezer", 30, kind="ad hoc", raised=False)  # every_days ignored
    assert quiet["every_days"] is None and quiet["raised"] is None and model.status(quiet) == m.IDLE


def test_done_on_a_raised_adhoc_job_makes_it_idle_and_keeps_it(model, events):  # AT-03, BR-ADHOC-02
    job = model.add_job("Clean the windows", kind="adhoc")
    model.complete_job("clean the windows", by="person.kelsie", minutes=40)
    assert model.status(job) == m.IDLE and job["raised"] is None
    assert job["last_done"] and job["last_done_by"] == "person.kelsie"
    assert job in model.jobs and model.snapshot()["jobs"][0]["name"] == "Clean the windows"
    assert events[-1] == (m.EVENT_JOB_DONE, {"job_id": job["id"], "name": "Clean the windows", "by": "person.kelsie",
                                             "area_id": None, "kind": "adhoc", "minutes": 40,
                                                 "session_id": None})


def test_raise_job_on_an_idle_job_makes_it_needed(model, clock):  # AT-04, BR-ADHOC-02
    job = model.add_job("Clean the windows", kind="adhoc", raised=False)
    model.raise_job(job["id"])
    assert model.status(job) == m.NEEDED and job["raised"] == clock.now().isoformat()
    clock.advance(2)
    assert model.describe_job(job)["raised_days"] == 2
    model.raise_job("Clean the windows")  # raised again: raised is when it was last raised
    assert job["raised"] == clock.now().isoformat() and model.describe_job(job)["raised_days"] == 0
    model.add_job("Sheets", 7)
    with pytest.raises(m.HouseholdError, match="Only ad hoc"):
        model.raise_job("Sheets")


def test_add_recurring_job_without_every_days_is_refused(model):  # AT-05
    with pytest.raises(m.HouseholdError, match=r"recurring job, so it needs how often it repeats \(every_days"):
        model.add_job("Mop the floors")
    with pytest.raises(m.HouseholdError, match="needs how often"):
        model.add_job("Mop the floors", kind="recurring")
    with pytest.raises(m.HouseholdError, match="recurring, ad hoc or once-off"):
        model.add_job("Mop the floors", 7, kind="sometimes")
    assert model.jobs == []


def test_estimate_must_be_1_to_1440_minutes(model):  # AT-07, BR-TIME-01
    for bad in (0, 1441, -5, 12.5, "soon"):
        with pytest.raises(m.HouseholdError, match="estimate"):
            model.add_job(f"Job {bad}", 7, estimate_minutes=bad)
    assert model.jobs == []
    job = model.add_job("Clean the oven", 30, estimate_minutes=1440)
    assert job["estimate_minutes"] == 1440
    assert model.add_job("Bins", 7, estimate_minutes=1)["estimate_minutes"] == 1
    model.update_job(job["id"], estimate_minutes=20)
    for bad in (0, 1441):  # AT-07
        with pytest.raises(m.HouseholdError, match="between 1 and 1440"):
            model.update_job(job["id"], estimate_minutes=bad)
        assert job["estimate_minutes"] == 20
    model.update_job(job["id"], estimate_minutes=45)
    assert job["estimate_minutes"] == 45
    model.update_job(job["id"], estimate_minutes=None)  # cleared
    assert job["estimate_minutes"] is None
    model.update_job(job["id"], name="Clean the oven well")  # not mentioned: left alone
    model.update_job(job["id"], estimate_minutes="20")
    assert job["estimate_minutes"] == 20


def test_minutes_taken_keeps_the_last_ten(model, clock):  # BR-JOB-06
    job = model.add_job("Vacuum", 3)
    for minutes in (0, 1441):
        with pytest.raises(m.HouseholdError, match="How long it took"):
            model.complete_job("Vacuum", minutes=minutes)
    assert job["last_done"] is None and job["durations"] == []  # a refused call changes nothing
    for i in range(12):
        model.complete_job("Vacuum", by="person.elijah", minutes=10 + i)
        clock.advance(1)
    model.complete_job("Vacuum")  # no minutes: no row
    assert len(job["durations"]) == 10 and [r["minutes"] for r in job["durations"]][:2] == [12, 13]
    assert job["durations"][-1]["by"] == "person.elijah" and job["durations"][-1]["at"].startswith("2026-12-14")


def test_kind_can_change_both_ways(model, clock):  # BR-JOB-07
    job = model.add_job("Wash the car", 14, last_done=datetime(2026, 11, 30, 10, 0, tzinfo=AEST))
    model.update_job(job["id"], kind="adhoc")
    assert job["kind"] == m.ADHOC and job["every_days"] is None and model.status(job) == m.IDLE
    with pytest.raises(m.HouseholdError, match="Make it recurring first"):
        model.update_job(job["id"], every_days=7)
    model.raise_job(job["id"])
    with pytest.raises(m.HouseholdError, match="needs how often"):
        model.update_job(job["id"], kind="recurring")
    with pytest.raises(m.HouseholdError, match="needs how often"):
        model.update_job(job["id"], name="Wash both cars", kind="recurring")
    assert job["kind"] == m.ADHOC and job["raised"] and job["name"] == "Wash the car"  # refused: unchanged
    model.update_job(job["id"], kind="recurring", every_days=7)  # due 7 days after last done
    d = model.describe_job(job)
    assert job["raised"] is None and d["next_due"] == "2026-12-07" and d["status"] == m.DONE
    never = model.add_job("Polish the silver", kind="adhoc")
    model.update_job(never["id"], kind="recurring", every_days=90)  # never done: due now
    assert model.status(never) == m.DUE


def test_jobs_are_grouped_by_room_then_ordered(model, clock):  # AT-06, BR-JOB-05
    old = lambda days: clock.now() - timedelta(days=days)  # noqa: E731
    # Kitchen: one of each state, added in a muddled order.
    model.add_job("Idle kitchen", kind="adhoc", area_id="kitchen", raised=False)
    model.add_job("Later kitchen", 30, area_id="kitchen", last_done=old(1))      # due in 29 days
    model.add_job("Soon kitchen", 7, area_id="kitchen", last_done=old(6))        # due tomorrow
    model.add_job("Raised second", kind="adhoc", area_id="kitchen")              # raised today
    model.add_job("Done kitchen", 14, area_id="kitchen", last_done=old(1))       # due in 13 days
    model.add_job("Due kitchen", 7, area_id="kitchen", last_done=old(9))         # 2 days overdue
    clock.advance(-3)
    model.add_job("Raised first", kind="adhoc", area_id="kitchen")               # raised 3 days ago
    model.add_job("Due oldest", 7, area_id="kitchen", last_done=old(10))         # 6 days overdue (from now)
    clock.advance(3)
    model.add_job("Bathroom job", 7, area_id="bathroom")
    model.add_job("Lounge job", kind="adhoc", area_id="lounge")
    model.add_job("Gutters", 90)                                                  # no room
    model.add_job("Old room job", 7, area_id="demolished")                       # room no longer exists
    by_id = {j["id"]: j["name"] for j in model.jobs}
    groups = model.job_groups(["bathroom", "kitchen", "lounge", "study"])  # area name order
    assert [g["area_id"] for g in groups] == ["bathroom", "kitchen", "lounge", None]  # empty Study left out
    assert [by_id[i] for i in groups[1]["job_ids"]] == [
        "Due oldest", "Due kitchen",          # due, most overdue first
        "Raised first", "Raised second",      # needed ad hoc, oldest raised first
        "Soon kitchen",                       # soon
        "Done kitchen", "Later kitchen",      # the rest by next due date
        "Idle kitchen",                       # idle ad hoc last
    ]
    assert [by_id[i] for i in groups[-1]["job_ids"]] == ["Gutters", "Old room job"]
    statuses = [model.status(model.find_job(i)) for i in groups[1]["job_ids"]]
    assert statuses == ["due", "due", "needed", "needed", "soon", "done", "done", "idle"]


def test_room_project_never_pauses_jobs_in_its_room(model):  # AT-22, BR-JOB-08
    job = model.add_job("Wipe the benches", 1, area_id="kitchen")
    model.add_room_task("kitchen", "Clean the oven")
    model.set_room("kitchen")
    model.select_task("Clean the oven")
    model.start_project()
    assert model.status(job) == m.DUE
    assert [j["name"] for j in model.snapshot()["jobs"]] == ["Wipe the benches"]
    assert model.job_groups(["kitchen"])[0]["job_ids"] == [job["id"]]


def test_normalise_makes_0_4_jobs_recurring():  # NFR-03
    data = m.normalise({"jobs": [{"id": "a", "name": "x", "every_days": 7, "last_done": None,
                                  "owner": None, "last_done_by": None, "note": ""}],
                        "project": None, "room_tasks": [], "room_history": {}, "room_log": []})
    job = data["jobs"][0]
    assert (job["kind"], job["estimate_minutes"], job["durations"], job["timer"], job["raised"]) == (
        "recurring", None, [], None, None)
    assert data["sessions"] == {} and data["session_log"] == []


# ================================================================ 0.6.0: once-off jobs


def test_once_off_job_is_needed_then_done_then_tidied_after_a_week(model, clock):  # BR-ONCE-01..03
    job = model.add_job("Fix the gate", kind="one-off", every_days=7, estimate_minutes=45)
    assert job["kind"] == m.ONCE and job["every_days"] is None and job["raised"]
    assert model.status(job) == m.NEEDED and model.next_due(job) is None
    clock.advance(2)
    assert model.describe_job(job)["raised_days"] == 2
    model.complete_job("Fix the gate", by="person.elijah")
    assert model.status(job) == m.DONE
    model.add_job("Tidy", 7)
    assert model.snapshot()["jobs"][-1]["name"] == "Fix the gate"  # done once-off jobs sort last
    with pytest.raises(m.HouseholdError, match="once-off job. Only ad hoc jobs can be raised"):
        model.raise_job("Fix the gate")
    clock.advance(6)
    assert model.tidy_once_jobs() == [] and job in model.jobs
    clock.advance(1)
    assert [j["name"] for j in model.tidy_once_jobs()] == ["Fix the gate"]
    assert model.find_job("Fix the gate") is None


def test_once_off_job_in_an_open_session_isnt_tidied(model, clock):  # BR-ONCE-03
    model.add_job("Fix the gate", kind="once off")
    model.start_session("Weekend", jobs=["Fix the gate"])
    model.set_session_job("Fix the gate")
    clock.advance(8)
    assert model.tidy_once_jobs() == []
    model.end_session()
    assert [j["name"] for j in model.tidy_once_jobs()] == ["Fix the gate"]


def test_kind_changes_to_and_from_once_off(model, clock):  # BR-ONCE-04
    job = model.add_job("Bins", 7)
    model.complete_job("Bins")
    clock.advance(1)
    model.update_job("Bins", kind="once")
    assert job["every_days"] is None and model.status(job) == m.NEEDED  # needed again from now
    with pytest.raises(m.HouseholdError, match="once-off job, so it has no how often"):
        model.update_job("Bins", every_days=3)
    model.complete_job("Bins")
    model.update_job("Bins", kind="adhoc")
    assert model.status(job) == m.IDLE  # a done once-off job becomes an idle ad hoc one
    clock.t += timedelta(minutes=1)
    model.raise_job("Bins")
    raised = job["raised"]
    clock.advance(1)
    model.update_job("Bins", kind="once")
    assert job["raised"] == raised and model.status(job) == m.NEEDED
    model.update_job("Bins", kind="recurring", every_days=7)
    assert job["raised"] is None and job["kind"] == m.RECURRING
    with pytest.raises(m.HouseholdError, match="recurring, ad hoc or once-off"):
        model.update_job("Bins", kind="sometimes")


# ================================================================ 0.6.0: sessions


def test_start_session_with_default_name_and_jobs(model, clock):  # BR-SES-01
    model.add_job("Vacuum", 7, estimate_minutes=30)
    model.add_job("Dust", 14)
    s = model.start_session(jobs=["vacuum", "Dust", "Vacuum"], available_minutes=60, by="person.kelsie")
    assert s["name"] == "Session Thu 3 Dec" and s["started_by"] == "person.kelsie"
    assert len(s["job_ids"]) == 2
    assert model.start_session()["name"] == "Session Thu 3 Dec 2"
    d = model.describe_session(s)
    assert (d["planned_minutes"], d["unknown_count"], d["remaining_minutes"], d["done"], d["total"]) == (30, 1, 30, 0, 2)
    assert model.describe_job(model.find_job("Dust"))["session"] == "Session Thu 3 Dec"


def test_session_rules(model):  # BR-SES-01, BR-SES-03
    model.add_job("Vacuum", 7)
    model.start_session("Saturday", jobs=["Vacuum"])
    with pytest.raises(m.HouseholdError, match="already a session called 'saturday'"):
        model.start_session("saturday")
    with pytest.raises(m.HouseholdError, match="already in session 'Saturday'"):
        model.start_session("Sunday", jobs=["Vacuum"])
    with pytest.raises(m.HouseholdError, match="between 15 and 720"):
        model.start_session("Sunday", available_minutes=10)
    with pytest.raises(m.HouseholdError, match="up to 60 characters"):
        model.start_session("x" * 61)
    with pytest.raises(m.HouseholdError, match="no job called 'Nope'"):
        model.start_session("Sunday", jobs=["Nope"])
    assert len(model.sessions) == 1  # nothing refused was half-made
    model.start_session("Sunday")
    with pytest.raises(m.HouseholdError, match=r"2 sessions open \('Saturday', 'Sunday'\), so say which session"):
        model.end_session()
    for i in range(8):
        model.start_session(f"S{i}")
    with pytest.raises(m.HouseholdError, match="up to 10 sessions"):
        model.start_session("One more")
    model.update_session("Sunday", name="Sunday arvo", available_minutes=90)
    assert model.find_session("sunday ARVO")["available_minutes"] == 90
    model.update_session("Sunday arvo", available_minutes=None)
    assert model.find_session("Sunday arvo")["available_minutes"] is None


def test_tick_marks_done_untick_restores(model, clock, events):  # BR-SES-04/05, AT-09
    job = model.add_job("Windows", kind="adhoc")
    before = {**job, "durations": list(job["durations"])}
    s = model.start_session("Sat", jobs=["Windows"])
    model.set_session_job("Windows", True, minutes=25, by="person.elijah")
    assert model.status(job) == m.IDLE and job["durations"][-1]["minutes"] == 25
    assert events[-1][1]["session_id"] == s["id"]
    assert model.describe_session(s)["done_minutes"] == 25
    model.set_session_job("Windows", False)
    assert {k: job[k] for k in ("last_done", "last_done_by", "raised", "durations")} == \
        {k: before[k] for k in ("last_done", "last_done_by", "raised", "durations")}
    assert s["ticks"] == {}


def test_untick_after_done_again_keeps_the_later_done(model, clock):  # BR-SES-05
    job = model.add_job("Bins", 7)
    model.start_session("Sat", jobs=["Bins"])
    model.set_session_job("Bins")
    clock.t += timedelta(minutes=5)
    model.complete_job("Bins", by="person.kelsie")  # done elsewhere: ticked here too
    later = job["last_done"]
    s = model.find_session("Sat")
    assert s["ticks"][job["id"]]["at"] == later
    job["last_done"] = "2026-12-03T10:00:00+11:00"  # changed again outside the session
    model.set_session_job("Bins", False)
    assert job["last_done"] == "2026-12-03T10:00:00+11:00" and s["ticks"] == {}


def test_completing_a_job_elsewhere_ticks_it_in_its_session(model):  # BR-SES-04
    model.add_job("Bins", 7)
    s = model.start_session("Sat", jobs=["Bins"])
    model.complete_job("Bins", by="person.kelsie")
    assert model.describe_session(s)["done"] == 1


def test_end_session_logs_and_leaves_the_rest(model, clock, events):  # BR-SES-07/08, AT-10
    model.add_job("Vacuum", 7, estimate_minutes=30)
    dust = model.add_job("Dust", 14)
    s = model.start_session("Sat", 60, ["Vacuum", "Dust"])
    model.set_session_job("Vacuum", minutes=20, by="person.kelsie")
    record = model.end_session("sat", by="person.kelsie")
    assert record["done"] == [{"name": "Vacuum", "minutes": 20, "by": "person.kelsie"}]
    assert record["not_done"] == ["Dust"]
    assert events[-1] == (m.EVENT_SESSION_ENDED, {"session_id": s["id"], "name": "Sat", "available_minutes": 60,
                                                   "done": record["done"], "not_done": ["Dust"]})
    assert model.sessions == {} and model.status(dust) == m.DUE and dust["last_done"] is None
    assert model.snapshot()["session_log"][0]["name"] == "Sat"
    for i in range(25):
        model.start_session(f"S{i}")
        model.end_session()
    assert len(model.data["session_log"]) == 20
    model.start_session("Sat")  # the name is free again


def test_sessions_open_more_than_a_day_end_at_midnight(model, clock):  # BR-SES-09, AT-11
    model.start_session("Old")
    clock.advance(1)
    model.start_session("New")
    clock.t += timedelta(minutes=1)
    assert [r["name"] for r in model.end_stale_sessions()] == ["Old"]
    assert [s["name"] for s in model.open_sessions()] == ["New"]


def test_removing_a_job_takes_it_out_of_its_session(model):  # BR-SES-06, AT-12
    model.add_job("Vacuum", 7)
    s = model.start_session("Sat", jobs=["Vacuum"])
    model.set_session_job("Vacuum")
    model.remove_job("Vacuum")
    assert s["job_ids"] == [] and s["ticks"] == {}


def test_add_and_remove_from_session(model):  # BR-SES-03
    model.add_job("Vacuum", 7)
    model.add_job("Dust", 7)
    model.start_session("Sat")
    model.add_to_session(["Vacuum", "Dust"])
    model.set_session_job("Dust")
    model.remove_from_session("Dust")
    s = model.find_session("Sat")
    assert len(s["job_ids"]) == 1 and s["ticks"] == {}
    assert model.find_job("Dust")["last_done"]  # it stays done
    with pytest.raises(m.HouseholdError, match="isn't in a session"):
        model.remove_from_session("Dust")
    with pytest.raises(m.HouseholdError, match="isn't in a session. Add it"):
        model.set_session_job("Dust")


def test_pick_groups_order(model, clock):  # BR-SES-02
    model.add_job("Done", 30, area_id="a")
    model.complete_job("Done")
    model.add_job("Idle", kind="adhoc", raised=False, area_id="a")
    model.add_job("Due", 7, area_id="a")
    model.add_job("Needed", kind="adhoc", area_id="a")
    model.add_job("Gone", kind="once", area_id="a")
    model.complete_job("Gone")
    groups = model.job_groups(["a"], picking=True)
    names = [model.find_job(i)["name"] for i in groups[0]["job_ids"]]
    assert names == ["Due", "Needed", "Idle", "Done"]
