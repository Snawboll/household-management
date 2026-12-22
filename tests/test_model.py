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
    job = model.add_job("  Change   the sheets ", 7, area_id="bedroom", owner="person.alex")
    assert job["name"] == "Change the sheets"
    assert model.status(job) == m.DUE
    model.complete_job("change the SHEETS", by="person.sam")
    assert job["last_done_by"] == "person.sam" and events[-1][0] == m.EVENT_JOB_DONE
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


def test_migrates_0_2_projects_and_backlog_to_jobs_and_a_sticky_session():  # NFR-02, NFR-04
    old = {
        "jobs": [{"id": "j", "name": "Sort cupboard", "every_days": 7, "last_done": None}],
        "project": {"area_id": "lounge", "state": "active", "created": "2026-12-03T09:00:00+11:00",
                    "started": "2026-12-03T09:00:00+11:00", "deadline": "2026-12-17",
                    "tasks": [{"id": "a", "name": "Wipe skirting", "done": True, "done_by": "person.alex"},
                              {"id": "b", "name": "Sort cupboard", "done": False, "done_by": None}]},
        "room_history": {}, "room_backlog": {"kitchen": ["Clean the oven"]}, "room_log": [],
    }
    data = m.normalise(old, {"lounge": "Lounge"})
    assert "room_backlog" not in data and "project" not in data and "room_tasks" not in data
    assert data["legacy_rooms"]["project"]["area_id"] == "lounge"  # kept for reference
    jobs = {j["name"]: j for j in data["jobs"]}
    # Room tasks are idle ad hoc jobs in their rooms; a clashing name gets a suffix.
    assert set(jobs) == {"Sort cupboard", "Wipe skirting", "Sort cupboard (room task)", "Clean the oven"}
    assert jobs["Clean the oven"]["kind"] == "adhoc" and jobs["Clean the oven"]["area_id"] == "kitchen"
    assert jobs["Clean the oven"]["raised"] is None
    [session] = data["sessions"].values()
    assert session["sticky"] and session["area_id"] == "lounge" and session["name"] == "Lounge"
    model = m.HouseholdModel(data, now=Clock().now, today=Clock().today)
    d = model.describe_session(session)
    assert [(j["name"], j["done"]) for j in d["jobs"]] == [("Wipe skirting", True), ("Sort cupboard (room task)", False)]
    assert d["jobs"][0]["done_by"] == "person.alex" and d["jobs"][1]["status"] == m.NEEDED  # still to do: raised
    assert m.normalise(data) == data  # once only
    model.set_session_job("Wipe skirting", False)  # untick: back as it was before
    assert jobs["Wipe skirting"]["last_done"] is None


def test_notes_on_jobs(model):  # BR-NOTE-01
    job = model.add_job("Clean the oven", 30, note="  Use the Oven Pride kit\nunder the sink   ")
    assert job["note"] == "Use the Oven Pride kit\nunder the sink"
    model.update_job(job["id"], note="")
    assert job["note"] == ""
    with pytest.raises(m.HouseholdError, match="500"):
        model.update_job(job["id"], note="x" * 501)
    assert m.normalise({"jobs": [{"id": "a", "name": "x", "every_days": 1, "last_done": None}]})["jobs"][0]["note"] == ""


def test_snapshot_sorts_by_due(model):
    model.add_job("Gutters", 90, last_done=datetime(2026, 11, 1, tzinfo=AEST))
    model.add_job("Sheets", 7)
    snap = model.snapshot()
    assert [j["name"] for j in snap["jobs"]] == ["Sheets", "Gutters"]
    assert "project" not in snap


def test_normalise_fills_missing():  # NFR-05
    data = m.normalise({"jobs": [{"id": "a", "name": "x", "every_days": 7, "last_done": None}]})
    job = data["jobs"][0]
    assert job["owner"] is None and (job["materials"], job["stages"], job["stage"], job["lead_days"]) == ([], [], 0, None)
    assert (job["stage_waits"], job["last_started"], job["last_round"]) == ([], None, None)
    assert (job["action"], job["object"]) == (None, None)


# ===================================================================== kinds, estimates, rooms
# Ad hoc jobs (BR-ADHOC), estimates (BR-TIME-01), minutes taken (BR-JOB-06), jobs by room (BR-JOB-05).


def test_new_recurring_job_with_no_last_done_is_due_today(model):  # BR-JOB-02
    job = model.add_job("Mop the floors", 7)
    d = model.describe_job(job)
    assert job["kind"] == m.RECURRING and d["status"] == m.DUE
    assert d["next_due"] == "2026-12-03" and d["days_until_due"] == 0 and d["raised_days"] is None


def test_new_adhoc_job_is_needed_with_no_due_date(model, clock):  # BR-ADHOC-01/03/04
    job = model.add_job("Clean the windows", kind="adhoc", area_id="lounge")
    d = model.describe_job(job)
    assert job["kind"] == m.ADHOC and job["every_days"] is None
    assert d["status"] == m.NEEDED and d["next_due"] is None and d["days_until_due"] is None
    assert job["raised"] == clock.now().isoformat() and d["raised_days"] == 0
    clock.advance(4)  # how long ago it was raised shows; nothing happens on its own
    assert model.describe_job(job)["raised_days"] == 4 and model.status(job) == m.NEEDED
    quiet = model.add_job("Defrost the freezer", 30, kind="ad hoc", raised=False)  # every_days ignored
    assert quiet["every_days"] is None and quiet["raised"] is None and model.status(quiet) == m.IDLE


def test_done_on_a_raised_adhoc_job_makes_it_idle_and_keeps_it(model, events):  # BR-ADHOC-02
    job = model.add_job("Clean the windows", kind="adhoc")
    model.complete_job("clean the windows", by="person.alex", minutes=40)
    assert model.status(job) == m.IDLE and job["raised"] is None
    assert job["last_done"] and job["last_done_by"] == "person.alex"
    assert job in model.jobs and model.snapshot()["jobs"][0]["name"] == "Clean the windows"
    assert events[-1] == (m.EVENT_JOB_DONE, {"job_id": job["id"], "name": "Clean the windows", "by": "person.alex",
                                             "area_id": None, "kind": "adhoc", "minutes": 40,
                                                 "session_id": None})


