"""Pure household-jobs model: no Home Assistant imports, so it's easy to test.

Two things live here:

- **Jobs** (BR-JOB): regular household jobs, each due a number of days after it
  was last done. Doing one late restarts its clock from then, so nothing piles up.
- **The room project** (BR-ROOM): one room at a time gets a short list of
  superficial jobs (sort a cupboard, wipe the skirting boards). The list is
  chosen while *planning*, then locked once started: no new tasks until the room
  is finished or skipped. Then the next room comes up.

Rooms are Home Assistant areas, passed in by id.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
import uuid

MAX_EVERY_DAYS = 3650
MAX_JOBS = 200
MAX_TASKS = 30
MAX_ROOM_LOG = 50  # finished room projects kept (BR-ROOM-07)
DEFAULT_PROJECT_DAYS = 14

# Job status (BR-JOB-03)
DUE = "due"
SOON = "soon"
DONE = "done"
STATUSES = [DUE, SOON, DONE]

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


def soon_days(every_days: int) -> int:
    """How many days before it's due a job shows as 'due soon': about a sixth of its
    interval, at least a day and at most a week."""
    return max(1, min(7, round(every_days / 6)))


def default_data() -> dict[str, Any]:
    return {"jobs": [], "project": None, "room_history": {}, "room_backlog": {}, "room_log": []}


def normalise(data: dict[str, Any]) -> dict[str, Any]:
    """Fill fields added in later versions so older stored data keeps working."""
    for key, value in default_data().items():
        data.setdefault(key, value)
    for job in data["jobs"]:
        job.setdefault("owner", None)
        job.setdefault("last_done_by", None)
    return data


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

    def add_job(
        self,
        name: str,
        every_days: int,
        area_id: str | None = None,
        owner: str | None = None,
        last_done: datetime | None = None,
    ) -> dict[str, Any]:
        """BR-JOB-01: a named job, repeating every N days, optionally in a room and owned."""
        name = clean(name)
        if not name:
            raise HouseholdError("Give the job a name")
        if self.find_job(name):
            raise HouseholdError(f"There's already a job called '{name}'")
        if len(self.jobs) >= MAX_JOBS:
            raise HouseholdError(f"There can be up to {MAX_JOBS} jobs")
        job = {
            "id": _new_id(),
            "name": name,
            "every_days": self._every(every_days),
            "area_id": area_id or None,
            "owner": owner or None,
            "created": self._ts(),
            # Never done: due straight away (BR-JOB-02).
            "last_done": last_done.isoformat() if last_done else None,
            "last_done_by": None,
        }
        self.jobs.append(job)
        return job

    def update_job(self, ref: str, **changes: Any) -> dict[str, Any]:
        job = self.require_job(ref)
        if "name" in changes and changes["name"] is not None:
            name = clean(changes["name"])
            other = self.find_job(name)
            if not name:
                raise HouseholdError("Give the job a name")
            if other is not None and other is not job:
                raise HouseholdError(f"There's already a job called '{name}'")
            job["name"] = name
        if changes.get("every_days") is not None:
            job["every_days"] = self._every(changes["every_days"])
        for key in ("area_id", "owner"):
            if key in changes:
                job[key] = changes[key] or None
        return job

    def remove_job(self, ref: str) -> dict[str, Any]:
        job = self.require_job(ref)
        self.data["jobs"] = [j for j in self.jobs if j is not job]
        return job

    def complete_job(self, ref: str, by: str | None = None) -> dict[str, Any]:
        """BR-JOB-02: mark a job done now; its next due date counts from today."""
        job = self.require_job(ref)
        job["last_done"] = self._ts()
        job["last_done_by"] = by or None
        self._fire(EVENT_JOB_DONE, {"job_id": job["id"], "name": job["name"], "by": by,
                                    "area_id": job.get("area_id")})
        return job

    def next_due(self, job: dict[str, Any]) -> date:
        done = parse_ts(job.get("last_done"))
        if done is None:
            return self._today()
        return self._local_date(done) + timedelta(days=job["every_days"])

    def _local_date(self, ts: datetime) -> date:
        # The clock's "today" is local; convert a stored UTC time the same way.
        now = self._now()
        return ts.astimezone(now.tzinfo).date() if now.tzinfo else ts.date()

    def status(self, job: dict[str, Any]) -> str:
        """BR-JOB-03: due (today or overdue), soon, or done (nothing to do yet)."""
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
            "next_due": nxt.isoformat(),
            "days_until_due": (nxt - self._today()).days,
            "status": self.status(job),
        }

    # ========================================================= room project

    @property
    def project(self) -> dict[str, Any] | None:
        return self.data["project"]

    def _require_project(self) -> dict[str, Any]:
        if self.project is None:
            raise HouseholdError("There's no room project. Pick a room first")
        return self.project

    def set_room(self, area_id: str) -> dict[str, Any]:
        """BR-ROOM-02: plan a project for a room. Any unfinished project is put aside
        for its room's next turn (its unfinished tasks are kept, BR-ROOM-05)."""
        if not area_id:
            raise HouseholdError("Pick a room")
        if self.project and self.project["area_id"] == area_id:
            return self.project
        self._put_aside()
        backlog = self.data["room_backlog"].pop(area_id, [])
        self.data["project"] = {
            "area_id": area_id,
            "state": PLANNING,
            "created": self._ts(),
            "started": None,
            "deadline": None,
            "tasks": [{"id": _new_id(), "name": n, "done": False, "done_by": None} for n in backlog],
        }
        return self.project

    def _put_aside(self) -> None:
        project = self.project
        if project is None:
            return
        left = [t["name"] for t in project["tasks"] if not t["done"]]
        if left:
            self.data["room_backlog"][project["area_id"]] = left
        self.data["project"] = None

    def add_task(self, name: str) -> dict[str, Any]:
        """BR-ROOM-03: tasks can be added only while planning; once started, the list is locked."""
        project = self._require_project()
        if project["state"] != PLANNING:
            raise HouseholdError(
                "This room's list is locked until it's finished. Finish or skip the room to add more"
            )
        name = clean(name)
        if not name:
            raise HouseholdError("Give the task a name")
        if any(norm(t["name"]) == norm(name) for t in project["tasks"]):
            raise HouseholdError(f"'{name}' is already on this room's list")
        if len(project["tasks"]) >= MAX_TASKS:
            raise HouseholdError(f"A room project can have up to {MAX_TASKS} tasks")
        task = {"id": _new_id(), "name": name, "done": False, "done_by": None}
        project["tasks"].append(task)
        return task

    def _require_task(self, ref: str) -> dict[str, Any]:
        project = self._require_project()
        for task in project["tasks"]:
            if task["id"] == ref or norm(task["name"]) == norm(ref):
                return task
        raise HouseholdError(f"'{clean(ref)}' isn't on this room's list")

    def remove_task(self, ref: str) -> None:
        """BR-ROOM-08: a task can be taken off the list at any time; only adding is locked."""
        project = self._require_project()
        task = self._require_task(ref)
        project["tasks"] = [t for t in project["tasks"] if t is not task]

    def rename_task(self, ref: str, name: str) -> dict[str, Any]:
        """BR-ROOM-08: a task can be reworded at any time."""
        project = self._require_project()
        task = self._require_task(ref)
        name = clean(name)
        if not name:
            raise HouseholdError("Give the task a name")
        if any(t is not task and norm(t["name"]) == norm(name) for t in project["tasks"]):
            raise HouseholdError(f"'{name}' is already on this room's list")
        task["name"] = name
        return task

    def start_project(self, days: int = DEFAULT_PROJECT_DAYS) -> dict[str, Any]:
        """BR-ROOM-03: lock the list and set a deadline."""
        project = self._require_project()
        if project["state"] == ACTIVE:
            return project
        if not project["tasks"]:
            raise HouseholdError("Add some tasks for this room first")
        if not 1 <= int(days) <= 90:
            raise HouseholdError("A room project can run for 1 to 90 days")
        project["state"] = ACTIVE
        project["started"] = self._ts()
        project["deadline"] = (self._today() + timedelta(days=int(days))).isoformat()
        return project

    def set_task_done(self, ref: str, done: bool, by: str | None = None) -> dict[str, Any]:
        """Tick (or untick) a task. Ticking the last one doesn't move on by itself: the
        room is finished only when someone confirms it (BR-ROOM-04)."""
        self._require_project()
        task = self._require_task(ref)
        task["done"] = bool(done)
        task["done_by"] = (by or None) if done else None
        return task

    def finish_project(self, by: str | None = None) -> dict[str, Any]:
        """BR-ROOM-04/07: close the room. Tasks not ticked are recorded as not done, kept
        in the room log, and come back on the room's next turn (BR-ROOM-05)."""
        project = self._require_project()
        record = {
            "id": _new_id(),
            "area_id": project["area_id"],
            "started": project.get("started"),
            "deadline": project.get("deadline"),
            "finished": self._ts(),
            "finished_by": by or None,
            "done": [{"name": t["name"], "by": t.get("done_by")} for t in project["tasks"] if t["done"]],
            "not_done": [t["name"] for t in project["tasks"] if not t["done"]],
        }
        self.data["room_history"][project["area_id"]] = record["finished"]
        log = self.data["room_log"]
        log.append(record)
        del log[:-MAX_ROOM_LOG]
        self._put_aside()
        self._fire(EVENT_ROOM_FINISHED, {**record, "done": [d["name"] for d in record["done"]]})
        return record

    def next_room(self, area_ids: list[str]) -> str | None:
        """BR-ROOM-06: the room whose project was finished longest ago (never first),
        in the given order for ties. The current room comes last."""
        if not area_ids:
            return None
        current = self.project["area_id"] if self.project else None
        history = self.data["room_history"]
        order = {a: i for i, a in enumerate(area_ids)}
        candidates = [a for a in area_ids if a != current] or list(area_ids)
        return min(candidates, key=lambda a: (history.get(a) or "", order[a]))

    def describe_project(self) -> dict[str, Any] | None:
        project = self.project
        if project is None:
            return None
        deadline = date.fromisoformat(project["deadline"]) if project.get("deadline") else None
        return {
            **project,
            "done_count": sum(1 for t in project["tasks"] if t["done"]),
            "total": len(project["tasks"]),
            "days_left": (deadline - self._today()).days if deadline else None,
        }

    # ============================================================= snapshot

    def snapshot(self) -> dict[str, Any]:
        jobs = sorted((self.describe_job(j) for j in self.jobs), key=lambda j: (j["next_due"], norm(j["name"])))
        return {
            "jobs": jobs,
            "project": self.describe_project(),
            "room_history": dict(self.data["room_history"]),
            "room_backlog": {k: list(v) for k, v in self.data["room_backlog"].items()},
            "room_log": list(reversed(self.data["room_log"][-20:])),  # newest first
        }
