"""Pure household-jobs model: no Home Assistant imports, so it's easy to test.

Two things live here:

- **Jobs** (BR-JOB): household jobs, of two kinds. A *recurring* job is due a
  number of days after it was last done; doing one late restarts its clock from
  then, so nothing piles up. An *ad hoc* job (BR-ADHOC) has no interval: it's
  raised when it needs doing and goes idle again once done. Jobs can carry an
  estimate and keep how long they took (BR-TIME).
- **Rooms** (BR-ROOM): each room has its own list of tidy-up tasks (sort a
  cupboard, wipe the skirting boards), like a shopping catalogue. A *room project*
  picks some of them to do this round, like a shop. Once started the project
  can't change; finishing it resets the clock on each task done. Then the next
  room comes up.

Rooms are Home Assistant areas, passed in by id.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
import uuid

MAX_EVERY_DAYS = 3650
MAX_JOBS = 200
MAX_ROOM_TASKS = 100
MAX_NOTE = 500  # characters in a job's or task's note (BR-NOTE-01)
MAX_ROOM_LOG = 50  # finished room projects kept (BR-ROOM-07)
MAX_MINUTES = 1440  # an estimate or a measured time: up to a day (BR-TIME-01/02)
MAX_DURATIONS = 10  # measured times kept per job (BR-TIME-02)

# Job kinds (BR-JOB-01, BR-ADHOC-01)
RECURRING = "recurring"
ADHOC = "adhoc"
KINDS = [RECURRING, ADHOC]

# Job status: recurring (BR-JOB-03) and ad hoc (BR-ADHOC-02)
DUE = "due"
SOON = "soon"
DONE = "done"
NEEDED = "needed"
IDLE = "idle"
STATUSES = [DUE, SOON, DONE, NEEDED, IDLE]

# Room project state (BR-ROOM-01)
PLANNING = "planning"
ACTIVE = "active"

EVENT_JOB_DONE = "job_done"
EVENT_ROOM_FINISHED = "room_finished"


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


def soon_days(every_days: int) -> int:
    """How many days before it's due a job shows as 'due soon': about a sixth of its
    interval, at least a day and at most a week."""
    return max(1, min(7, round(every_days / 6)))


def default_data() -> dict[str, Any]:
    # sessions / session_log are stored from 0.5.0 but unused until 0.6.0 (named session lists).
    return {"jobs": [], "project": None, "room_tasks": [], "room_history": {}, "room_log": [],
            "sessions": {}, "session_log": []}


def normalise(data: dict[str, Any]) -> dict[str, Any]:
    """Fill fields added in later versions so older stored data keeps working."""
    for key, value in default_data().items():
        data.setdefault(key, value)
    for job in data["jobs"]:
        job.setdefault("owner", None)
        job.setdefault("last_done_by", None)
        job.setdefault("note", "")
        # 0.5.0 (storage minor version 2): every older job is recurring (NFR-03).
        job.setdefault("kind", RECURRING)
        job.setdefault("estimate_minutes", None)
        job.setdefault("durations", [])
        job.setdefault("timer", None)  # unused until 0.7.0
        job.setdefault("raised", None)
    _migrate_rooms(data)
    for task in data["room_tasks"]:
        task.setdefault("note", "")
    return data


def _migrate_rooms(data: dict[str, Any]) -> None:
    """0.1/0.2 kept a project's tasks inside the project and leftovers in a backlog.
    From 0.3 each room has a task list, and a project picks from it (NFR-02)."""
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
    def _kind(value: Any) -> str:
        kind = norm(value).replace(" ", "").replace("-", "").replace("_", "") or RECURRING
        if kind not in KINDS:
            raise HouseholdError("A job is either recurring or ad hoc")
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
    ) -> dict[str, Any]:
        """BR-JOB-01: a named job, optionally in a room and owned. A recurring job repeats
        every N days; an ad hoc one has no interval and starts raised unless told not to
        (BR-ADHOC-01). Any job can have an estimate (BR-TIME-01)."""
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
            # Ad hoc jobs have no interval: anything given is ignored.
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
            "raised": self._ts() if kind == ADHOC and raised else None,
        }
        self.jobs.append(job)
        return job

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
        if kind == RECURRING:
            # BR-ADHOC-04: ad hoc to recurring needs how often; it's then due every_days
            # after it was last done, or now if never done.
            if every is None and job.get("every_days") is None:
                raise self._needs_every(new.get("name", job["name"]))
            new["every_days"] = self._every(every) if every is not None else job["every_days"]
            new["raised"] = None
        else:
            if every is not None and job["kind"] == ADHOC:
                raise HouseholdError(f"'{job['name']}' is ad hoc, so it has no how often. Make it recurring first")
            new["every_days"] = None  # BR-ADHOC-04: recurring to ad hoc clears the interval
        new["kind"] = kind
        if "estimate_minutes" in changes:
            new["estimate_minutes"] = self._estimate(changes["estimate_minutes"])
        for key in ("area_id", "owner"):
            if key in changes:
                new[key] = changes[key] or None
        if changes.get("note") is not None:
            new["note"] = clean_note(changes["note"])
        job.update(new)
        return job

    def remove_job(self, ref: str) -> dict[str, Any]:
        job = self.require_job(ref)
        self.data["jobs"] = [j for j in self.jobs if j is not job]
        return job

    def complete_job(self, ref: str, by: str | None = None, minutes: int | None = None) -> dict[str, Any]:
        """BR-JOB-02: mark a job done now. A recurring job's next due date counts from
        today; an ad hoc job goes idle and stays listed (BR-ADHOC-03). Minutes, if given,
        are kept as how long it took (BR-TIME-02)."""
        job = self.require_job(ref)
        if minutes is not None:
            minutes = self._minutes(minutes, "How long it took")
        now = self._ts()
        job["last_done"] = now
        job["last_done_by"] = by or None
        if job["kind"] == ADHOC:
            job["raised"] = None
        if minutes is not None:
            job["durations"].append({"at": now, "minutes": minutes, "by": by or None})
            del job["durations"][:-MAX_DURATIONS]
        self._fire(EVENT_JOB_DONE, {"job_id": job["id"], "name": job["name"], "by": by,
                                    "area_id": job.get("area_id"), "kind": job["kind"],
                                    "minutes": minutes})
        return job

    def raise_job(self, ref: str) -> dict[str, Any]:
        """BR-ADHOC-02: an ad hoc job needs doing. Raising one that's already raised keeps
        the first time, so how long it has waited stays true."""
        job = self.require_job(ref)
        if job["kind"] != ADHOC:
            raise HouseholdError(f"'{job['name']}' is a recurring job. Only ad hoc jobs can be raised")
        if not job.get("raised"):
            job["raised"] = self._ts()
        return job

    def next_due(self, job: dict[str, Any]) -> date | None:
        if job.get("kind") == ADHOC:
            return None
        done = parse_ts(job.get("last_done"))
        if done is None:
            return self._today()
        return self._local_date(done) + timedelta(days=job["every_days"])

    def _local_date(self, ts: datetime) -> date:
        # The clock's "today" is local; convert a stored UTC time the same way.
        now = self._now()
        return ts.astimezone(now.tzinfo).date() if now.tzinfo else ts.date()

    def status(self, job: dict[str, Any]) -> str:
        """BR-JOB-03: due (today or overdue), soon, or done (nothing to do yet).
        BR-ADHOC-02: an ad hoc job is needed (raised) or idle."""
        if job.get("kind") == ADHOC:
            return NEEDED if job.get("raised") else IDLE
        days = (self.next_due(job) - self._today()).days
        if days <= 0:
            return DUE
        if days <= soon_days(job["every_days"]):
            return SOON
        return DONE

    def describe_job(self, job: dict[str, Any]) -> dict[str, Any]:
        nxt = self.next_due(job)
        return {
            **job,
            "next_due": nxt.isoformat() if nxt else None,
            "days_until_due": (nxt - self._today()).days if nxt else None,
            "status": self.status(job),
            "raised_days": self._days_since(job.get("raised")),
        }

    def job_rank(self, job: dict[str, Any]) -> tuple:
        """BR-UI-03: the order within a room: due, then needed ad hoc (oldest raised
        first), then soon, then the rest by next due date, then idle ad hoc."""
        status = self.status(job)
        name = norm(job["name"])
        if status == NEEDED:
            return (1, job.get("raised") or "", name)
        if status == IDLE:
            return (4, "", name)
        due = self.next_due(job).isoformat()
        return ({DUE: 0, SOON: 2}.get(status, 3), due, name)

    def job_groups(self, area_ids: list[str]) -> list[dict[str, Any]]:
        """BR-UI-03: jobs grouped by room, rooms in the given order (area name order),
        then "No room" last (with any job whose room no longer exists). Empty rooms are
        left out. Each group lists job ids in the order above."""
        known = set(area_ids)
        groups: dict[str | None, list[dict[str, Any]]] = {}
        for job in self.jobs:
            area = job.get("area_id") if job.get("area_id") in known else None
            groups.setdefault(area, []).append(job)
        out = []
        for area in [*area_ids, None]:
            jobs = groups.get(area)
            if jobs:
                out.append({"area_id": area, "job_ids": [j["id"] for j in sorted(jobs, key=self.job_rank)]})
        return out

    # ========================================================= room tasks
    # Each room (area) has its own list of tidy-up tasks, kept for good (BR-ROOM-01).
    # A room project picks some of them to do this round, like a shop picks from
    # the catalogue.

    @property
    def room_tasks(self) -> list[dict[str, Any]]:
        return self.data["room_tasks"]

    def tasks_for(self, area_id: str) -> list[dict[str, Any]]:
        return [t for t in self.room_tasks if t["area_id"] == area_id]

    def find_room_task(self, ref: str | None, area_id: str | None = None) -> dict[str, Any] | None:
        """A room task by id, or by name within a room (the project's room if none given)."""
        for t in self.room_tasks:
            if t["id"] == ref:
                return t
        area_id = area_id or (self.project["area_id"] if self.project else None)
        key = norm(ref)
        for t in self.room_tasks:
            if (area_id is None or t["area_id"] == area_id) and norm(t["name"]) == key:
                return t
        return None

    def require_room_task(self, ref: str | None, area_id: str | None = None) -> dict[str, Any]:
        task = self.find_room_task(ref, area_id)
        if task is None:
            raise HouseholdError(f"There's no room task called '{clean(ref)}'")
        return task

    def add_room_task(self, area_id: str | None, name: str, note: str | None = None) -> dict[str, Any]:
        """BR-ROOM-02: add a task to any room's list, at any time. If that room's project
        is being planned, the task is picked for it too. If it's under way, the task
        waits for the room's next turn (the project itself doesn't change)."""
        area_id = area_id or (self.project["area_id"] if self.project else None)
        if not area_id:
            raise HouseholdError("Pick a room for the task")
        name = clean(name)
        if not name:
            raise HouseholdError("Give the task a name")
        if any(norm(t["name"]) == norm(name) for t in self.tasks_for(area_id)):
            raise HouseholdError(f"'{name}' is already on this room's list")
        if len(self.tasks_for(area_id)) >= MAX_ROOM_TASKS:
            raise HouseholdError(f"A room can have up to {MAX_ROOM_TASKS} tasks")
        task = {"id": _new_id(), "area_id": area_id, "name": name, "created": self._ts(),
                "last_done": None, "last_done_by": None, "times_done": 0, "note": clean_note(note)}
        self.room_tasks.append(task)
        project = self.project
        if project and project["area_id"] == area_id and project["state"] == PLANNING:
            project["task_ids"].append(task["id"])
        return task

    def rename_room_task(
        self, ref: str, name: str | None = None, area_id: str | None = None, note: str | None = None
    ) -> dict[str, Any]:
        """BR-ROOM-02, BR-NOTE-01: reword a task or change its note. It changes everywhere,
        including a project under way."""
        task = self.require_room_task(ref, area_id)
        if name is not None:
            name = clean(name)
            if not name:
                raise HouseholdError("Give the task a name")
            if any(t is not task and norm(t["name"]) == norm(name) for t in self.tasks_for(task["area_id"])):
                raise HouseholdError(f"'{name}' is already on this room's list")
            task["name"] = name
        if note is not None:
            task["note"] = clean_note(note)
        return task

    def remove_room_task(self, ref: str, area_id: str | None = None) -> dict[str, Any]:
        """BR-ROOM-02: delete a task from its room's list. Not while it's part of a project
        under way: that project can't change (BR-ROOM-04)."""
        task = self.require_room_task(ref, area_id)
        project = self.project
        if project and task["id"] in project["task_ids"]:
            if project["state"] == ACTIVE:
                raise HouseholdError(f"'{task['name']}' is part of the room project under way. Finish it first")
            project["task_ids"].remove(task["id"])
        self.data["room_tasks"] = [t for t in self.room_tasks if t is not task]
        return task

    # ========================================================= room project

    @property
    def project(self) -> dict[str, Any] | None:
        return self.data["project"]

    def _require_project(self) -> dict[str, Any]:
        if self.project is None:
            raise HouseholdError("There's no room project. Pick a room first")
        return self.project

    def set_room(self, area_id: str) -> dict[str, Any]:
        """BR-ROOM-03: start planning a project for a room. A project being planned can be
        swapped for another room; one under way can't (BR-ROOM-04)."""
        if not area_id:
            raise HouseholdError("Pick a room")
        project = self.project
        if project and project["area_id"] == area_id:
            return project
        if project and project["state"] == ACTIVE:
            raise HouseholdError("A room project is under way. Finish it before starting another room")
        self.data["project"] = {
            "id": _new_id(),
            "area_id": area_id,
            "state": PLANNING,
            "created": self._ts(),
            "started": None,
            "task_ids": [],
            "ticks": {},
        }
        return self.project

    def select_task(self, ref: str, selected: bool = True) -> dict[str, Any]:
        """BR-ROOM-03: while planning, pick (or unpick) a task from the room's list."""
        project = self._require_project()
        if project["state"] != PLANNING:
            raise HouseholdError("The room project is under way, so what's in it can't change")
        task = self.require_room_task(ref, project["area_id"])
        if task["area_id"] != project["area_id"]:
            raise HouseholdError(f"'{task['name']}' belongs to another room")
        if selected and task["id"] not in project["task_ids"]:
            project["task_ids"].append(task["id"])
        elif not selected and task["id"] in project["task_ids"]:
            project["task_ids"].remove(task["id"])
        return project

    def start_project(self) -> dict[str, Any]:
        """BR-ROOM-04: lock the selection. From here only ticking changes."""
        project = self._require_project()
        if project["state"] == ACTIVE:
            return project
        if not project["task_ids"]:
            raise HouseholdError("Pick some tasks for this room first")
        project["state"] = ACTIVE
        project["started"] = self._ts()
        return project

    def _project_task(self, ref: str) -> dict[str, Any]:
        project = self._require_project()
        task = self.require_room_task(ref, project["area_id"])
        if task["id"] not in project["task_ids"]:
            raise HouseholdError(f"'{task['name']}' isn't part of this room project")
        return task

    def set_task_done(self, ref: str, done: bool, by: str | None = None) -> dict[str, Any]:
        """Tick (or untick) a task of the project under way. Finishing the room is a
        separate, confirmed step (BR-ROOM-05)."""
        project = self._require_project()
        if project["state"] != ACTIVE:
            raise HouseholdError("Start the room project before ticking things off")
        task = self._project_task(ref)
        if done:
            project["ticks"][task["id"]] = {"at": self._ts(), "by": by or None}
        else:
            project["ticks"].pop(task["id"], None)
        return task

    def finish_project(self, by: str | None = None) -> dict[str, Any]:
        """BR-ROOM-05/06: close the room. Each task done resets its clock (last done);
        tasks not done keep theirs and are recorded as not done in the room log."""
        project = self._require_project()
        if project["state"] != ACTIVE:
            raise HouseholdError("The room project hasn't started")
        by_id = {t["id"]: t for t in self.room_tasks}
        done, not_done = [], []
        for tid in project["task_ids"]:
            task = by_id.get(tid)
            if task is None:
                continue
            tick = project["ticks"].get(tid)
            if tick:
                task["last_done"] = tick["at"]
                task["last_done_by"] = tick.get("by")
                task["times_done"] = task.get("times_done", 0) + 1
                done.append({"name": task["name"], "by": tick.get("by")})
            else:
                not_done.append(task["name"])
        record = {
            "id": project["id"],
            "area_id": project["area_id"],
            "started": project.get("started"),
            "finished": self._ts(),
            "finished_by": by or None,
            "done": done,
            "not_done": not_done,
        }
        self.data["room_history"][project["area_id"]] = record["finished"]
        log = self.data["room_log"]
        log.append(record)
        del log[:-MAX_ROOM_LOG]
        self.data["project"] = None
        self._fire(EVENT_ROOM_FINISHED, {**record, "done": [d["name"] for d in done]})
        return record

    def next_room(self, area_ids: list[str]) -> str | None:
        """BR-ROOM-07: the room whose project was finished longest ago (never first),
        in the given order for ties. The current room comes last."""
        if not area_ids:
            return None
        current = self.project["area_id"] if self.project else None
        history = self.data["room_history"]
        order = {a: i for i, a in enumerate(area_ids)}
        candidates = [a for a in area_ids if a != current] or list(area_ids)
        return min(candidates, key=lambda a: (history.get(a) or "", order[a]))

    def _days_since(self, ts: str | None) -> int | None:
        when = parse_ts(ts)
        return (self._today() - self._local_date(when)).days if when else None

    def describe_room_task(self, task: dict[str, Any]) -> dict[str, Any]:
        return {**task, "days_since_done": self._days_since(task.get("last_done"))}

    def room_lists(self) -> dict[str, list[dict[str, Any]]]:
        """Each room's tasks, the longest since done first (never done at the top)."""
        out: dict[str, list[dict[str, Any]]] = {}
        for task in self.room_tasks:
            out.setdefault(task["area_id"], []).append(self.describe_room_task(task))
        for tasks in out.values():
            tasks.sort(key=lambda t: (t["last_done"] or "", norm(t["name"])))
        return out

    def describe_project(self) -> dict[str, Any] | None:
        project = self.project
        if project is None:
            return None
        by_id = {t["id"]: t for t in self.room_tasks}
        tasks = []
        for tid in project["task_ids"]:
            task = by_id.get(tid)
            if task is None:
                continue
            tick = project["ticks"].get(tid)
            tasks.append({**self.describe_room_task(task), "done": bool(tick),
                          "done_by": tick.get("by") if tick else None})
        return {
            "id": project["id"],
            "area_id": project["area_id"],
            "state": project["state"],
            "created": project["created"],
            "started": project["started"],
            "days_since_start": self._days_since(project["started"]),
            "tasks": tasks,
            "done_count": sum(1 for t in tasks if t["done"]),
            "total": len(tasks),
        }

    # ============================================================= snapshot

    def snapshot(self) -> dict[str, Any]:
        jobs = [self.describe_job(j) for j in sorted(self.jobs, key=self.job_rank)]
        return {
            "jobs": jobs,
            "project": self.describe_project(),
            "room_history": dict(self.data["room_history"]),
            "room_lists": self.room_lists(),
            "room_log": list(reversed(self.data["room_log"][-20:])),  # newest first
        }