def test_raise_job_on_an_idle_job_makes_it_needed(model, clock):  # BR-ADHOC-02
    job = model.add_job("Clean the windows", kind="adhoc", raised=False)
    model.raise_job(job["id"])
    assert model.status(job) == m.NEEDED and job["raised"] == clock.now().isoformat()
    clock.advance(2)
    assert model.describe_job(job)["raised_days"] == 2
    model.raise_job("Clean the windows")  # raised again does nothing; it keeps its age
    assert model.describe_job(job)["raised_days"] == 2
    model.add_job("Sheets", 7)
    with pytest.raises(m.HouseholdError, match="Only ad hoc"):
        model.raise_job("Sheets")


def test_add_recurring_job_without_every_days_is_refused(model):  # BR-JOB-01
    with pytest.raises(m.HouseholdError, match=r"recurring job, so it needs how often it repeats \(every_days"):
        model.add_job("Mop the floors")
    with pytest.raises(m.HouseholdError, match="needs how often"):
        model.add_job("Mop the floors", kind="recurring")
    with pytest.raises(m.HouseholdError, match="recurring, ad hoc or once-off"):
        model.add_job("Mop the floors", 7, kind="sometimes")
    assert model.jobs == []


def test_estimate_must_be_1_to_1440_minutes(model):  # BR-TIME-01
    for bad in (0, 1441, -5, 12.5, "soon"):
        with pytest.raises(m.HouseholdError, match="estimate"):
            model.add_job(f"Job {bad}", 7, estimate_minutes=bad)
    assert model.jobs == []
    job = model.add_job("Clean the oven", 30, estimate_minutes=1440)
    assert job["estimate_minutes"] == 1440
    assert model.add_job("Bins", 7, estimate_minutes=1)["estimate_minutes"] == 1
    model.update_job(job["id"], estimate_minutes=20)
    for bad in (0, 1441):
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
        model.complete_job("Vacuum", by="person.sam", minutes=10 + i)
        clock.advance(1)
    model.complete_job("Vacuum")  # no minutes: no row
    assert len(job["durations"]) == 10 and [r["minutes"] for r in job["durations"]][:2] == [12, 13]
    assert job["durations"][-1]["by"] == "person.sam" and job["durations"][-1]["at"].startswith("2026-12-14")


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


def test_jobs_are_grouped_by_room_then_ordered(model, clock):  # BR-JOB-05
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


def test_sticky_session_never_pauses_jobs_in_its_room(model):  # BR-JOB-08
    job = model.add_job("Wipe the benches", 1, area_id="kitchen")
    model.start_session(sticky=True, area_id="kitchen", room_name="Kitchen", jobs=["Wipe the benches"])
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


# ================================================================ once-off jobs


def test_once_off_job_is_needed_then_done_then_tidied_after_a_week(model, clock):  # BR-ONCE-01..03
    job = model.add_job("Fix the gate", kind="one-off", every_days=7, estimate_minutes=45)
    assert job["kind"] == m.ONCE and job["every_days"] is None and job["raised"]
    assert model.status(job) == m.NEEDED and model.next_due(job) is None
    clock.advance(2)
    assert model.describe_job(job)["raised_days"] == 2
    model.complete_job("Fix the gate", by="person.sam")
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


# ================================================================ sessions


def test_start_session_with_default_name_and_jobs(model, clock):  # BR-SES-01
    model.add_job("Vacuum", 7, estimate_minutes=30)
    model.add_job("Dust", 14)
    s = model.start_session(jobs=["vacuum", "Dust", "Vacuum"], available_minutes=60, by="person.alex")
    assert s["name"] == "Session Thu 3 Dec" and s["started_by"] == "person.alex"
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


def test_tick_marks_done_untick_restores(model, clock, events):  # BR-SES-04/05
    job = model.add_job("Windows", kind="adhoc")
    before = {**job, "durations": list(job["durations"])}
    s = model.start_session("Sat", jobs=["Windows"])
    model.set_session_job("Windows", True, minutes=25, by="person.sam")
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
    model.complete_job("Bins", by="person.alex")  # done elsewhere: ticked here too
    later = job["last_done"]
    s = model.find_session("Sat")
    assert s["ticks"][job["id"]]["at"] == later
    job["last_done"] = "2026-12-03T10:00:00+11:00"  # changed again outside the session
    model.set_session_job("Bins", False)
    assert job["last_done"] == "2026-12-03T10:00:00+11:00" and s["ticks"] == {}


def test_completing_a_job_elsewhere_ticks_it_in_its_session(model):  # BR-SES-04
    model.add_job("Bins", 7)
    s = model.start_session("Sat", jobs=["Bins"])
    model.complete_job("Bins", by="person.alex")
    assert model.describe_session(s)["done"] == 1


def test_end_session_logs_and_leaves_the_rest(model, clock, events):  # BR-SES-07/08
    model.add_job("Vacuum", 7, estimate_minutes=30)
    dust = model.add_job("Dust", 30)  # not a routine: not spread around the vacuuming
    s = model.start_session("Sat", 60, ["Vacuum", "Dust"])
    model.set_session_job("Vacuum", minutes=20, by="person.alex")
    record = model.end_session("sat", by="person.alex")
    assert record["done"] == [{"name": "Vacuum", "minutes": 20, "by": "person.alex"}]
    assert record["not_done"] == ["Dust"]
    assert events[-1] == (m.EVENT_SESSION_ENDED, {"session_id": s["id"], "name": "Sat", "available_minutes": 60,
                                                   "done": record["done"], "not_done": ["Dust"],
                                                   "sticky": False, "area_id": None})
    assert model.sessions == {} and model.status(dust) == m.DUE and dust["last_done"] is None
    assert model.snapshot()["session_log"][0]["name"] == "Sat"
    for i in range(25):
        model.start_session(f"S{i}")
        model.end_session()
    assert len(model.data["session_log"]) == 20
    model.start_session("Sat")  # the name is free again


