"""Pure household-jobs model: no Home Assistant imports, so it's easy to test.

Two things live here:

- **Jobs** (BR-JOB): household jobs, of three kinds. A *recurring* job is due a
  number of days after it was last done; doing one late restarts its clock from
  then, so nothing piles up. An *ad hoc* job (BR-ADHOC) has no interval: it's
  raised when it needs doing and goes idle again once done. A *once-off* job
  (BR-ONCE) is needed from when it's added; once done it stays a week, then goes.
  Jobs can carry an estimate and keep how long they took (BR-TIME).
- **Sessions** (BR-SES): named lists of jobs to do in one go ("Saturday
  morning", "Before guests"), with the time available. Ticking a job off marks it
  done; ending a session puts whatever wasn't done back on the list unchanged.
  A *sticky* session (BR-SES-12) belongs to a room and stays open until ended:
  it's how a room gets a thorough going-over (it replaced room projects in 0.9.0).

A job can also have ordered stages (BR-STAGE), materials (BR-MAT), a lead time
for a "coming due" event (BR-DUE), and can be skipped or snoozed (BR-SKIP).
Labels live in Home Assistant, so the model never sees them: the manager adds
them to events and resolves `label` fields (BR-LABEL).

Rooms are Home Assistant areas, passed in by id.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
import functools
import math
import re
from typing import Any
import uuid

from dateutil import rrule as _rr

MAX_EVERY_DAYS = 3650
MAX_JOBS = 200
MAX_NOTE = 500  # characters in a job's or task's note (BR-NOTE-01)
MAX_MINUTES = 1440  # an estimate or a measured time: up to a day (BR-TIME-01, BR-JOB-06)
MAX_DURATIONS = 10  # measured times kept per job (BR-JOB-06)
MAX_SESSIONS = 10  # sessions open at once (BR-SES-01)
MAX_SESSION_LOG = 20  # ended sessions kept (BR-SES-08)
MAX_SESSION_NAME = 60
MIN_AVAILABLE, MAX_AVAILABLE = 15, 720  # a session's time available, in minutes (BR-SES-01)
SESSION_MAX_HOURS = 24  # a session open longer ends at the next midnight (BR-SES-09)
ONCE_KEEP_DAYS = 7  # a done once-off job is removed this many days later (BR-ONCE-03)
MAX_ITEMS = 20  # materials or stages per job (BR-MAT-01, BR-STAGE-01)
MAX_ITEM = 60  # characters in a material or a stage
MAX_LEAD_DAYS = 60  # coming-due lead time (BR-DUE-01)
MAX_WAIT_HOURS = 30 * 24  # a stage's wait after the one before (BR-STAGE-08)
TIMER_STALE_HOURS = 12  # a timer running longer records nothing (BR-TIME-06)
HOLD_MAX_HOURS = 24  # a hold nothing releases lapses after this (BR-STAGE-12)
MEASURED_MIN_RUNS, MEASURED_OF_LAST = 3, 5  # measured time: median of the last 5 timed runs, from 3 (BR-TIME-07)
MAX_SNOOZE_DAYS, DEFAULT_SNOOZE_DAYS = 30, 3  # BR-SKIP-03
# BR-DUE-07: a job is overdue (red) only once it's late by a quarter of its interval,
# and at least 2 days: weekly after 2 days, monthly after 8, yearly after 92.
OVERDUE_SHARE, OVERDUE_MIN_DAYS = 0.25, 2
ROUTINE_LABEL = "Routine"  # BR-UI-15: a job with this label is a routine, nothing else
SPREAD_SPLIT_DAYS = 14  # BR-JOB-02: new jobs spread among others repeating as often (or not)
# BR-JOB-10: the action a job is, shown as an icon or a word beside its object.
ACTIONS = ("Clean", "Wipe", "Dust", "Vacuum", "Mop", "Sweep", "Scrub", "Wash", "Change", "Empty", "Take out",
           "Tidy", "Sort", "Clear", "Organise", "Check", "Test", "Review", "Replace", "Restock", "Water",
           "Weed", "Spray", "Mow")
MAX_OBJECT = 60

# Job kinds (BR-JOB-01, BR-ADHOC-01)
RECURRING = "recurring"
ADHOC = "adhoc"
ONCE = "once"  # BR-ONCE-01
KINDS = [RECURRING, ADHOC, ONCE]
_KIND_ALIASES = {"onceoff": ONCE, "oneoff": ONCE, "oneshot": ONCE}

# Job status (BR-JOB-03): due / soon / done for recurring jobs, needed / idle for ad hoc,
# needed / done for once-off (BR-ONCE-02)
DUE = "due"
SOON = "soon"
DONE = "done"
NEEDED = "needed"
IDLE = "idle"
IN_PROGRESS = "in_progress"  # BR-STAGE-09: a staged job with its first stage ticked
STATUSES = [DUE, SOON, DONE, NEEDED, IDLE, IN_PROGRESS]

EVENT_JOB_DONE = "job_done"
EVENT_SESSION_ENDED = "session_ended"
EVENT_COMING_DUE = "job_coming_due"
EVENT_SKIPPED = "job_skipped"
EVENT_SNOOZED = "job_snoozed"
EVENT_STAGE_DONE = "stage_done"
EVENT_UNDONE = "job_undone"
UNDO_HOURS = 24  # a Done can be undone this long after (BR-UNDO-02)


# What unticking a session job puts back (BR-SES-05).
UNDO_KEYS = ("last_done", "last_done_by", "last_started", "raised", "stage", "stage_ticks", "due_override", "assignee")

_KIND_TEXT = {RECURRING: "a recurring job", ADHOC: "an ad hoc job", ONCE: "a once-off job"}


class HouseholdError(Exception):
    """A user-facing problem with a request (bad name, locked list...)."""


def clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def norm(value: Any) -> str:
    return clean(value).casefold()


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def parse_ts(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else None


def clean_note(value: Any) -> str:
    """A note keeps its line breaks but not trailing space, and has a length limit."""
    note = "\n".join(line.rstrip() for line in str(value or "").strip().splitlines())
    if len(note) > MAX_NOTE:
        raise HouseholdError(f"A note can be up to {MAX_NOTE} characters")
    return note


_WAIT_RE = re.compile(r"^(?P<name>.*?\S)\s*\+\s*(?P<n>\d+)\s*(?P<unit>d|days?|h|hrs?|hours?)$", re.IGNORECASE)


MAX_SOON_DAYS = 7


def soon_days(every_days: int) -> int:
    """How many days before it's due a job shows as 'due soon': about a sixth of its
    interval, at least a day and at most a week."""
    return max(1, min(MAX_SOON_DAYS, round(every_days / 6)))


JOB_DEFAULTS: dict[str, Any] = {
    "owner": None,
    "last_done_by": None,
    "note": "",
    # 0.5.0 (storage minor version 2): every older job is recurring (NFR-03).
    "kind": RECURRING,
    "estimate_minutes": None,
    "durations": [],
    "timer": None,  # {started, by} while a timer runs (BR-TIME-02)
    "raised": None,
    # 0.9.0 (storage minor version 3)
    "lead_days": None,
    "coming_due_for": None,
    "materials": [],
    "due_override": None,
    "stages": [],
    "stage": 0,
    "stage_ticks": [],
    # Added with storage minor version 4
    "stage_waits": [],  # hours before each stage is ready after the one before; [] for none
    "last_started": None,  # when the last finished round began: due dates count from it
    "last_round": None,  # the finished round's ticks and what it changed, to untick it
    # {at, reason, until} while the current stage is held, e.g. by an appliance
    # that's still running (BR-STAGE-12). Older versions ignore it.
    "stage_hold": None,
    # What's done and to what, for the card's tiles (BR-JOB-10). Older versions ignore them.
    "action": None,
    "object": None,
    # Who's doing it next time, if not the owner (BR-JOB-11); done clears it.
    "assignee": None,
    # The last Done and what it changed, so it can be undone (BR-UNDO-01); {at, undo}.
    "done_undo": None,
    # A calendar schedule in place of every_days (BR-SCHED-01): an RRULE, and the day
    # it was set, which anchors "every 2 weeks". Months it's in season (BR-SEASON-01).
    "schedule_rule": None,
    "schedule_start": None,
    "active_months": [],
}


def default_data() -> dict[str, Any]:
    # sessions: open sessions by id. session_log: ended ones. room_log: finished room
    # projects from before 0.9.0, kept for reference only.
    return {"jobs": [], "sessions": {}, "session_log": [], "room_log": []}


def normalise(data: dict[str, Any], area_names: dict[str, str] | None = None) -> dict[str, Any]:
    """Fill fields added in later versions so older stored data keeps working (NFR-03).
    Room projects (0.1 to 0.8) are turned into jobs and a sticky session (NFR-04);
    area_names (area id to name) names that session after its room."""
    for key, value in default_data().items():
        data.setdefault(key, value)
    for job in data["jobs"]:
        for key, value in JOB_DEFAULTS.items():
            job.setdefault(key, list(value) if isinstance(value, list) else value)
    for session in data["sessions"].values():
        session.setdefault("sticky", False)
        session.setdefault("area_id", None)
    if "room_tasks" in data or "room_backlog" in data or data.get("project"):
        _migrate_rooms(data)
        _rooms_to_jobs(data, area_names or {})
    return data


def _unique_name(jobs: list[dict[str, Any]], name: str) -> str:
    taken = {norm(j["name"]) for j in jobs}
    candidate, n = name, 1
    while norm(candidate) in taken:
        n += 1
        candidate = f"{name} ({n})" if n > 2 else f"{name} (room task)"
    return candidate


def _rooms_to_jobs(data: dict[str, Any], area_names: dict[str, str]) -> None:
    """0.9.0 (NFR-04): room projects are gone. Each room task becomes an idle ad hoc
    job in its room, keeping its note and when it was last done. A project being
    planned or under way becomes a sticky session for its room holding those jobs:
    the ones ticked off are done (at the time they were ticked), the rest are raised.
    The old room data is kept under legacy_rooms, untouched, for reference."""
    jobs = data["jobs"]
    task_job: dict[str, dict[str, Any]] = {}
    for task in data.get("room_tasks") or []:
        job = {**{k: (list(v) if isinstance(v, list) else v) for k, v in JOB_DEFAULTS.items()},
               "id": _new_id(), "name": _unique_name(jobs, task["name"]), "kind": ADHOC,
               "every_days": None, "area_id": task["area_id"], "created": task.get("created"),
               "last_done": task.get("last_done"), "last_done_by": task.get("last_done_by"),
               "note": task.get("note") or ""}
        jobs.append(job)
        task_job[task["id"]] = job
    project = data.get("project")
    if project and project.get("area_id"):
        area = project["area_id"]
        base = area_names.get(area) or "Room"
        names = {norm(s["name"]) for s in data["sessions"].values()}
        name, n = base, 1
        while norm(name) in names:
            n += 1
            name = f"{base} {n}"
        session = {"id": project.get("id") or _new_id(), "name": name, "started": project.get("started")
                   or project.get("created"), "started_by": None, "available_minutes": None,
                   "job_ids": [], "ticks": {}, "ended": None, "sticky": True, "area_id": area}
        for tid in project.get("task_ids", []):
            job = task_job.get(tid)
            if job is None:
                continue
            session["job_ids"].append(job["id"])
            tick = (project.get("ticks") or {}).get(tid)
            if tick:
                undo = {"last_done": job["last_done"], "last_done_by": job["last_done_by"], "raised": None,
                        "stage": 0, "stage_ticks": [], "due_override": None}
                job["last_done"], job["last_done_by"] = tick.get("at"), tick.get("by")
                session["ticks"][job["id"]] = {"at": tick.get("at"), "by": tick.get("by"), "minutes": None,
                                               "undo": undo}
            else:
                job["raised"] = session["started"]
        data["sessions"][session["id"]] = session
    data["legacy_rooms"] = {"room_tasks": data.pop("room_tasks", []), "project": data.pop("project", None),
                            "room_history": data.pop("room_history", {})}
    data.pop("room_backlog", None)


def _migrate_rooms(data: dict[str, Any]) -> None:
    """0.1/0.2 kept a project's tasks inside the project and leftovers in a backlog.
    From 0.3 each room has a task list, and a project picks from it (NFR-02)."""
    data.setdefault("room_tasks", [])
    tasks = data["room_tasks"]

    def task_for(area_id: str, name: str) -> dict[str, Any]:
        for t in tasks:
            if t["area_id"] == area_id and norm(t["name"]) == norm(name):
                return t
        t = {"id": _new_id(), "area_id": area_id, "name": clean(name), "created": None,
             "last_done": None, "last_done_by": None, "times_done": 0}
        tasks.append(t)
        return t

    for area_id, names in (data.pop("room_backlog", None) or {}).items():
        for name in names:
            task_for(area_id, name)
    project = data.get("project")
    if project and "tasks" in project:
        ids, ticks = [], {}
        for old in project.pop("tasks"):
            t = task_for(project["area_id"], old["name"])
            ids.append(t["id"])
            if old.get("done"):
                ticks[t["id"]] = {"at": project.get("started") or project.get("created"), "by": old.get("done_by")}
        project["task_ids"] = ids
        project["ticks"] = ticks
        project.pop("deadline", None)
        project.setdefault("id", _new_id())


# ----------------------------------------------------------- fixed schedules (BR-SCHED)

WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_NTH = {1: "first", 2: "second", 3: "third", 4: "fourth", -1: "last"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_NTH_DAY_RE = re.compile(r"^(-1|[1-4])(MO|TU|WE|TH|FR|SA|SU)$")


def parse_rule(text: str) -> dict[str, Any]:
    """BR-SCHED-02: the schedules there are: weekly on some days, every 1 to 4 weeks;
    monthly on a day (1-28, or -1 for the last); monthly on the nth (or last) weekday."""
    bad = HouseholdError(
        f"'{text}' isn't a schedule. Use weekly on some days (every 1 to 4 weeks), "
        "monthly on a day (1 to 28, or the last), or monthly on the first to fourth or last weekday"
    )
    parts: dict[str, str] = {}
    for part in str(text).upper().removeprefix("RRULE:").split(";"):
        key, _, value = part.strip().partition("=")
        if not key or not value or key in parts:
            raise bad
        parts[key] = value
    if not set(parts) <= {"FREQ", "INTERVAL", "BYDAY", "BYMONTHDAY"}:
        raise bad
    try:
        interval = int(parts.get("INTERVAL", "1"))
    except ValueError:
        raise bad from None
    if parts.get("FREQ") == "WEEKLY":
        days = parts.get("BYDAY", "").split(",")
        if "BYMONTHDAY" in parts or not 1 <= interval <= 4 or not days or any(d not in WEEKDAYS for d in days):
            raise bad
        return {"freq": "WEEKLY", "interval": interval, "days": sorted(set(days), key=WEEKDAYS.index)}
    if parts.get("FREQ") == "MONTHLY" and interval == 1:
        if "BYMONTHDAY" in parts and "BYDAY" not in parts:
            try:
                day = int(parts["BYMONTHDAY"])
            except ValueError:
                raise bad from None
            if day == -1 or 1 <= day <= 28:
                return {"freq": "MONTHLY", "monthday": day}
        if "BYDAY" in parts and "BYMONTHDAY" not in parts and (m := _NTH_DAY_RE.match(parts["BYDAY"])):
            return {"freq": "MONTHLY", "nth": int(m.group(1)), "day": m.group(2)}
    raise bad


def rule_string(rule: dict[str, Any]) -> str:
    if rule["freq"] == "WEEKLY":
        interval = f";INTERVAL={rule['interval']}" if rule["interval"] > 1 else ""
        return f"FREQ=WEEKLY{interval};BYDAY={','.join(rule['days'])}"
    if "monthday" in rule:
        return f"FREQ=MONTHLY;BYMONTHDAY={rule['monthday']}"
    return f"FREQ=MONTHLY;BYDAY={rule['nth']}{rule['day']}"


def rule_gap(text: str) -> int:
    """BR-SCHED-03: the usual days between occurrences, used as the job's every_days."""
    rule = parse_rule(text)
    if rule["freq"] == "WEEKLY":
        return max(1, round(7 * rule["interval"] / len(rule["days"])))
    return 30


