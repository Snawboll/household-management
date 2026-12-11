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
MAX_MINUTES = 1440  # an estimate or a measured time: up to a day (BR-TIME-01, BR-JOB-06)
MAX_DURATIONS = 10  # measured times kept per job (BR-JOB-06)
MAX_SESSIONS = 10  # sessions open at once (BR-SES-01)
MAX_SESSION_LOG = 20  # ended sessions kept (BR-SES-08)
MAX_SESSION_NAME = 60
MIN_AVAILABLE, MAX_AVAILABLE = 15, 720  # a session's time available, in minutes (BR-SES-01)
SESSION_MAX_HOURS = 24  # a session open longer ends at the next midnight (BR-SES-09)
ONCE_KEEP_DAYS = 7  # a done once-off job is removed this many days later (BR-ONCE-03)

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
STATUSES = [DUE, SOON, DONE, NEEDED, IDLE]

# Room project state (BR-ROOM-01)
PLANNING = "planning"
ACTIVE = "active"

EVENT_JOB_DONE = "job_done"
EVENT_ROOM_FINISHED = "room_finished"
EVENT_SESSION_ENDED = "session_ended"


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


def soon_days(every_days: int) -> int:
    """How many days before it's due a job shows as 'due soon': about a sixth of its
    interval, at least a day and at most a week."""
    return max(1, min(7, round(every_days / 6)))


def default_data() -> dict[str, Any]:
    # sessions: open sessions by id (from 0.6.0; stored empty from 0.5.0). session_log: ended ones.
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
    ) -> dict[str, Any]:
        """BR-JOB-01: a named job, optionally in a room and owned. A recurring job repeats
        every N days; an ad hoc one has no interval and starts raised unless told not to
        (BR-ADHOC-01, BR-ADHOC-03); a once-off one is needed from now (BR-ONCE-01).
        Any job can have an estimate (BR-TIME-01)."""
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
        for key in ("area_id", "owner"):
            if key in changes:
                new[key] = changes[key] or None
        if changes.get("note") is not None:
            new["note"] = clean_note(changes["note"])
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
        undo = {k: job.get(k) for k in ("last_done", "last_done_by", "raised")}
        now = self._ts()
        job["last_done"] = now
        job["last_done_by"] = by or None
        if job["kind"] == ADHOC:
            job["raised"] = None
        if minutes is not None:
            job["durations"].append({"at": now, "minutes": minutes, "by": by or None})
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

    def raise_job(self, ref: str) -> dict[str, Any]:
        """BR-ADHOC-02: an ad hoc job needs doing: it's needed, raised now. Raising it
        again moves raised to now (raised is when it was last raised)."""
        job = self.require_job(ref)
        if job["kind"] != ADHOC:
            raise HouseholdError(f"'{job['name']}' is {_KIND_TEXT[job['kind']]}. Only ad hoc jobs can be raised")
        job["raised"] = self._ts()
        return job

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
        if job.get("kind", RECURRING) != RECURRING:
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
        An ad hoc job is needed (raised) or idle. A once-off job is needed until it's
        done after it was added (BR-ONCE-02)."""
        if job.get("kind") == ADHOC:
            return NEEDED if job.get("raised") else IDLE
        if job.get("kind") == ONCE:
            done, raised = parse_ts(job.get("last_done")), parse_ts(job.get("raised"))
            return DONE if done and (raised is None or done >= raised) else NEEDED
        days = (self.next_due(job) - self._today()).days
        if days <= 0:
            return DUE
        if days <= soon_days(job["every_days"]):
            return SOON
        return DONE

    def describe_job(self, job: dict[str, Any]) -> dict[str, Any]:
        nxt = self.next_due(job)
        session = self.session_of_job(job["id"])
        return {
            **job,
            "next_due": nxt.isoformat() if nxt else None,
            "days_until_due": (nxt - self._today()).days if nxt else None,
            "status": self.status(job),
            "raised_days": self._days_since(job.get("raised")),
            "session_id": session["id"] if session else None,
            "session": session["name"] if session else None,
        }

    def job_rank(self, job: dict[str, Any]) -> tuple:
        """BR-JOB-05: the order within a room: due, then needed ad hoc and once-off
        (oldest first), then soon, then the rest by next due date, then idle ad hoc,
        then done once-off jobs."""
        status = self.status(job)
        name = norm(job["name"])
        if status == NEEDED:
            return (1, job.get("raised") or "", name)
        if status == IDLE:
            return (4, "", name)
        if job.get("kind") == ONCE:  # done
            return (5, "", name)
        due = self.next_due(job).isoformat()
        return ({DUE: 0, SOON: 2}.get(status, 3), due, name)

    def pick_rank(self, job: dict[str, Any]) -> tuple:
        """BR-SES-02: the order to pick from for a session: due, needed, soon, idle,
        then recurring jobs that aren't due yet (soonest first)."""
        status = self.status(job)
        name = norm(job["name"])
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
        jobs: list[str] | str | None = None, by: str | None = None,
    ) -> dict[str, Any]:
        """BR-SES-01: open a session, optionally with the time available and some jobs."""
        if len(self.sessions) >= MAX_SESSIONS:
            raise HouseholdError(f"There can be up to {MAX_SESSIONS} sessions open. End one first")
        name = self._session_name(name) if clean(name) else self._default_session_name()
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
        """BR-SES-03: put jobs in a session. A job already in it stays where it is."""
        session = self.require_session(ref)
        for job in self._jobs_for_session(jobs, session):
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
            for key in ("last_done", "last_done_by", "raised"):
                job[key] = undo.get(key)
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
        }
        del self.sessions[session["id"]]
        log = self.data["session_log"]
        log.append(record)
        del log[:-MAX_SESSION_LOG]
        self._fire(EVENT_SESSION_ENDED, {"session_id": record["id"], "name": record["name"],
                                          "available_minutes": record["available_minutes"],
                                          "done": done, "not_done": not_done})
        return record

    def end_stale_sessions(self) -> list[dict[str, Any]]:
        """BR-SES-09: run at midnight: a session open more than a day ends."""
        now = self._now()
        stale = [s for s in self.open_sessions()
                 if (started := parse_ts(s.get("started"))) is None
                 or now - started > timedelta(hours=SESSION_MAX_HOURS)]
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
            "jobs": jobs,
            "done": sum(1 for j in jobs if j["done"]),
            "total": len(jobs),
            "planned_minutes": planned,
            "unknown_count": sum(1 for j in jobs if not j.get("estimate_minutes")),
            "done_minutes": done_minutes,
            "remaining_minutes": available - planned if available is not None else None,
        }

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
            "sessions": [self.describe_session(s) for s in self.open_sessions()],
            "session_log": list(reversed(self.data["session_log"])),  # newest first
        }