def test_sessions_open_more_than_a_day_end_at_midnight(model, clock):  # BR-SES-09
    model.start_session("Old")
    clock.advance(1)
    model.start_session("New")
    clock.t += timedelta(minutes=1)
    assert [r["name"] for r in model.end_stale_sessions()] == ["Old"]
    assert [s["name"] for s in model.open_sessions()] == ["New"]


def test_removing_a_job_takes_it_out_of_its_session(model):  # BR-SES-06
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


# ================================================================ hooks, stages, sticky sessions
# AT-nn are the acceptance tests in the Jobs system specification 0.7-draft.1, section 11.


def _due_in(model, clock, name, every, due_in_days, **kw):
    """A recurring job due due_in_days from now."""
    last = clock.now() - timedelta(days=every - due_in_days)
    return model.add_job(name, every, last_done=last, **kw)


def test_coming_due_fires_once_per_due_date(model, clock, events):  # BR-DUE-01/04/05, BR-MAT-02
    job = _due_in(model, clock, "Rego", 30, 8, lead_days=7, materials=["form"])
    assert model.check_coming_due() == []
    clock.advance(1)
    assert model.check_coming_due() == [job]
    e = [x for x in events if x[0] == m.EVENT_COMING_DUE]
    assert len(e) == 1 and e[0][1]["job_id"] == job["id"] and e[0][1]["days_until_due"] == 7
    assert e[0][1]["materials"] == ["form"]  # materials go out with it, nothing else happens
    clock.advance(1)
    assert model.check_coming_due() == []  # not again for the same due date (kept in coming_due_for)
    assert job["coming_due_for"] == model.next_due(job).isoformat()


def test_coming_due_again_after_snooze_and_never_for_adhoc(model, clock, events):  # BR-DUE-05/06
    job = _due_in(model, clock, "Filter", 30, 3, lead_days=3)
    assert model.check_coming_due() == [job]
    model.snooze_job("Filter", 5)  # due in 8
    assert model.check_coming_due() == []
    clock.advance(5)
    assert model.check_coming_due() == [job]  # 3 days before the new date
    adhoc = model.add_job("Batteries", kind="adhoc", lead_days=3)
    assert adhoc["lead_days"] is None and model.check_coming_due() == []
    with pytest.raises(m.HouseholdError, match="between 0 and 60"):
        model.update_job("Filter", lead_days=61)


def test_coming_due_is_skipped_if_done_first(model, clock):  # BR-DUE-05
    job = _due_in(model, clock, "Bins", 7, 5, lead_days=2)
    model.complete_job("Bins")
    clock.advance(4)
    assert model.check_coming_due() == []
    clock.advance(1)  # 2 days before the next due date
    assert model.check_coming_due() == [job]


def test_skip_and_snooze(model, clock, events):  # BR-SKIP-01..05
    job = _due_in(model, clock, "Sheets", 7, 0)
    done = job["last_done"]
    model.skip_job("Sheets")
    assert model.describe_job(job)["days_until_due"] == 7 and job["last_done"] == done
    assert events[-1][0] == m.EVENT_SKIPPED and events[-1][1]["next_due"] == job["due_override"]
    late = _due_in(model, clock, "Gutters", 7, -20)
    model.skip_job("Gutters")
    assert model.describe_job(late)["days_until_due"] == 7  # from today
    # (with every 30: a weekly job's "soon" window is only 1 day, so 3 days out it's "done")
    soon = _due_in(model, clock, "Mop", 30, 0)
    model.snooze_job("Mop")
    assert model.describe_job(soon)["days_until_due"] == 3 and model.status(soon) == m.SOON  # BR-JOB-03
    model.skip_job("Mop")  # counts from the snoozed date
    assert model.describe_job(soon)["days_until_due"] == 33
    model.complete_job("Mop")
    assert soon["due_override"] is None and model.describe_job(soon)["days_until_due"] == 30
    with pytest.raises(m.HouseholdError, match="1 to 30"):
        model.snooze_job("Mop", 31)
    model.add_job("Fix gate", kind="once")
    with pytest.raises(m.HouseholdError, match="Only recurring jobs can be skipped"):
        model.skip_job("Fix gate")


def test_stages(model, clock, events):  # BR-STAGE-01..05, BR-STAGE-07, BR-MAT-01
    job = model.add_job("Dishwasher", kind="adhoc", stages="Fill, Put on, Empty")
    assert job["stages"] == ["Fill", "Put on", "Empty"]
    d = model.describe_job(job)
    assert (d["stage_name"], d["stage_number"], d["stage_count"]) == ("Fill", 1, 3)
    model.complete_stage("Dishwasher", by="person.alex")
    model.complete_stage("Dishwasher")
    stage_events = [x for x in events if x[0] == m.EVENT_STAGE_DONE]
    assert len(stage_events) == 2 and stage_events[0][1]["stage"] == "Fill"
    assert model.describe_job(job)["stage_name"] == "Empty" and job["last_done"] is None
    model.complete_stage("Dishwasher")  # the last stage completes the job
    assert job["last_done"] and job["stage"] == 0 and job["stage_ticks"] == []
    assert events[-1][0] == m.EVENT_JOB_DONE
    model.complete_stage("Dishwasher")
    model.complete_job("Dishwasher")  # the whole job, whatever stage
    assert job["stage"] == 0
    model.complete_stage("Dishwasher")
    model.set_stages("Dishwasher", ["Load", "Run"])
    assert (job["stages"], job["stage"], job["stage_ticks"]) == (["Load", "Run"], 0, [])
    model.set_stages("Dishwasher", [])
    assert job["stages"] == [] and model.describe_job(job)["stage_name"] is None
    with pytest.raises(m.HouseholdError, match="at least 2"):
        model.set_stages("Dishwasher", ["One"])
    with pytest.raises(m.HouseholdError, match="all be different"):
        model.set_stages("Dishwasher", ["A", "a"])
    with pytest.raises(m.HouseholdError, match="up to 20"):
        model.update_job("Dishwasher", materials=[f"m{i}" for i in range(21)])
    plain = model.add_job("Bins", 7)
    model.complete_stage("Bins")  # no stages: just done
    assert plain["last_done"]