def rule_text(text: str) -> str:
    """BR-SCHED-05: "Every Tue", "Every 2 weeks on Mon, Thu", "Monthly on the 1st",
    "Monthly on the last day", "Monthly on the first Sat"."""
    rule = parse_rule(text)
    if rule["freq"] == "WEEKLY":
        days = ", ".join(_DAY_NAMES[WEEKDAYS.index(d)] for d in rule["days"])
        return f"Every {days}" if rule["interval"] == 1 else f"Every {rule['interval']} weeks on {days}"
    if "monthday" in rule:
        n = rule["monthday"]
        if n == -1:
            return "Monthly on the last day"
        suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"Monthly on the {n}{suffix}"
    return f"Monthly on the {_NTH[rule['nth']]} {_DAY_NAMES[WEEKDAYS.index(rule['day'])]}"


@functools.lru_cache(maxsize=256)
def _occurrences(text: str, start: date):
    rule = parse_rule(text)
    days = [getattr(_rr, d) for d in WEEKDAYS]
    begin = datetime.combine(start, datetime.min.time())
    if rule["freq"] == "WEEKLY":
        # Weeks are counted from the Monday of the week the schedule was set.
        begin -= timedelta(days=begin.weekday())
        return _rr.rrule(_rr.WEEKLY, interval=rule["interval"], byweekday=[days[WEEKDAYS.index(d)] for d in rule["days"]],
                         dtstart=begin, wkst=_rr.MO)
    if "monthday" in rule:
        return _rr.rrule(_rr.MONTHLY, bymonthday=rule["monthday"], dtstart=begin.replace(day=1))
    return _rr.rrule(_rr.MONTHLY, byweekday=days[WEEKDAYS.index(rule["day"])](rule["nth"]), dtstart=begin.replace(day=1))


def occurrence_on_or_after(text: str, start: date, day: date) -> date:
    return _occurrences(text, start).after(datetime.combine(day, datetime.min.time()), inc=True).date()


def occurrence_after(text: str, start: date, day: date) -> date:
    return _occurrences(text, start).after(datetime.combine(day, datetime.min.time()), inc=False).date()