def test_staged_job_in_a_session_completes_whole_and_untick_restores(model):  # BR-STAGE-06, BR-SES-05
    job = model.add_job("Dishwasher", kind="adhoc", stages=["Fill", "Put on", "Empty"])
    model.complete_stage("Dishwasher")
    model.start_session("Sat", jobs=["Dishwasher"])
    model.set_session_job("Dishwasher")
    assert job["stage"] == 0 and job["last_done"]
    model.set_session_job("Dishwasher", False)
    assert job["stage"] == 1 and len(job["stage_ticks"]) == 1 and job["last_done"] is None


def test_sticky_sessions(model, clock):  # BR-SES-09, BR-SES-12..15
    s = model.start_session(sticky=True, area_id="kitchen", room_name="Kitchen")
    assert s["name"] == "Kitchen" and s["sticky"]
    clock.advance(2)
    assert model.end_stale_sessions() == [] and model.find_session("Kitchen")
    model.add_to_session("Clean oven hood", "Kitchen")
    job = model.find_job("Clean oven hood")
    assert job["kind"] == m.ONCE and job["area_id"] == "kitchen" and job["id"] in s["job_ids"]
    model.add_job("Mop", 7, area_id="lounge")  # BR-SES-13: any job, from any room, can go in
    model.add_to_session("Mop", "Kitchen")
    assert model.find_job("Mop")["id"] in s["job_ids"]
    with pytest.raises(m.HouseholdError, match="already has a sticky session"):
        model.start_session(sticky=True, area_id="kitchen", room_name="Kitchen")
    with pytest.raises(m.HouseholdError, match="needs a room"):
        model.start_session(sticky=True)
    model.start_session("Saturday")
    with pytest.raises(m.HouseholdError, match="no job called"):  # a normal session still refuses
        model.add_to_session("Nope", "Saturday")
    record = model.end_session("Kitchen")
    assert record["sticky"] and record["area_id"] == "kitchen" and record["not_done"] == ["Clean oven hood", "Mop"]
    assert model.status(job) == m.NEEDED  # stays on the list


# ================================================================ stages over days


def test_stage_waits_parse_and_round_trip(model):  # BR-STAGE-08
    job = model.add_job("Board", 90, stages=["Sand", "Oil +1d", "Buff + 2 hours"])
    assert job["stages"] == ["Sand", "Oil", "Buff"] and job["stage_waits"] == [0, 24, 2]
    model.update_job("Board", stages=["Sand", "Oil +2d", "Buff +2h"])  # only the waits changed
    assert job["stage_waits"] == [0, 48, 2]
    plain = model.add_job("Dishwasher", 1, stages="Fill, Put on, Empty")
    assert plain["stage_waits"] == []  # no stage waits: nothing stored
    with pytest.raises(m.HouseholdError, match="first stage can't wait"):
        model.add_job("Bad", 7, stages=["Sand +1d", "Oil"])
    with pytest.raises(m.HouseholdError, match="1 hour to 30 days"):
        model.add_job("Bad", 7, stages=["Sand", "Oil +31d"])
    with pytest.raises(m.HouseholdError, match="all be different"):
        model.add_job("Bad", 7, stages=["Sand", "sand +1d"])


def test_started_job_is_in_progress_and_waits(model, clock):  # BR-STAGE-08/09
    job = model.add_job("Board", 90, stages=["Sand", "Oil +1d"])
    other = model.add_job("Bins", 7)
    assert model.status(job) == m.DUE
    model.complete_stage("Board")
    assert model.status(job) == m.IN_PROGRESS
    d = model.describe_job(job)
    assert d["round_started"] == clock.now().isoformat()
    assert d["stage_ready_at"] == (clock.now() + timedelta(days=1)).isoformat()
    assert model.job_rank(job)[0] == 2  # waiting: below what's due
    assert model.job_rank(other)[0] == 0
    clock.advance(1)
    assert model.job_rank(job) < model.job_rank(other)  # ready: on top
    model.complete_stage("Board")
    assert model.status(job) == m.DONE


def test_tick_ahead_and_untick(model, events):  # BR-STAGE-11
    job = model.add_job("Dishwasher", 1, stages=["Fill", "Put on", "Empty"])
    model.complete_stage("Dishwasher", stage="Put on", by="person.alex")  # Fill and Put on
    assert job["stage"] == 2 and [t["stage"] for t in job["stage_ticks"]] == [0, 1]
    assert [e[1]["stage"] for e in events if e[0] == m.EVENT_STAGE_DONE] == ["Fill", "Put on"]
    with pytest.raises(m.HouseholdError, match="already ticked"):
        model.complete_stage("Dishwasher", stage=1)
    model.untick_stage("Dishwasher")  # the last one ticked: Put on
    assert job["stage"] == 1 and len(job["stage_ticks"]) == 1
    model.untick_stage("Dishwasher", stage="fill")
    assert job["stage"] == 0 and job["stage_ticks"] == [] and model.status(job) == m.DUE
    with pytest.raises(m.HouseholdError, match="No stage"):
        model.untick_stage("Dishwasher")
    with pytest.raises(m.HouseholdError, match="no stage called"):
        model.complete_stage("Dishwasher", stage="Dry")
    with pytest.raises(m.HouseholdError, match="stages 1 to 3"):
        model.complete_stage("Dishwasher", stage=4)


def test_untick_reopens_a_finished_round(model, clock):  # BR-STAGE-11
    job = model.add_job("Dishwasher", 1, stages=["Fill", "Put on", "Empty"])
    before = model.add_job("Bins", 7)  # unrelated
    model.complete_stage("Dishwasher", stage=3, by="person.sam")
    assert job["last_done"] and model.describe_job(job)["finished_ticks"]
    model.untick_stage("Dishwasher")  # a mis-tap on Empty
    assert job["last_done"] is None and job["stage"] == 2 and model.status(job) == m.IN_PROGRESS
    assert model.describe_job(job)["finished_ticks"] is None
    model.complete_stage("Dishwasher")
    model.complete_job("Bins")
    assert before["last_done"]
    model.complete_stage("Dishwasher")  # a new round started: the finished one can't be unticked now
    with pytest.raises(m.HouseholdError, match="isn't ticked"):
        model.untick_stage("Dishwasher", stage="Empty")


def test_untick_after_finishing_in_a_session_drops_the_session_tick(model):  # BR-STAGE-11, BR-SES-04
    job = model.add_job("Dishwasher", 1, stages=["Fill", "Empty"])
    model.start_session("Sat", jobs=["Dishwasher"])
    model.complete_stage("Dishwasher", stage="Empty")
    assert job["id"] in model.find_session("Sat")["ticks"]
    model.untick_stage("Dishwasher", stage="Empty")
    assert job["id"] not in model.find_session("Sat")["ticks"] and job["last_done"] is None


def test_due_counts_from_when_the_round_began(model, clock):  # BR-STAGE-10
    job = model.add_job("Dishwasher", 1, stages=["Fill", "Put on", "Empty"])
    clock.t = clock.t.replace(hour=20)  # Thu 8pm: load and run it
    model.complete_stage("Dishwasher", stage="Put on")
    clock.t = clock.t.replace(hour=7) + timedelta(days=1)  # Fri 7am: empty it
    model.complete_stage("Dishwasher")
    assert job["last_started"] < job["last_done"]
    assert model.next_due(job) == clock.today()  # tonight's load is due today
    plain = model.add_job("Bins", 7)
    model.complete_job("Bins")
    assert plain["last_started"] == plain["last_done"]


# ================================================================ the timer


def test_timer_records_minutes(model, clock):  # BR-TIME-02..05
    job = model.add_job("Oven", 90)
    clock.t = clock.t.replace(hour=10, minute=0)
    model.start_timer("Oven", by="person.alex")
    assert job["timer"]["by"] == "person.alex"
    clock.t = clock.t.replace(minute=30, second=10)
    model.start_timer("Oven")  # again while running: nothing changes
    assert model.timer_minutes(job) == 31  # rounded up
    model.stop_timer("Oven")
    assert job["timer"] is None and job["durations"][-1]["minutes"] == 31 and job["durations"][-1]["timed"]
    assert job["last_done"] is None  # stopping alone doesn't mark it done
    with pytest.raises(m.HouseholdError, match="no timer running"):
        model.stop_timer("Oven")
    model.start_timer("Oven")
    model.cancel_timer("Oven")  # BR-TIME-04
    assert job["timer"] is None and len(job["durations"]) == 1


def test_done_with_timer_running_records_it(model, clock):  # BR-TIME-03
    job = model.add_job("Oven", 90)
    model.start_timer("Oven")
    clock.t += timedelta(minutes=20)
    model.start_session("Sat", jobs=["Oven"])
    model.set_session_job("Oven")
    assert job["timer"] is None and job["last_done"] and job["durations"][-1]["minutes"] == 20
    assert model.find_session("Sat")["ticks"][job["id"]]["at"] == job["last_done"]
    other = model.add_job("Bins", 7)
    model.start_timer("Bins")
    clock.t += timedelta(minutes=5)
    model.stop_timer("Bins", complete=True)
    assert other["last_done"] and other["durations"][-1] == {
        "at": other["last_done"], "minutes": 5, "by": None, "timed": True}


def test_stale_timer_records_nothing(model, clock):  # BR-TIME-06
    job = model.add_job("Oven", 90)
    model.start_timer("Oven")
    clock.t += timedelta(hours=13)
    assert model.describe_job(job)["timer_stale"]
    model.stop_timer("Oven")
    assert job["durations"] == [] and job["timer"] is None
    model.start_timer("Oven")
    clock.t += timedelta(hours=13)
    model.complete_job("Oven")
    assert job["durations"] == [] and job["last_done"]
    model.start_timer("Oven")
    clock.t += timedelta(hours=13)
    model.stop_timer("Oven", minutes=45)  # typed in: kept, but not as a timed run
    assert job["durations"][-1]["minutes"] == 45 and not job["durations"][-1]["timed"]


def test_measured_time(model, clock):  # BR-TIME-07
    job = model.add_job("Oven", 90, estimate_minutes=40)
    for minutes in (20, 22):
        model.start_timer("Oven")
        clock.t += timedelta(minutes=minutes)
        model.stop_timer("Oven", complete=True)
    assert model.describe_job(job)["measured_minutes"] is None  # 2 runs
    model.complete_job("Oven", minutes=90)  # typed, not timed: not counted
    for minutes in (30, 25, 21):
        model.start_timer("Oven")
        clock.t += timedelta(minutes=minutes)
        model.stop_timer("Oven", complete=True)
    assert model.describe_job(job)["measured_minutes"] == 22  # median of 20, 22, 30, 25, 21
    assert job["estimate_minutes"] == 40  # never changed by itself


def test_held_stage_waits_until_released(model, clock):  # BR-STAGE-12
    job = model.add_job("Dishwasher", 1, stages=["Fill", "Put on", "Empty"])
    model.add_job("Bins", 1)
    with pytest.raises(m.HouseholdError, match="no stages"):
        model.hold_stage("Bins")
    model.complete_stage("Dishwasher", stage="Put on")
    until = clock.now() + timedelta(hours=2)
    model.hold_stage("Dishwasher", "Dishwasher running", until)
    d = model.describe_job(job)
    assert d["stage_held"] and d["stage_hold_reason"] == "Dishwasher running" and d["stage_hold_until"] == until.isoformat()
    assert model.job_rank(job)[0] == 2  # waiting, not on top
    at = job["stage_hold"]["at"]
    model.hold_stage("Dishwasher", until=until + timedelta(minutes=10))  # a new finish time keeps the reason
    assert job["stage_hold"]["at"] == at and job["stage_hold"]["reason"] == "Dishwasher running"
    model.release_stage("Dishwasher")
    assert not model.describe_job(job)["stage_held"] and model.job_rank(job)[0] == 0
    model.hold_stage("Dishwasher")
    model.complete_stage("Dishwasher")  # ticking clears it
    assert job["stage_hold"] is None and model.status(job) != m.IN_PROGRESS


def test_a_hold_nothing_releases_lapses(model, clock):  # BR-STAGE-12
    job = model.add_job("Dishwasher", 1, stages=["Put on", "Empty"])
    model.complete_stage("Dishwasher")
    model.hold_stage("Dishwasher", "Running")
    clock.advance(1)
    d = model.describe_job(job)
    assert not d["stage_held"] and d["stage_hold_reason"] is None