def clean_months(value: Any) -> list[int]:
    """BR-SEASON-01: months 1-12; none, or all twelve, is all year."""
    if value in (None, ""):
        return []
    items = value if isinstance(value, (list, tuple, set)) else str(value).replace(",", " ").split()
    try:
        months = sorted({int(m) for m in items})
    except (TypeError, ValueError):
        raise HouseholdError("Months are 1 (January) to 12 (December)") from None
    if any(not 1 <= m <= 12 for m in months):
        raise HouseholdError("Months are 1 (January) to 12 (December)")
    return [] if len(months) == 12 else months


def season_start(months: list[int], day: date) -> date:
    """The first day of the next month in season, from a day out of season."""
    year, month = day.year, day.month
    for _ in range(12):
        month += 1
        if month > 12:
            year, month = year + 1, 1
        if month in months:
            return date(year, month, 1)
    return day


class HouseholdModel:
    """All household-management state and rules."""

    def __init__(
        self,
        data: dict[str, Any] | None = None,
        *,
        now: Callable[[], datetime],
        today: Callable[[], date],
        fire: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.data = normalise(data or default_data())
        self._now = now
        self._today = today
        self._fire = fire or (lambda _e, _d: None)
        self.routine_check: Callable[[str], bool] | None = None
        self.features: frozenset[str] = frozenset()  # switched-on optional features (BR-FEAT)

    def _ts(self) -> str:
        return self._now().isoformat()

    # ================================================================== jobs

    @property
    def jobs(self) -> list[dict[str, Any]]:
        return self.data["jobs"]

    def find_job(self, ref: str | None) -> dict[str, Any] | None:
        """A job by id or by name (case-insensitive)."""
        key = norm(ref)
        for job in self.jobs:
            if job["id"] == ref or norm(job["name"]) == key:
                return job
        return None

    def require_job(self, ref: str | None) -> dict[str, Any]:
        job = self.find_job(ref)
        if job is None:
            raise HouseholdError(f"There's no job called '{clean(ref)}'")
        return job

    @staticmethod
    def _every(value: Any) -> int:
        try:
            days = int(value)
        except (TypeError, ValueError) as err:
            raise HouseholdError("How often must be a whole number of days") from err
        if not 1 <= days <= MAX_EVERY_DAYS:
            raise HouseholdError(f"How often must be between 1 and {MAX_EVERY_DAYS} days")
        return days

    @staticmethod
    def _minutes(value: Any, what: str = "The estimate") -> int:
        if isinstance(value, bool):
            raise HouseholdError(f"{what} must be a whole number of minutes")
        try:
            minutes = int(value)
        except (TypeError, ValueError) as err:
            raise HouseholdError(f"{what} must be a whole number of minutes") from err
        if minutes != value and not (isinstance(value, str) and value.strip() == str(minutes)):
            raise HouseholdError(f"{what} must be a whole number of minutes")
        if not 1 <= minutes <= MAX_MINUTES:
            raise HouseholdError(f"{what} must be between 1 and {MAX_MINUTES} minutes")
        return minutes

    def _estimate(self, value: Any) -> int | None:
        return None if value is None or value == "" else self._minutes(value)

    @staticmethod
    def _lead(value: Any) -> int | None:
        """BR-DUE-01: days before due that "coming due" fires, 0 to 60, or none."""
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise HouseholdError("The lead time must be a whole number of days")
        try:
            days = int(value)
        except (TypeError, ValueError) as err:
            raise HouseholdError("The lead time must be a whole number of days") from err
        if not 0 <= days <= MAX_LEAD_DAYS:
            raise HouseholdError(f"The lead time must be between 0 and {MAX_LEAD_DAYS} days")
        return days

    @staticmethod
    def _items(value: Any, what: str, *, unique: bool = False) -> list[str]:
        """Materials or stages: a list of short names (a comma-separated string is fine too)."""
        if value is None or value == "":
            return []
        if isinstance(value, str):
            value = value.split("\n") if "\n" in value else value.split(",")
        items = [clean(v) for v in value if clean(v)]
        if len(items) > MAX_ITEMS:
            raise HouseholdError(f"A job can have up to {MAX_ITEMS} {what}")
        for item in items:
            if len(item) > MAX_ITEM:
                raise HouseholdError(f"Each of a job's {what} can be up to {MAX_ITEM} characters")
        if unique and len({norm(i) for i in items}) != len(items):
            raise HouseholdError(f"A job's {what} must all be different")
        return items

    def _stages(self, value: Any) -> tuple[list[str], list[int]]:
        """BR-STAGE-01: no stages, or 2 to 20 different ones in order. BR-STAGE-08: a
        stage after the first can end in "+2d" or "+8h": how long after the stage
        before it it's ready (e.g. "Oil +1d"). Gives the names and the waits in hours
        (an empty list when no stage waits)."""
        names, waits = [], []
        for item in self._items(value, "stages"):
            match = _WAIT_RE.match(item)
            if match:
                number, unit = int(match["n"]), match["unit"].lower()
                hours = number * 24 if unit.startswith("d") else number
                if not names:
                    raise HouseholdError("The first stage can't wait: only the stages after it can")
                if not 1 <= hours <= MAX_WAIT_HOURS:
                    raise HouseholdError(f"A stage can wait 1 hour to {MAX_WAIT_HOURS // 24} days")
                item = clean(match["name"])
            else:
                hours = 0
            names.append(item)
            waits.append(hours)
        if len({norm(n) for n in names}) != len(names):
            raise HouseholdError("A job's stages must all be different")
        if len(names) == 1:
            raise HouseholdError("A job with stages needs at least 2 (or none)")
        return names, (waits if any(waits) else [])

    @staticmethod
    def _kind(value: Any) -> str:
        kind = norm(value).replace(" ", "").replace("-", "").replace("_", "") or RECURRING
        kind = _KIND_ALIASES.get(kind, kind)
        if kind not in KINDS:
            raise HouseholdError("A job is recurring, ad hoc or once-off")
        return kind

    @staticmethod
    def _needs_every(name: str) -> HouseholdError:
        return HouseholdError(
            f"'{name}' is a recurring job, so it needs how often it repeats "
            f"(every_days, 1 to {MAX_EVERY_DAYS}). For a job with no schedule, make it ad hoc"
        )

    def add_job(
        self,
        name: str,
        every_days: int | None = None,
        area_id: str | None = None,
        owner: str | None = None,
        last_done: datetime | None = None,
        note: str | None = None,
        *,
        kind: str = RECURRING,
        estimate_minutes: int | None = None,
        raised: bool = True,
        lead_days: int | None = None,
        materials: list[str] | None = None,
        stages: list[str] | None = None,
        action: str | None = None,
        object: str | None = None,  # the job's object, as the user calls it
    ) -> dict[str, Any]:
        """BR-JOB-01: a named job, optionally in a room and owned. A recurring job repeats
        every N days; an ad hoc one has no interval and starts raised unless told not to
        (BR-ADHOC-01, BR-ADHOC-03); a once-off one is needed from now (BR-ONCE-01).
        Any job can have an estimate (BR-TIME-01), materials (BR-MAT-01) and stages
        (BR-STAGE-01); a recurring one a lead time (BR-DUE-01)."""
        name = clean(name)
        if not name:
            raise HouseholdError("Give the job a name")
        if self.find_job(name):
            raise HouseholdError(f"There's already a job called '{name}'")
        if len(self.jobs) >= MAX_JOBS:
            raise HouseholdError(f"There can be up to {MAX_JOBS} jobs")
        kind = self._kind(kind)
        if kind == RECURRING and every_days is None:
            raise self._needs_every(name)
        job = {
            "id": _new_id(),
            "name": name,
            "kind": kind,
            # Ad hoc and once-off jobs have no interval: anything given is ignored.
            "every_days": self._every(every_days) if kind == RECURRING else None,
            "area_id": area_id or None,
            "owner": owner or None,
            "created": self._ts(),
            # Never done: a recurring job is due straight away (BR-JOB-02).
            "last_done": last_done.isoformat() if last_done else None,
            "last_done_by": None,
            "note": clean_note(note),
            "estimate_minutes": self._estimate(estimate_minutes),
            "durations": [],
            "timer": None,
            # Once-off: raised is when it was added, so it reads "added N days ago".
            "raised": self._ts() if (kind == ADHOC and raised) or kind == ONCE else None,
            "lead_days": self._lead(lead_days) if kind == RECURRING else None,
            "coming_due_for": None,
            "materials": self._items(materials, "materials"),
            "due_override": None,
            "stage": 0,
            "stage_ticks": [],
            "last_started": None,
            "last_round": None,
            "done_undo": None,
        }
        job["stages"], job["stage_waits"] = self._stages(stages)
        job["action"], job["object"] = self._action(action), self._object(object)
        if kind == RECURRING and not last_done:  # BR-JOB-02: a fresh start
            job["due_override"] = self._quiet_day(job).isoformat()
        self.jobs.append(job)
        return job

    # ------------------------------------------------------- fresh start

    def is_routine(self, job: dict[str, Any]) -> bool:
        """BR-UI-15: a routine is a job with the Routine label. Labels live in HA, so
        the integration hands the model a check; without one nothing is a routine."""
        return bool(self.routine_check and self.routine_check(job["id"]))

    @staticmethod
    def _frequent(job: dict[str, Any]) -> bool:
        return (job.get("every_days") or 0) <= SPREAD_SPLIT_DAYS

    @staticmethod
    def _action(value: Any) -> str | None:
        """BR-JOB-10: one of ACTIONS (any case), or none."""
        if value is None or not clean(value):
            return None
        for action in ACTIONS:
            if norm(action) == norm(value):
                return action
        raise HouseholdError(f"The action must be one of: {', '.join(ACTIONS)}")

    @staticmethod
    def _object(value: Any) -> str | None:
        """BR-JOB-10: what the action is done to, the short name on the tile."""
        text = clean(value) if value is not None else ""
        if len(text) > MAX_OBJECT:
            raise HouseholdError(f"Keep the object to {MAX_OBJECT} characters")
        return (text[:1].upper() + text[1:]) or None

    def _quiet_day(self, job: dict[str, Any], planned: dict[date, int] | None = None,
                   skip: set[str] | None = None) -> date:
        """BR-JOB-02: the first due date of a job never done: the day within its first
        interval (from today) with the fewest other jobs of its kind (every fortnight or
        more often, or less often) due, the earliest of those. A daily job is due today."""
        today = self._today()
        window = [today + timedelta(days=i) for i in range(job["every_days"])]
        load = dict.fromkeys(window, 0)
        for other in self.jobs:
            if other is job or other["id"] in (skip or ()) or other.get("kind") != RECURRING or self._frequent(other) != self._frequent(job):
                continue
            nxt = max(self.next_due(other), today)
            if nxt in load:
                load[nxt] += 1
        for day, n in (planned or {}).items():
            if day in load:
                load[day] += n
        return min(window, key=lambda d: (load[d], d))

    def fresh_start(self) -> list[dict[str, Any]]:
        """BR-JOB-02: spread every recurring job that has never been done (and has no
        stage ticked) across its first interval from today, as if just added; the
        shortest intervals are placed first. Returns the jobs moved."""
        jobs = [j for j in self.jobs if j.get("kind") == RECURRING and not j.get("last_done")
                and not j.get("last_started") and not j.get("stage_ticks")]
        pending = {j["id"] for j in jobs}  # not counted where they are now
        placed: dict[date, int] = {}
        moved = []
        for job in sorted(jobs, key=lambda j: (j["every_days"], norm(j["name"]))):
            day = self._quiet_day(job, placed, pending)
            placed[day] = placed.get(day, 0) + 1
            job["due_override"] = day.isoformat()
            moved.append(job)
        return moved

    def fresh_start_count(self) -> int:
        """How many never-done recurring jobs (not daily ones) are due today or late:
        the card offers a fresh start when there are 3 or more."""
        return sum(1 for j in self.jobs if j.get("kind") == RECURRING and j["every_days"] > 1 and not j.get("last_done")
                   and not j.get("last_started") and not j.get("stage_ticks")
                   and self.next_due(j) <= self._today())

    def update_job(self, ref: str, **changes: Any) -> dict[str, Any]:
        """Change a job. Everything is checked first, so a refused change changes nothing."""
        job = self.require_job(ref)
        new: dict[str, Any] = {}
        if changes.get("name") is not None:
            name = clean(changes["name"])
            other = self.find_job(name)
            if not name:
                raise HouseholdError("Give the job a name")
            if other is not None and other is not job:
                raise HouseholdError(f"There's already a job called '{name}'")
            new["name"] = name
        kind = self._kind(changes["kind"]) if changes.get("kind") is not None else job["kind"]
        every = changes.get("every_days")
        if "schedule_rule" in changes:
            # BR-SCHED-01/03: a schedule sets how often from its usual gap.
            text = changes["schedule_rule"]
            if text:
                if kind != RECURRING:
                    raise HouseholdError("Only a recurring job can have a schedule")
                rule = rule_string(parse_rule(text))
                if rule != job.get("schedule_rule"):  # a new schedule replaces any set date
                    new.update(schedule_rule=rule, schedule_start=self._today().isoformat(), due_override=None)
                every = rule_gap(rule)
            else:
                new.update(schedule_rule=None, schedule_start=None)
        if "active_months" in changes:
            new["active_months"] = clean_months(changes["active_months"])
        if kind == RECURRING:
            # BR-JOB-07: ad hoc to recurring needs how often; it's then due every_days
            # after it was last done, or now if never done.
            if every is None and job.get("every_days") is None:
                raise self._needs_every(new.get("name", job["name"]))
            new["every_days"] = self._every(every) if every is not None else job["every_days"]
            new["raised"] = None
        else:
            if every is not None and job["kind"] != RECURRING:
                raise HouseholdError(
                    f"'{job['name']}' is {_KIND_TEXT[job['kind']]}, so it has no how often. Make it recurring first"
                )
            new["every_days"] = None  # BR-JOB-07: recurring to ad hoc or once-off clears the interval
            if kind == ONCE and job["kind"] != ONCE:
                # BR-ONCE-04: it's needed from now (an ad hoc job keeps when it was raised).
                new["raised"] = job.get("raised") if job["kind"] == ADHOC and job.get("raised") else self._ts()
            elif kind == ADHOC and job["kind"] == ONCE and self.status(job) == DONE:
                new["raised"] = None  # a done once-off job becomes an idle ad hoc one
        new["kind"] = kind
        if "estimate_minutes" in changes:
            new["estimate_minutes"] = self._estimate(changes["estimate_minutes"])
        if "lead_days" in changes:
            new["lead_days"] = self._lead(changes["lead_days"])
        if kind != RECURRING:
            new["lead_days"] = None  # BR-DUE-06: only recurring jobs come due
        if kind != job["kind"]:
            new["due_override"] = None  # a set due date doesn't survive a change of kind
        if "materials" in changes:
            new["materials"] = self._items(changes["materials"], "materials")
        if "stages" in changes:
            stages, waits = self._stages(changes["stages"])
            if stages != job["stages"]:  # a new list starts at the first stage (BR-STAGE-07)
                new.update(stages=stages, stage=0, stage_ticks=[], last_round=None, done_undo=None)
            new["stage_waits"] = waits  # only the waits changed: it stays where it is
        for key in ("area_id", "owner"):
            if key in changes:
                new[key] = changes[key] or None
        if changes.get("note") is not None:
            new["note"] = clean_note(changes["note"])
        if "action" in changes:
            new["action"] = self._action(changes["action"])
        if "object" in changes:
            new["object"] = self._object(changes["object"])
        job.update(new)
        return job

    def remove_job(self, ref: str) -> dict[str, Any]:
        """Delete a job. It leaves any session it was in (BR-SES-06)."""
        job = self.require_job(ref)
        self._drop_from_session(job["id"])
        self.data["jobs"] = [j for j in self.jobs if j is not job]
        return job

    def complete_job(self, ref: str, by: str | None = None, minutes: int | None = None) -> dict[str, Any]:
        """BR-JOB-02: mark a job done now. A recurring job's next due date counts from
        today; an ad hoc job goes idle and stays listed (BR-ADHOC-02); a once-off job is
        done (BR-ONCE-02). Minutes, if given, are kept as how long it took (BR-JOB-06).
        A job in an open session is ticked off there too, however it was done (BR-SES-04)."""
        job = self.require_job(ref)
        if minutes is not None:
            minutes = self._minutes(minutes, "How long it took")
        # BR-TIME-03: done with a timer running stops it and records its time in one go
        # (unless minutes were given, or it's stale: BR-TIME-06).
        timed = False
        if job.get("timer"):
            if minutes is None and not self.timer_stale(job):
                minutes, timed = self.timer_minutes(job), True
            job["timer"] = None
        undo = {k: job.get(k) for k in UNDO_KEYS}
        undo["stage_ticks"] = list(job["stage_ticks"])
        now = self._ts()
        ticks = list(job["stage_ticks"])
        job["last_done"] = now
        job["last_done_by"] = by or None
        # BR-STAGE-10: the next due date counts from when this round began.
        job["last_started"] = ticks[0]["at"] if ticks else now
        # BR-STAGE-11: kept so the round can be unticked (cleared by the next tick).
        job["last_round"] = {"at": now, "ticks": ticks, "undo": undo} if job["stages"] else None
        job["done_undo"] = {"at": now, "undo": {**undo, "coming_due_for": job.get("coming_due_for")}}
        if job["kind"] == ADHOC:
            job["raised"] = None
        # A finished job starts again from its first stage; a skip or snooze is used up
        # (BR-STAGE-03, BR-SKIP-04).
        job["stage"], job["stage_ticks"], job["due_override"] = 0, [], None
        job["stage_hold"] = None
        job["assignee"] = None  # BR-JOB-11: next time is the owner's again
        if minutes is not None:
            job["durations"].append({"at": now, "minutes": minutes, "by": by or None, "timed": timed})
            del job["durations"][:-MAX_DURATIONS]
        session = self.session_of_job(job["id"])
        if session is not None:
            earlier = session["ticks"].get(job["id"])
            # Done twice in one session: unticking still goes back to before the session.
            session["ticks"][job["id"]] = {"at": now, "by": by or None, "minutes": minutes,
                                           "undo": earlier["undo"] if earlier else undo}
        self._fire(EVENT_JOB_DONE, {"job_id": job["id"], "name": job["name"], "by": by,
                                    "area_id": job.get("area_id"), "kind": job["kind"],
                                    "minutes": minutes, "session_id": session["id"] if session else None})
        return job

    # ----------------------------------------------------------- timer (BR-TIME)

    def start_timer(self, ref: str, by: str | None = None) -> dict[str, Any]:
        """BR-TIME-02/05: start timing a job (any kind). Kept in storage, so it survives
        a restart. Each job has at most one; starting it again while it runs does nothing."""
        job = self.require_job(ref)
        if not job.get("timer"):
            job["timer"] = {"started": self._ts(), "by": by or None}
        return job

    def timer_minutes(self, job: dict[str, Any]) -> int:
        """Whole minutes the timer has run, rounded up, at least 1 (BR-TIME-03)."""
        started = parse_ts((job.get("timer") or {}).get("started"))
        if started is None:
            return 1
        seconds = (self._now() - started).total_seconds()
        return max(1, min(MAX_MINUTES, -(-int(seconds) // 60)))

    def timer_stale(self, job: dict[str, Any]) -> bool:
        started = parse_ts((job.get("timer") or {}).get("started"))
        return bool(started) and self._now() - started > timedelta(hours=TIMER_STALE_HOURS)

    def stop_timer(self, ref: str, complete: bool = False, minutes: int | None = None,
                   by: str | None = None) -> dict[str, Any]:
        """BR-TIME-03: stop a job's timer and record how long it ran. With complete, the
        job is done too, in one step (a staged job: the whole job). A stale timer
        (BR-TIME-06) records nothing unless minutes are given."""
        job = self.require_job(ref)
        if not job.get("timer"):
            raise HouseholdError(f"'{job['name']}' has no timer running")
        if minutes is not None:
            minutes, timed = self._minutes(minutes, "How long it took"), False
        elif self.timer_stale(job):
            minutes, timed = None, False
        else:
            minutes, timed = self.timer_minutes(job), True
        job["timer"] = None
        if complete:
            self.complete_job(job["id"], by, minutes)
            if timed and job["durations"]:
                job["durations"][-1]["timed"] = True
            return job
        if minutes is not None:
            job["durations"].append({"at": self._ts(), "minutes": minutes, "by": by or None, "timed": timed})
            del job["durations"][:-MAX_DURATIONS]
        return job

    def cancel_timer(self, ref: str) -> dict[str, Any]:
        """BR-TIME-04: throw a running timer away, recording nothing."""
        job = self.require_job(ref)
        job["timer"] = None
        return job

    def measured_minutes(self, job: dict[str, Any]) -> int | None:
        """BR-TIME-07: the median of the last 5 timed runs, once there are 3."""
        runs = [row["minutes"] for row in job.get("durations") or [] if row.get("timed")][-MEASURED_OF_LAST:]
        if len(runs) < MEASURED_MIN_RUNS:
            return None
        runs.sort()
        mid = len(runs) // 2
        return runs[mid] if len(runs) % 2 else round((runs[mid - 1] + runs[mid]) / 2)

    def raise_job(self, ref: str) -> dict[str, Any]:
        """BR-ADHOC-02: an ad hoc job needs doing: it's needed, raised now. Raising one
        that's already raised does nothing, so it keeps how long it's been waiting."""
        job = self.require_job(ref)
        if job["kind"] != ADHOC:
            raise HouseholdError(f"'{job['name']}' is {_KIND_TEXT[job['kind']]}. Only ad hoc jobs can be raised")
        if not job.get("raised"):
            job["raised"] = self._ts()
        return job

    # ----------------------------------------------------------- stages

    def complete_stage(self, ref: str, by: str | None = None, stage: Any = None) -> dict[str, Any]:
        """BR-STAGE-03/04: tick the current stage and move on to the next. Ticking the
        last one completes the job, which goes back to the first. A job without stages
        is simply completed. BR-STAGE-11: given a later stage (its name or number),
        the stages up to and including it are all ticked."""
        job = self.require_job(ref)
        if not job["stages"]:
            return self.complete_job(job["id"], by)
        index = min(job["stage"], len(job["stages"]) - 1)
        target = index if stage is None else self._stage_index(job, stage)
        if target < index:
            raise HouseholdError(f"'{job['stages'][target]}' is already ticked for '{job['name']}'")
        job["last_round"] = None  # a new tick: the finished round can't be unticked now
        job["done_undo"] = None  # nor can its Done (BR-UNDO-02)
        job["stage_hold"] = None
        for i in range(index, target + 1):
            job["stage_ticks"].append({"stage": i, "at": self._ts(), "by": by or None})
            self._fire(EVENT_STAGE_DONE, {"job_id": job["id"], "name": job["name"], "stage": job["stages"][i],
                                          "stage_number": i + 1, "stage_count": len(job["stages"]), "by": by})
        if target + 1 >= len(job["stages"]):
            return self.complete_job(job["id"], by)
        job["stage"] = target + 1
        return job

    def untick_stage(self, ref: str, stage: Any = None) -> dict[str, Any]:
        """BR-STAGE-11: step back. The given stage (its name or number; the last one
        ticked if none) and any after it are no longer ticked. Straight after the last
        stage finished the job, that finishing is undone too, as long as nothing else
        has been done to it since."""
        job = self.require_job(ref)
        if not job["stages"]:
            raise HouseholdError(f"'{job['name']}' has no stages")
        ticks = job["stage_ticks"]
        finished = job.get("last_round")
        if not ticks and finished and job.get("last_done") == finished["at"]:
            ticks = finished["ticks"]
        if not ticks:
            raise HouseholdError(f"No stage of '{job['name']}' is ticked")
        target = max(t["stage"] for t in ticks) if stage is None else self._stage_index(job, stage)
        if not any(t["stage"] == target for t in ticks):
            raise HouseholdError(f"'{job['stages'][target]}' isn't ticked for '{job['name']}'")
        if ticks is not job["stage_ticks"]:  # reopen the finished round
            self._undo_finish(job, finished)
        job["stage_ticks"] = [t for t in ticks if t["stage"] < target]
        job["stage"] = target
        job["stage_hold"] = None
        return job

    def can_undo(self, job: dict[str, Any]) -> bool:
        """BR-UNDO-02: the last Done can be undone until the job is done or ticked again,
        or for a day."""
        record = job.get("done_undo")
        at = parse_ts(record["at"]) if record else None
        return bool(at) and job.get("last_done") == record["at"] and self._now() - at <= timedelta(hours=UNDO_HOURS)

    def undo_done(self, ref: str, by: str | None = None) -> dict[str, Any]:
        """BR-UNDO-01/03: put a job back as it was before its last Done: when it was done
        and by whom, raised, its due date and next-time person, its stage round, the time
        logged and any session tick. One level only."""
        job = self.require_job(ref)
        if not self.can_undo(job):
            raise HouseholdError(f"'{job['name']}' has no Done to undo (it can be undone for {UNDO_HOURS} hours, until it's next done)")
        record = job["done_undo"]
        finished = job.get("last_round")
        if job["stages"] and finished and finished["at"] == record["at"] and finished["ticks"]:
            self.untick_stage(job["id"])  # BR-STAGE-11: back to before the last stage was ticked
        else:
            self._undo_finish(job, {**record, "ticks": []})
        job["coming_due_for"] = record["undo"].get("coming_due_for")
        job["done_undo"] = None
        self._fire(EVENT_UNDONE, {"job_id": job["id"], "name": job["name"], "by": by, "area_id": job.get("area_id")})
        return job

    def _undo_finish(self, job: dict[str, Any], finished: dict[str, Any]) -> None:
        for key in UNDO_KEYS:
            if key in finished["undo"]:
                value = finished["undo"][key]
                job[key] = list(value) if isinstance(value, list) else value
        job["durations"] = [row for row in job["durations"] if row["at"] != finished["at"]]
        job["last_round"] = None
        session = self.session_of_job(job["id"])
        if session is not None:
            tick = session["ticks"].get(job["id"])
            if tick is not None and tick["at"] == finished["at"]:
                del session["ticks"][job["id"]]

    @staticmethod
    def _stage_index(job: dict[str, Any], stage: Any) -> int:
        """A stage by its number (from 1) or its name."""
        stages = job["stages"]
        if isinstance(stage, int) and not isinstance(stage, bool) or (isinstance(stage, str) and stage.strip().isdigit()):
            number = int(stage)
            if not 1 <= number <= len(stages):
                raise HouseholdError(f"'{job['name']}' has stages 1 to {len(stages)}")
            return number - 1
        for i, name in enumerate(stages):
            if norm(name) == norm(stage):
                return i
        raise HouseholdError(f"'{job['name']}' has no stage called '{clean(stage)}'")

    def stage_ready_at(self, job: dict[str, Any]) -> datetime | None:
        """BR-STAGE-08: when the current stage is ready, if it waits on the one before
        and that's been ticked; else None."""
        waits, ticks = job.get("stage_waits") or [], job.get("stage_ticks") or []
        index = job.get("stage", 0)
        if not ticks or index >= len(waits) or not waits[index]:
            return None
        before = parse_ts(ticks[-1]["at"])
        return before + timedelta(hours=waits[index]) if before else None

    def hold_stage(self, ref: str, reason: str | None = None, until: datetime | None = None) -> dict[str, Any]:
        """BR-STAGE-12: hold the current stage until something releases it, such as a
        dishwasher that's still running. Until is when it's expected to be ready, if
        known; holding again changes the reason or the time. A hold nothing releases
        lapses after HOLD_MAX_HOURS."""
        job = self.require_job(ref)
        if not job["stages"]:
            raise HouseholdError(f"'{job['name']}' has no stages")
        hold = job.get("stage_hold") or {}
        reason = clean(reason)[:60] if reason else None
        job["stage_hold"] = {
            "at": hold.get("at") if self.stage_held(job) else self._ts(),
            "reason": reason or (hold.get("reason") if self.stage_held(job) else None),
            "until": until.isoformat() if until else None,
        }
        return job

    def release_stage(self, ref: str) -> dict[str, Any]:
        """BR-STAGE-12: the current stage is ready now. Nothing happens if it wasn't held."""
        job = self.require_job(ref)
        job["stage_hold"] = None
        return job

    def stage_held(self, job: dict[str, Any]) -> bool:
        hold = job.get("stage_hold")
        at = parse_ts(hold.get("at")) if hold else None
        return bool(at) and self._now() - at < timedelta(hours=HOLD_MAX_HOURS)

    def set_stages(self, ref: str, stages: list[str] | None) -> dict[str, Any]:
        """BR-STAGE-07: replace a job's stages (none removes them); it goes back to the first."""
        job = self.require_job(ref)
        names, waits = self._stages(stages)
        job.update(stages=names, stage_waits=waits, stage=0, stage_ticks=[], last_round=None, stage_hold=None,
                   done_undo=None)
        return job

    def _require_recurring(self, ref: str, what: str) -> dict[str, Any]:
        job = self.require_job(ref)
        if job["kind"] != RECURRING:
            raise HouseholdError(f"'{job['name']}' is {_KIND_TEXT[job['kind']]}. Only recurring jobs can be {what}")
        return job

    def skip_job(self, ref: str) -> dict[str, Any]:
        """BR-SKIP-01/02: move the due date one interval on without recording it as done,
        counted from the due date, or from today if that would still leave it due."""
        job = self._require_recurring(ref, "skipped")
        if rule := self._rule(job):  # BR-SCHED-06: the occurrence after this one
            start = self._rule_start(job)
            nxt = occurrence_after(rule, start, self.next_due(job))
            if nxt <= self._today():
                nxt = occurrence_after(rule, start, self._today())
        else:
            nxt = self.next_due(job) + timedelta(days=job["every_days"])
            if nxt <= self._today():
                nxt = self._today() + timedelta(days=job["every_days"])
        job["due_override"] = nxt.isoformat()
        self._fire(EVENT_SKIPPED, {"job_id": job["id"], "name": job["name"], "next_due": job["due_override"]})
        return job

    def snooze_job(self, ref: str, days: int | None = None) -> dict[str, Any]:
        """BR-SKIP-03: push this due date out (1 to 30 days, 3 if not said), counted from
        the later of the due date and today."""
        job = self._require_recurring(ref, "snoozed")
        days = DEFAULT_SNOOZE_DAYS if days is None else days
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_SNOOZE_DAYS:
            raise HouseholdError(f"Snooze for 1 to {MAX_SNOOZE_DAYS} days")
        nxt = max(self.next_due(job), self._today()) + timedelta(days=days)
        job["due_override"] = nxt.isoformat()
        self._fire(EVENT_SNOOZED, {"job_id": job["id"], "name": job["name"], "next_due": job["due_override"],
                                   "days": days})
        return job

    def set_due_date(self, ref: str, day: date | str | None) -> dict[str, Any]:
        """BR-SKIP-06: the job is due on this day, whatever its schedule says, until it's
        next done. Any kind of job; today or later, earlier or later than scheduled.
        None goes back to the schedule (an ad hoc or once-off job then has no due date)."""
        job = self.require_job(ref)
        if day in (None, ""):
            job["due_override"] = None
            return job
        if isinstance(day, str):
            try:
                day = date.fromisoformat(day)
            except ValueError as err:
                raise HouseholdError(f"'{day}' isn't a date: use YYYY-MM-DD") from err
        if day < self._today():
            raise HouseholdError("Pick today or a later date")
        if day > self._today() + timedelta(days=MAX_EVERY_DAYS):
            raise HouseholdError("Pick a date within 10 years")
        job["due_override"] = day.isoformat()
        return job

    def assign_job(self, ref: str, person: str | None) -> dict[str, Any]:
        """BR-JOB-11: who's doing the job next time, separate from its owner. Cleared
        when the job is next done; None clears it now."""
        job = self.require_job(ref)
        job["assignee"] = person or None
        return job

    def check_coming_due(self) -> list[dict[str, Any]]:
        """BR-DUE-01/04/05: fire "coming due" once for each due date, as soon as a
        recurring job with a lead time is that many days or fewer from it (checked at
        midnight, at start and whenever something changes)."""
        fired = []
        for job in self.jobs:
            if job["kind"] != RECURRING or job.get("lead_days") is None:
                continue
            nxt = self.next_due(job)
            days = (nxt - self._today()).days
            if days > job["lead_days"] or job.get("coming_due_for") == nxt.isoformat():
                continue
            job["coming_due_for"] = nxt.isoformat()
            self._fire(EVENT_COMING_DUE, {
                "job_id": job["id"], "name": job["name"], "kind": job["kind"], "area_id": job.get("area_id"),
                "owner": job.get("owner"), "next_due": nxt.isoformat(), "days_until_due": days,
                "lead_days": job["lead_days"], "materials": list(job["materials"]), "stages": list(job["stages"]),
            })
            fired.append(job)
        return fired

    def tidy_once_jobs(self) -> list[dict[str, Any]]:
        """BR-ONCE-03: a once-off job done a week ago or more is removed, unless it's in
        an open session (it goes once that session has ended)."""
        gone = []
        for job in list(self.jobs):
            if job["kind"] != ONCE or self.status(job) != DONE or self.session_of_job(job["id"]):
                continue
            days = self._days_since(job.get("last_done"))
            if days is not None and days >= ONCE_KEEP_DAYS:
                gone.append(self.remove_job(job["id"]))
        return gone

    def next_due(self, job: dict[str, Any]) -> date | None:
        """The set, skipped or snoozed date if there is one (BR-SKIP-04/06), else last
        done plus every_days, or today if never done. An ad hoc or once-off job has a due
        date only when one is set."""
        if job.get("due_override"):
            try:
                return self._in_season(job, date.fromisoformat(job["due_override"]))
            except ValueError:
                pass
        if job.get("kind", RECURRING) != RECURRING:
            return None
        # BR-STAGE-10: from when the last round began (a job without stages begins and
        # ends at once), so a dishwasher emptied in the morning counts for the night before.
        done = parse_ts(job.get("last_started")) or parse_ts(job.get("last_done"))
        if self._rule(job):
            return self._in_season(job, self._scheduled_due(job, self._local_date(done) if done else None))
        if done is None:
            return self._in_season(job, self._today())
        return self._in_season(job, self._local_date(done) + timedelta(days=job["every_days"]))

    def _rule(self, job: dict[str, Any]) -> str | None:
        """BR-SCHED-01: the job's calendar schedule, while Fixed schedules is on."""
        return job.get("schedule_rule") if "fixed_schedule" in self.features and job.get("kind") == RECURRING else None

    def _rule_start(self, job: dict[str, Any]) -> date:
        try:
            return date.fromisoformat(job.get("schedule_start") or "")
        except ValueError:
            return date(2026, 1, 5)  # a Monday

    def _scheduled_due(self, job: dict[str, Any], done: date | None) -> date:
        """BR-SCHED-04: the first occurrence after it was done, where doing it in the days
        just before an occurrence (its "soon" window) counts for that occurrence. Missed
        ones don't pile up: it's due from the first one missed. Never done: the next one
        from today."""
        rule, start = job["schedule_rule"], self._rule_start(job)
        if done is None:
            return occurrence_on_or_after(rule, start, self._today())
        nxt = occurrence_on_or_after(rule, start, done)
        if (nxt - done).days <= soon_days(job["every_days"]):
            nxt = occurrence_after(rule, start, nxt)
        return nxt

    def _months(self, job: dict[str, Any]) -> list[int]:
        """BR-SEASON-01: the months it's in season, while Seasons is on ([] all year)."""
        if "seasons" not in self.features or job.get("kind") != RECURRING:
            return []
        return job.get("active_months") or []

    def _in_season(self, job: dict[str, Any], day: date) -> date:
        """BR-SEASON-02: a due date out of season moves to the start of the next season
        (its first occurrence then, on a fixed schedule)."""
        months = self._months(job)
        for _ in range(3):
            if not months or day.month in months:
                return day
            day = season_start(months, day)
            if rule := self._rule(job):
                day = occurrence_on_or_after(rule, self._rule_start(job), day)
        return day

    def _local_date(self, ts: datetime) -> date:
        # The clock's "today" is local; convert a stored UTC time the same way.
        now = self._now()
        return ts.astimezone(now.tzinfo).date() if now.tzinfo else ts.date()

    def status(self, job: dict[str, Any]) -> str:
        """BR-JOB-03: due (today or overdue), soon, or done (nothing to do yet).
        An ad hoc job is needed (raised) or idle. A once-off job is needed until it's
        done after it was added (BR-ONCE-02). Any job whose first stage is ticked is
        in progress until its last one is (BR-STAGE-09)."""
        if job.get("stages") and job.get("stage_ticks"):
            return IN_PROGRESS
        days = (nxt - self._today()).days if (nxt := self.next_due(job)) else None
        if job.get("kind") == ADHOC:
            # BR-SKIP-06: with a due date it's due from that day; until then raised is
            # needed, and an idle one is coming up in the last week.
            if days is not None and days <= 0:
                return DUE
            if job.get("raised"):
                return NEEDED
            return SOON if days is not None and days <= MAX_SOON_DAYS else IDLE
        if job.get("kind") == ONCE:
            done, raised = parse_ts(job.get("last_done")), parse_ts(job.get("raised"))
            if done and (raised is None or done >= raised):
                return DONE
            return DUE if days is not None and days <= 0 else NEEDED
        if days <= 0:
            return DUE
        if days <= soon_days(job["every_days"]):
            return SOON
        return DONE

    def is_overdue(self, job: dict[str, Any]) -> bool:
        """BR-DUE-07: late by at least a quarter of its interval (and at least 2 days)."""
        nxt = self.next_due(job)
        if nxt is None or job.get("stage_ticks"):
            return False
        if self.status(job) != DUE:
            return False
        late = (self._today() - nxt).days
        return late >= max(OVERDUE_MIN_DAYS, math.ceil((job.get("every_days") or 0) * OVERDUE_SHARE))

    def describe_job(self, job: dict[str, Any]) -> dict[str, Any]:
        nxt = self.next_due(job)
        session = self.session_of_job(job["id"])
        return {
            **job,
            "next_due": nxt.isoformat() if nxt else None,
            "days_until_due": (nxt - self._today()).days if nxt else None,
            # BR-DUE-07: late by a big share of its interval
            "overdue": self.is_overdue(job),
            "routine": self.is_routine(job),
            "status": self.status(job),
            "raised_days": self._days_since(job.get("raised")),
            "session_id": session["id"] if session else None,
            "session": session["name"] if session else None,
            # BR-STAGE-02: "Put on (2 of 3)"
            "stage_name": job["stages"][min(job["stage"], len(job["stages"]) - 1)] if job["stages"] else None,
            "stage_number": min(job["stage"], len(job["stages"]) - 1) + 1 if job["stages"] else None,
            "stage_count": len(job["stages"]) or None,
            "stage_ready_at": ready.isoformat() if (ready := self.stage_ready_at(job)) else None,
            "round_started": job["stage_ticks"][0]["at"] if job["stage_ticks"] else None,
            # BR-STAGE-12
            "stage_held": (held := self.stage_held(job)),
            "stage_hold_reason": job["stage_hold"].get("reason") if held else None,
            "stage_hold_until": job["stage_hold"].get("until") if held else None,
            # BR-SCHED-05, BR-SEASON-03 (only while the features are on)
            "schedule_text": rule_text(rule) if (rule := self._rule(job)) else None,
            "in_season": self._today().month in months if (months := self._months(job)) else None,
            "season_starts": season_start(months, self._today()).isoformat()
            if months and self._today().month not in months else None,
            # BR-UNDO-04: whether the card offers Undo done (only while the feature is on)
            "can_undo": "undo" in self.features and self.can_undo(job),
            # BR-STAGE-11: the finished round's ticks, while it can still be unticked
            "finished_ticks": self._finished_ticks(job),
            # BR-TIME-02..07
            "timer_started": (job.get("timer") or {}).get("started"),
            "timer_by": (job.get("timer") or {}).get("by"),
            "timer_stale": self.timer_stale(job),
            "measured_minutes": self.measured_minutes(job),
        }

    def _finished_ticks(self, job: dict[str, Any]) -> list[dict[str, Any]] | None:
        finished = job.get("last_round")
        if job.get("stage_ticks") or not finished or job.get("last_done") != finished["at"]:
            return None
        return finished["ticks"]

    def job_rank(self, job: dict[str, Any]) -> tuple:
        """BR-JOB-05: the order within a room: due, then needed ad hoc and once-off
        (oldest first), then soon, then the rest by next due date, then idle ad hoc,
        then done once-off jobs."""
        status = self.status(job)
        name = norm(job["name"])
        if status == IN_PROGRESS:  # BR-STAGE-09: on top, unless it's waiting
            ready = self.stage_ready_at(job)
            if self.stage_held(job):  # BR-STAGE-12
                until = parse_ts(job["stage_hold"].get("until"))
                return (2, until.date().isoformat() if until else self._today().isoformat(), name)
            return (0, "", name) if ready is None or ready <= self._now() else (2, ready.date().isoformat(), name)
        if status == NEEDED:
            return (1, job.get("raised") or "", name)
        if status == IDLE:
            return (4, "", name)
        if status == DONE and job.get("kind") == ONCE:
            return (5, "", name)
        due = self.next_due(job).isoformat()
        return ({DUE: 0, SOON: 2}.get(status, 3), due, name)

    def pick_rank(self, job: dict[str, Any]) -> tuple:
        """BR-SES-02: the order to pick from for a session: due, needed, soon, idle,
        then recurring jobs that aren't due yet (soonest first)."""
        status = self.status(job)
        name = norm(job["name"])
        if status == IN_PROGRESS:
            return (0, "", name)
        if status == NEEDED:
            return (1, job.get("raised") or "", name)
        if status == IDLE:
            return (3, "", name)
        due = self.next_due(job).isoformat()
        return ({DUE: 0, SOON: 2}.get(status, 4), due, name)

    def job_groups(self, area_ids: list[str], *, picking: bool = False) -> list[dict[str, Any]]:
        """BR-JOB-05: jobs grouped by room, rooms in the given order (area name order),
        then "No room" last (with any job whose room no longer exists). Empty rooms are
        left out. Each group lists job ids in the order above.

        picking: the session picker's order instead (BR-SES-02), leaving out once-off
        jobs that are already done."""
        known = set(area_ids)
        rank = self.pick_rank if picking else self.job_rank
        groups: dict[str | None, list[dict[str, Any]]] = {}
        for job in self.jobs:
            if picking and job["kind"] == ONCE and self.status(job) == DONE:
                continue
            area = job.get("area_id") if job.get("area_id") in known else None
            groups.setdefault(area, []).append(job)
        out = []
        for area in [*area_ids, None]:
            jobs = groups.get(area)
            if jobs:
                out.append({"area_id": area, "job_ids": [j["id"] for j in sorted(jobs, key=rank)]})
        return out

    # ============================================================= sessions
    # A session is a named list of jobs to do in one go (BR-SES-01). Several can be
    # open at once; a job is in at most one. Ticking one off marks it done for real
    # (BR-SES-04); ending the session leaves what wasn't done as it was (BR-SES-07).

    @property
    def sessions(self) -> dict[str, dict[str, Any]]:
        return self.data["sessions"]

    def open_sessions(self) -> list[dict[str, Any]]:
        """Open sessions, oldest first."""
        return sorted(self.sessions.values(), key=lambda s: s.get("started") or "")

    def find_session(self, ref: str | None) -> dict[str, Any] | None:
        """An open session by id or by name (case-insensitive)."""
        if ref in self.sessions:
            return self.sessions[ref]
        key = norm(ref)
        return next((s for s in self.sessions.values() if norm(s["name"]) == key), None)

    def require_session(self, ref: str | None) -> dict[str, Any]:
        """The session named, or the only open one when none is named (BR-SES-03)."""
        if clean(ref):
            session = self.find_session(ref)
            if session is None:
                raise HouseholdError(f"There's no open session called '{clean(ref)}'")
            return session
        open_ = self.open_sessions()
        if not open_:
            raise HouseholdError("There's no session open. Start one first")
        if len(open_) > 1:
            names = ", ".join(f"'{s['name']}'" for s in open_)
            raise HouseholdError(f"There are {len(open_)} sessions open ({names}), so say which session")
        return open_[0]

    def session_of_job(self, job_id: str) -> dict[str, Any] | None:
        return next((s for s in self.sessions.values() if job_id in s["job_ids"]), None)

    def _session_name(self, value: Any, session: dict[str, Any] | None = None) -> str:
        name = clean(value)
        if not name:
            raise HouseholdError("Give the session a name")
        if len(name) > MAX_SESSION_NAME:
            raise HouseholdError(f"A session's name can be up to {MAX_SESSION_NAME} characters")
        other = self.find_session(name)
        if other is not None and other is not session:
            raise HouseholdError(f"There's already a session called '{name}' open")
        return name

    def _default_session_name(self) -> str:
        """BR-SES-01: "Session Sat 12 Dec", then "Session Sat 12 Dec 2" and so on."""
        now = self._now()
        base = f"Session {now:%a} {now.day} {now:%b}"
        name, n = base, 1
        while self.find_session(name) is not None:
            n += 1
            name = f"{base} {n}"
        return name

    @staticmethod
    def _available(value: Any) -> int | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise HouseholdError("The time available must be a whole number of minutes")
        try:
            minutes = int(value)
        except (TypeError, ValueError) as err:
            raise HouseholdError("The time available must be a whole number of minutes") from err
        if not MIN_AVAILABLE <= minutes <= MAX_AVAILABLE:
            raise HouseholdError(f"The time available must be between {MIN_AVAILABLE} and {MAX_AVAILABLE} minutes")
        return minutes

    def _jobs_for_session(self, refs: Any, session: dict[str, Any] | None) -> list[dict[str, Any]]:
        """The jobs named, each once, checking none is in another open session (BR-SES-01)."""
        if refs is None:
            return []
        if isinstance(refs, str):
            refs = [refs]
        jobs: list[dict[str, Any]] = []
        for ref in refs:
            job = self.require_job(ref)
            other = self.session_of_job(job["id"])
            if other is not None and other is not session:
                raise HouseholdError(f"'{job['name']}' is already in session '{other['name']}'")
            if job not in jobs:
                jobs.append(job)
        return jobs

    def start_session(
        self, name: str | None = None, available_minutes: int | None = None,
        jobs: list[str] | str | None = None, by: str | None = None, *,
        sticky: bool = False, area_id: str | None = None, room_name: str | None = None,
    ) -> dict[str, Any]:
        """BR-SES-01: open a session, optionally with the time available and some jobs.
        BR-SES-12/15: a sticky one belongs to a room (one per room), is named after it
        unless told otherwise, and stays open until ended."""
        if len(self.sessions) >= MAX_SESSIONS:
            raise HouseholdError(f"There can be up to {MAX_SESSIONS} sessions open. End one first")
        if sticky:
            if not area_id:
                raise HouseholdError("A sticky session needs a room")
            other = next((x for x in self.sessions.values() if x.get("sticky") and x.get("area_id") == area_id), None)
            if other is not None:
                raise HouseholdError(f"{room_name or 'That room'} already has a sticky session: '{other['name']}'")
        if clean(name):
            name = self._session_name(name)
        elif sticky and clean(room_name):
            base, name, n = clean(room_name), clean(room_name), 1
            while self.find_session(name) is not None:
                n += 1
                name = f"{base} {n}"
        else:
            name = self._default_session_name()
        available = self._available(available_minutes)
        picked = self._jobs_for_session(jobs, None)
        session = {
            "id": _new_id(),
            "name": name,
            "started": self._ts(),
            "started_by": by or None,
            "available_minutes": available,
            "job_ids": [j["id"] for j in picked],
            "ticks": {},
            "ended": None,
            "sticky": bool(sticky),
            "area_id": area_id if sticky else None,
        }
        self.sessions[session["id"]] = session
        return session

    def update_session(self, ref: str | None, name: str | None = None, **changes: Any) -> dict[str, Any]:
        """BR-SES-03: rename a session, or change the time available (None for no limit)."""
        session = self.require_session(ref)
        new: dict[str, Any] = {}
        if name is not None:
            new["name"] = self._session_name(name, session)
        if "available_minutes" in changes:
            new["available_minutes"] = self._available(changes["available_minutes"])
        session.update(new)
        return session

    def add_to_session(self, jobs: list[str] | str, ref: str | None = None) -> dict[str, Any]:
        """BR-SES-03: put jobs in a session. A job already in it stays where it is.
        BR-SES-14: in a sticky session, a name that isn't a job becomes a new once-off
        job in its room."""
        session = self.require_session(ref)
        refs = [jobs] if isinstance(jobs, str) else list(jobs or [])
        if session.get("sticky"):
            for ref_ in refs:
                if clean(ref_) and self.find_job(ref_) is None:
                    self.add_job(ref_, kind=ONCE, area_id=session.get("area_id"))
        for job in self._jobs_for_session(refs, session):
            if job["id"] not in session["job_ids"]:
                session["job_ids"].append(job["id"])
        return session

    def remove_from_session(self, ref: str) -> dict[str, Any]:
        """BR-SES-03: take a job out of its session. If it was ticked off, it stays done."""
        job = self.require_job(ref)
        session = self._drop_from_session(job["id"])
        if session is None:
            raise HouseholdError(f"'{job['name']}' isn't in a session")
        return session

    def _drop_from_session(self, job_id: str) -> dict[str, Any] | None:
        session = self.session_of_job(job_id)
        if session is not None:
            session["job_ids"].remove(job_id)
            session["ticks"].pop(job_id, None)
        return session

    def set_session_job(
        self, ref: str, done: bool = True, minutes: int | None = None, by: str | None = None
    ) -> dict[str, Any]:
        """BR-SES-04/05: tick a session's job off (it's done, as with complete_job) or
        untick it. Unticking puts the job back as it was, unless it's been done again
        since, in which case that stands."""
        job = self.require_job(ref)
        session = self.session_of_job(job["id"])
        if session is None:
            raise HouseholdError(f"'{job['name']}' isn't in a session. Add it to one first")
        tick = session["ticks"].get(job["id"])
        if done:
            if tick is None:
                self.complete_job(job["id"], by, minutes)
            elif minutes is not None:
                tick["minutes"] = self._minutes(minutes, "How long it took")
                for row in job["durations"]:
                    if row["at"] == tick["at"]:
                        row["minutes"] = tick["minutes"]
                        break
                else:
                    job["durations"].append({"at": tick["at"], "minutes": tick["minutes"], "by": tick.get("by")})
                    del job["durations"][:-MAX_DURATIONS]
            return session
        if tick is None:
            return session
        if job.get("last_done") == tick["at"]:
            undo = tick.get("undo") or {}
            for key in UNDO_KEYS:
                if key in undo:  # ticks from before 0.9.0 hold only the first three
                    job[key] = list(undo[key]) if isinstance(undo[key], list) else undo[key]
            job["durations"] = [row for row in job["durations"] if row["at"] != tick["at"]]
        del session["ticks"][job["id"]]
        return session

    def end_session(self, ref: str | None = None, by: str | None = None) -> dict[str, Any]:
        """BR-SES-07/08: close a session. Jobs not done go back to the list unchanged;
        a record goes in the session log and an event says what was and wasn't done."""
        session = self.require_session(ref)
        by_id = {j["id"]: j for j in self.jobs}
        done, not_done = [], []
        for job_id in session["job_ids"]:
            job = by_id.get(job_id)
            if job is None:
                continue
            tick = session["ticks"].get(job_id)
            if tick:
                done.append({"name": job["name"], "minutes": tick.get("minutes"), "by": tick.get("by")})
            else:
                not_done.append(job["name"])
        record = {
            "id": session["id"],
            "name": session["name"],
            "started": session["started"],
            "started_by": session.get("started_by"),
            "ended": self._ts(),
            "ended_by": by or None,
            "available_minutes": session.get("available_minutes"),
            "done": done,
            "not_done": not_done,
            "sticky": bool(session.get("sticky")),
            "area_id": session.get("area_id"),
        }
        del self.sessions[session["id"]]
        log = self.data["session_log"]
        log.append(record)
        del log[:-MAX_SESSION_LOG]
        self._fire(EVENT_SESSION_ENDED, {"session_id": record["id"], "name": record["name"],
                                          "available_minutes": record["available_minutes"],
                                          "done": done, "not_done": not_done,
                                          "sticky": record["sticky"], "area_id": record["area_id"]})
        return record

    def end_stale_sessions(self) -> list[dict[str, Any]]:
        """BR-SES-09: run at midnight: a session open more than a day ends. Sticky
        sessions stay open until someone ends them (BR-SES-12)."""
        now = self._now()
        stale = [s for s in self.open_sessions()
                 if not s.get("sticky") and ((started := parse_ts(s.get("started"))) is None
                                             or now - started > timedelta(hours=SESSION_MAX_HOURS))]
        return [self.end_session(s["id"]) for s in stale]

    def describe_session(self, session: dict[str, Any]) -> dict[str, Any]:
        """A session with its jobs and totals (BR-SES-01): planned is the sum of the
        estimates known, with how many have none; done is the time taken (or the estimate
        where no time was given); remaining is the time available less planned."""
        by_id = {j["id"]: j for j in self.jobs}
        jobs = []
        for job_id in session["job_ids"]:
            job = by_id.get(job_id)
            if job is None:
                continue
            tick = session["ticks"].get(job_id)
            jobs.append({**self.describe_job(job), "done": bool(tick),
                         "done_by": tick.get("by") if tick else None,
                         "done_minutes": tick.get("minutes") if tick else None})
        planned = sum(j["estimate_minutes"] for j in jobs if j.get("estimate_minutes"))
        done_minutes = sum((j["done_minutes"] or j.get("estimate_minutes") or 0) for j in jobs if j["done"])
        available = session.get("available_minutes")
        return {
            "id": session["id"],
            "name": session["name"],
            "started": session["started"],
            "started_by": session.get("started_by"),
            "available_minutes": available,
            "sticky": bool(session.get("sticky")),
            "area_id": session.get("area_id"),
            "jobs": jobs,
            "done": sum(1 for j in jobs if j["done"]),
            "total": len(jobs),
            "planned_minutes": planned,
            "unknown_count": sum(1 for j in jobs if not j.get("estimate_minutes")),
            "done_minutes": done_minutes,
            "remaining_minutes": available - planned if available is not None else None,
        }

    def _days_since(self, ts: str | None) -> int | None:
        when = parse_ts(ts)
        return (self._today() - self._local_date(when)).days if when else None

    # ============================================================= snapshot

    def snapshot(self) -> dict[str, Any]:
        jobs = [self.describe_job(j) for j in sorted(self.jobs, key=self.job_rank)]
        return {
            "jobs": jobs,
            "sessions": [self.describe_session(s) for s in self.open_sessions()],
            "session_log": list(reversed(self.data["session_log"])),  # newest first
            "fresh_start_count": self.fresh_start_count(),  # BR-JOB-02
        }