def test_new_jobs_start_spread_out(model, clock):  # BR-JOB-02a
    first = model.add_job("Mop", 7)
    second = model.add_job("Dust", 7)
    third = model.add_job("Windows", 30)
    today = clock.today()
    assert model.next_due(first) == today and model.next_due(second) == today + timedelta(days=1)
    assert model.next_due(third) == today  # routines and longer jobs are spread separately
    model.add_job("Bins", 7, last_done=clock.now())  # done before: due from then
    assert model.add_job("Feed the cat", 1)["due_override"] == today.isoformat()


def test_fresh_start_spreads_never_done_jobs(model, clock):  # BR-JOB-02a
    jobs = [model.add_job(f"Job {i}", 30) for i in range(4)]
    done = model.add_job("Done one", 30, last_done=clock.now())
    for j in jobs:
        j["due_override"] = None  # as made before 0.14: all due at once
    clock.advance(10)
    assert model.fresh_start_count() == 4
    moved = model.fresh_start()
    assert done not in moved and len(moved) == 4
    days = sorted(model.next_due(j) for j in jobs)
    assert len(set(days)) == 4 and days[0] >= clock.today() and days[-1] < clock.today() + timedelta(days=30)
    assert model.fresh_start_count() == 1  # the one placed on today


def test_overdue_is_in_proportion(model, clock):  # BR-DUE-07
    weekly = model.add_job("Weekly", 7, last_done=clock.now())
    yearly = model.add_job("Yearly", 365, last_done=clock.now())
    clock.advance(8)  # weekly a day late
    assert model.status(weekly) == m.DUE and not model.is_overdue(weekly)
    clock.advance(1)  # two days late
    assert model.is_overdue(weekly) and model.describe_job(weekly)["overdue"]
    clock.advance(365 - 9 + 14)  # yearly two weeks late: due, not overdue
    assert model.status(yearly) == m.DUE and not model.is_overdue(yearly)
    clock.advance(92 - 14)
    assert model.is_overdue(yearly)
    assert not model.describe_job(weekly)["routine"]  # BR-UI-15: only the Routine label makes one


def test_action_object_and_routine_label(model):  # BR-JOB-10, BR-UI-15
    oven = model.add_job("Clean the oven", 90, action="clean", object="oven")
    assert oven["action"] == "Clean" and oven["object"] == "Oven"
    daily = model.add_job("Feed the cat", 1)
    assert not model.is_routine(daily)  # how often doesn't matter: only the label does
    model.routine_check = lambda job_id: job_id == oven["id"]
    assert model.describe_job(oven)["routine"] and not model.describe_job(daily)["routine"]
    model.update_job("Clean the oven", action="", object=None)
    assert oven["action"] is None and oven["object"] is None
    with pytest.raises(m.HouseholdError, match="must be one of"):
        model.update_job("Clean the oven", action="Polish")


# ================================================================ due dates and next-time person


def test_set_due_date_on_a_recurring_job(model, clock):  # BR-SKIP-06
    job = _due_in(model, clock, "Mop", 30, 10)
    today = clock.today()
    model.set_due_date("Mop", today)  # brought forward
    assert model.status(job) == m.DUE and model.describe_job(job)["days_until_due"] == 0
    model.set_due_date("Mop", (today + timedelta(days=40)).isoformat())  # pushed back, as a string
    assert model.describe_job(job)["days_until_due"] == 40 and model.status(job) == m.DONE
    model.set_due_date("Mop", None)  # back to the schedule
    assert model.describe_job(job)["days_until_due"] == 10
    model.set_due_date("Mop", today + timedelta(days=2))
    model.complete_job("Mop")  # done: back to the schedule from today
    assert job["due_override"] is None and model.describe_job(job)["days_until_due"] == 30
    with pytest.raises(m.HouseholdError, match="today or a later date"):
        model.set_due_date("Mop", today - timedelta(days=1))
    with pytest.raises(m.HouseholdError, match="isn't a date"):
        model.set_due_date("Mop", "next week")


def test_set_due_date_on_ad_hoc_and_once_off_jobs(model, clock):  # BR-SKIP-06
    today = clock.today()
    idle = model.add_job("Clean the windows", kind="adhoc", raised=False)
    assert model.describe_job(idle)["next_due"] is None and model.status(idle) == m.IDLE
    model.set_due_date("Clean the windows", today + timedelta(days=20))
    assert model.status(idle) == m.IDLE and model.describe_job(idle)["days_until_due"] == 20
    model.set_due_date("Clean the windows", today + timedelta(days=5))
    assert model.status(idle) == m.SOON  # coming up in its last week
    clock.advance(5)
    assert model.status(idle) == m.DUE and not model.is_overdue(idle)
    clock.advance(2)
    assert model.is_overdue(idle)  # 2 days late
    model.complete_job("Clean the windows")
    assert model.status(idle) == m.IDLE and model.next_due(idle) is None
    raised = model.add_job("Batteries", kind="adhoc")
    model.set_due_date("Batteries", clock.today() + timedelta(days=3))
    assert model.status(raised) == m.NEEDED  # still needed until the day
    once = model.add_job("Fix the gate", kind="once")
    model.set_due_date("Fix the gate", clock.today())
    assert model.status(once) == m.DUE
    model.complete_job("Fix the gate")
    assert model.status(once) == m.DONE and model.next_due(once) is None
    # Ordered with what's due in its room, not with the idle or done ones.
    assert model.job_rank(once)[0] == 5 and model.job_rank(raised)[0] == 1
    model.update_job("Batteries", note="AA")  # an edit keeps the date
    assert model.next_due(raised) is not None
    model.update_job("Batteries", kind="once")  # a new kind doesn't
    assert model.next_due(raised) is None


def test_next_time_person(model, clock):  # BR-JOB-11
    job = model.add_job("Mop", 7, owner="person.alex", stages=["Fill", "Mop"])
    model.assign_job("Mop", "person.sam")
    assert job["assignee"] == "person.sam" and job["owner"] == "person.alex"
    model.skip_job("Mop")
    assert job["assignee"] == "person.sam"  # only done clears it
    model.complete_stage("Mop")
    assert job["assignee"] == "person.sam"  # a stage isn't the whole job
    model.complete_stage("Mop")
    assert job["assignee"] is None and job["owner"] == "person.alex"
    model.untick_stage("Mop")  # unticking the finished round brings it back
    assert job["assignee"] == "person.sam"
    model.assign_job("Mop", None)
    assert job["assignee"] is None


# ------------------------------------------------------------------ undo a Done (BR-UNDO)

def test_undo_done_puts_everything_back(model, clock, events):  # BR-UNDO-01
    model.features = frozenset({"undo"})
    job = model.add_job("Mop", 7, last_done=clock.now() - timedelta(days=9), owner="person.alex")
    model.assign_job("Mop", "person.sam")
    model.set_due_date("Mop", clock.today() + timedelta(days=1))
    before = {k: job[k] for k in ("last_done", "last_done_by", "last_started", "due_override", "assignee", "raised")}
    session = model.start_session(name="Sat", jobs=["Mop"])
    clock.t += timedelta(hours=1)
    model.complete_job("Mop", by="person.sam", minutes=12)
    assert model.describe_job(job)["can_undo"] and session["ticks"]
    model.undo_done("Mop", by="person.sam")
    assert {k: job[k] for k in before} == before
    assert job["durations"] == [] and session["ticks"] == {} and job["done_undo"] is None
    assert events[-1] == (m.EVENT_UNDONE, {"job_id": job["id"], "name": "Mop", "by": "person.sam", "area_id": None})
    # One level only.
    with pytest.raises(m.HouseholdError, match="no Done to undo"):
        model.undo_done("Mop")


def test_undo_done_window(model, clock):  # BR-UNDO-02
    model.add_job("Mop", 7)
    model.complete_job("Mop")
    clock.t += timedelta(hours=24, minutes=1)
    assert not model.can_undo(model.find_job("Mop"))
    with pytest.raises(m.HouseholdError, match="24 hours"):
        model.undo_done("Mop")
    # Done again: only that Done can be undone, and the one before stays.
    first = model.find_job("Mop")["last_done"]
    model.complete_job("Mop")
    model.undo_done("Mop")
    assert model.find_job("Mop")["last_done"] == first
    # Unticked in its session: nothing left to undo.
    model.start_session(name="Sat", jobs=["Mop"])
    model.set_session_job("Mop", True)
    model.set_session_job("Mop", False)
    assert not model.can_undo(model.find_job("Mop"))


def test_undo_done_once_off_and_staged(model, clock):  # BR-UNDO-01
    once = model.add_job("Fix the gate", kind="once")
    model.complete_job("Fix the gate")
    assert model.status(once) == m.DONE
    model.undo_done("Fix the gate")
    assert model.status(once) == m.NEEDED
    clock.advance(8)
    assert model.tidy_once_jobs() == [] and model.find_job("Fix the gate")  # not removed
    wash = model.add_job("Washing", 7, stages=["Fill", "Put on", "Empty"])
    for _ in range(3):
        model.complete_stage("Washing")
    assert wash["stage_ticks"] == [] and wash["last_done"]
    model.undo_done("Washing")  # back to Empty not ticked
    assert wash["last_done"] is None and wash["stage"] == 2 and [t["stage"] for t in wash["stage_ticks"]] == [0, 1]
    # A stage ticked since: the Done can't be undone.
    for _ in range(1):
        model.complete_stage("Washing")
    model.complete_stage("Washing")
    assert not model.can_undo(wash)


def test_undo_done_feature_off(model):  # BR-UNDO-04, feature off: undo
    model.add_job("Mop", 7)
    model.complete_job("Mop")
    assert model.describe_job(model.find_job("Mop"))["can_undo"] is False


# ------------------------------------------------------------------ fixed schedules (BR-SCHED)
# The clock starts on Thursday 3 Dec 2026.

@pytest.fixture
def sched(model):
    model.features = frozenset({"fixed_schedule"})
    return model


def test_schedule_rules_and_text():  # BR-SCHED-02/03/05
    for rule, text, gap in (
        ("FREQ=WEEKLY;BYDAY=TU", "Every Tue", 7),
        ("RRULE:freq=weekly;interval=2;byday=TH,MO", "Every 2 weeks on Mon, Thu", 7),
        ("FREQ=WEEKLY;BYDAY=MO,WE,FR", "Every Mon, Wed, Fri", 2),
        ("FREQ=MONTHLY;BYMONTHDAY=1", "Monthly on the 1st", 30),
        ("FREQ=MONTHLY;BYMONTHDAY=-1", "Monthly on the last day", 30),
        ("FREQ=MONTHLY;BYDAY=1SA", "Monthly on the first Sat", 30),
        ("FREQ=MONTHLY;BYDAY=-1FR", "Monthly on the last Fri", 30),
    ):
        assert m.rule_text(rule) == text and m.rule_gap(rule) == gap
    for bad in ("FREQ=DAILY", "FREQ=WEEKLY", "FREQ=WEEKLY;INTERVAL=5;BYDAY=MO", "FREQ=MONTHLY;BYMONTHDAY=30",
                "FREQ=MONTHLY;BYDAY=5SA", "FREQ=WEEKLY;BYDAY=XX", "FREQ=MONTHLY;INTERVAL=2;BYMONTHDAY=1", "nonsense"):
        with pytest.raises(m.HouseholdError, match="isn't a schedule"):
            m.parse_rule(bad)


def test_fixed_schedule_due_dates(sched, clock):  # BR-SCHED-01/03/04
    job = sched.add_job("Bins", 3)
    sched.update_job("Bins", schedule_rule="FREQ=WEEKLY;BYDAY=TU")
    assert job["every_days"] == 7 and job["due_override"] is None
    assert sched.next_due(job) == date(2026, 12, 8)  # never done: the next Tuesday
    sched.complete_job("Bins")  # Thursday: counts for nothing, next is Tuesday
    assert sched.next_due(job) == date(2026, 12, 8)
    clock.advance(4)  # Monday, a day early: counts for Tuesday
    sched.complete_job("Bins")
    assert sched.next_due(job) == date(2026, 12, 15)
    clock.advance(1)  # on the day
    sched.complete_job("Bins")
    assert sched.next_due(job) == date(2026, 12, 15)
    clock.advance(16)  # Thu 24 Dec: two missed, due from the first
    assert sched.status(job) == m.DUE and sched.next_due(job) == date(2026, 12, 15) and sched.is_overdue(job)
    clock.advance(1)  # done late: next is the coming Tuesday
    sched.complete_job("Bins")
    assert sched.next_due(job) == date(2026, 12, 29)


def test_fixed_schedule_monthly_and_fortnightly(sched, clock):  # BR-SCHED-04
    job = sched.add_job("Mow", 14)
    sched.update_job("Mow", schedule_rule="FREQ=MONTHLY;BYDAY=1SA")
    assert sched.next_due(job) == date(2026, 12, 5)
    clock.advance(2)
    sched.complete_job("Mow")
    assert sched.next_due(job) == date(2027, 1, 2)
    fort = sched.add_job("Sheets", 7)
    sched.update_job("Sheets", schedule_rule="FREQ=WEEKLY;INTERVAL=2;BYDAY=MO")
    # Weeks count from the Monday of the week it was set: 30 Nov, 14 Dec, ...
    assert sched.next_due(fort) == date(2026, 12, 14)


def test_fixed_schedule_with_skip_snooze_and_set_date(sched, clock):  # BR-SCHED-06
    job = sched.add_job("Bins", 7)
    sched.update_job("Bins", schedule_rule="FREQ=WEEKLY;BYDAY=TU")
    sched.skip_job("Bins")
    assert sched.next_due(job) == date(2026, 12, 15)
    sched.snooze_job("Bins", 2)
    assert sched.next_due(job) == date(2026, 12, 17)
    sched.set_due_date("Bins", date(2026, 12, 10))
    assert sched.next_due(job) == date(2026, 12, 10)
    sched.complete_job("Bins")  # done: back to the schedule
    assert sched.next_due(job) == date(2026, 12, 8)


def test_fixed_schedule_across_daylight_saving(sched, clock):  # BR-SCHED-04
    # Weekly on Sunday through the first Sunday of April, when clocks go back.
    clock.t = datetime(2027, 3, 28, 9, 0, tzinfo=AEST)
    job = sched.add_job("Bins", 7)
    sched.update_job("Bins", schedule_rule="FREQ=WEEKLY;BYDAY=SU")
    sched.complete_job("Bins")
    assert sched.next_due(job) == date(2027, 4, 4)
    clock.t = datetime(2027, 4, 4, 23, 30, tzinfo=timezone(timedelta(hours=10)))
    sched.complete_job("Bins")
    assert sched.next_due(job) == date(2027, 4, 11)


def test_fixed_schedule_off(model, clock):  # BR-SCHED-07, feature off: fixed_schedule
    job = model.add_job("Bins", 7)
    model.features = frozenset({"fixed_schedule"})
    model.update_job("Bins", schedule_rule="FREQ=WEEKLY;BYDAY=TU")
    model.features = frozenset()
    model.complete_job("Bins")
    assert model.next_due(job) == date(2026, 12, 10)  # rolls 7 days as before
    assert job["schedule_rule"] == "FREQ=WEEKLY;BYDAY=TU"  # kept for when it's on again
    assert model.describe_job(job)["schedule_text"] is None


# ------------------------------------------------------------------ seasons (BR-SEASON)

@pytest.fixture
def seasons(model):
    model.features = frozenset({"seasons"})
    return model


def test_season_moves_due_dates(seasons, clock):  # BR-SEASON-01/02/03
    job = seasons.add_job("Clean the pool", 7, last_done=clock.now() - timedelta(days=1))
    seasons.update_job("Clean the pool", active_months=[10, 11, 12, 1, 2, 3])  # wraps the year end
    assert job["active_months"] == [1, 2, 3, 10, 11, 12]
    assert seasons.next_due(job) == date(2026, 12, 9)  # in season
    d = seasons.describe_job(job)
    assert d["in_season"] is True and d["season_starts"] is None
    clock.t = datetime(2027, 3, 29, 9, 0, tzinfo=AEST)
    seasons.complete_job("Clean the pool")
    assert seasons.next_due(job) == date(2027, 10, 1)  # 5 Apr is out of season
    clock.advance(3)  # 1 Apr
    d = seasons.describe_job(job)
    assert d["status"] == m.DONE and d["in_season"] is False and d["season_starts"] == "2027-10-01"
    with pytest.raises(m.HouseholdError, match="1 \\(January\\) to 12"):
        seasons.update_job("Clean the pool", active_months=[0, 13])
    seasons.update_job("Clean the pool", active_months=list(range(1, 13)))
    assert job["active_months"] == []  # all year


def test_season_with_schedule_skip_and_coming_due(model, clock, events):  # BR-SEASON-02/04
    model.features = frozenset({"seasons", "fixed_schedule"})
    clock.t = datetime(2027, 3, 1, 9, 0, tzinfo=AEST)
    job = model.add_job("Mow", 7, lead_days=3)
    model.update_job("Mow", schedule_rule="FREQ=MONTHLY;BYDAY=1SA", active_months=[10, 11, 12, 1, 2, 3])
    assert model.next_due(job) == date(2027, 3, 6)
    model.skip_job("Mow")  # to 3 Apr, out of season: the first Saturday in season
    assert model.next_due(job) == date(2027, 10, 2)
    clock.t = datetime(2027, 9, 29, 9, 0, tzinfo=AEST)
    model.check_coming_due()
    assert events[-1][0] == m.EVENT_COMING_DUE and events[-1][1]["next_due"] == "2027-10-02"


def test_seasons_off(model, clock):  # BR-SEASON-05, feature off: seasons
    model.features = frozenset({"seasons"})
    job = model.add_job("Clean the pool", 7, last_done=clock.now())
    model.update_job("Clean the pool", active_months=[6])
    model.features = frozenset()
    assert model.next_due(job) == date(2026, 12, 10) and job["active_months"] == [6]
    assert model.describe_job(job)["in_season"] is None
