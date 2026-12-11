# Household Management

A Home Assistant integration for keeping a house ticking over, built around two ideas:

- **Jobs.** A *recurring* job repeats every so many days, counted from when it was *last done*.
  Doing one late restarts its clock, so missed days never pile up into a wall of overdue jobs.
  An *ad hoc* job has no schedule: raise it when it needs doing, and it goes quiet once done.
  A *once-off* job is needed until it's done, then disappears a week later.
  Any job can have an estimate, and `complete_job` can record how long it took.
- **Sessions.** A named list of jobs to get through in one go ("Saturday morning"), with the time
  you have. Tick jobs off as you go (they're done for real); end the session and whatever's left
  goes back on the list as it was.
- **Rooms.** Each room has its own list of tidy-up and organising tasks, which you can add to any
  time (like a shopping catalogue). A **room project** picks some of them to do this round (like a
  shop). Once started it's fixed: tick things off, then confirm to finish. Each task done gets its
  "last done" clock reset, anything not done is recorded under **Past rooms**, and the room done
  longest ago comes up next.

Jobs and room tasks can each have a **note** (which product, where things go).

Rooms are your Home Assistant **areas**.

## What you get

| Entity | What it is |
|---|---|
| A device per job, in its room's area | Move the device to another area to move the job |
| `sensor.<job>` | `due`, `soon` or `done` (recurring), `needed` or `idle` (ad hoc), `needed` or `done` (once-off), with `kind`, `next_due`, `days_until_due`, `every_days` (these three null unless recurring), `estimate_minutes`, `raised`, `session`, `last_done`, `last_done_by`, `owner`, `room`, `note` |
| `button.<job>_done` | Marks the job done now, recording who pressed it |
| `sensor.<name>_room_project` | `none`, `planning` or `active`, with the room, when it started and progress |
| `select.<name>_room_project_room` | Which room the project is in |
| `todo.<name>_room_project` | The project's tasks. While planning, adding picks a new task; once started, anything added waits for next time |
| `sensor.household_sessions` | How many sessions are open |
| `sensor.household_session_<name>` | One open session: `active`, with planned, done and remaining minutes. Goes when the session ends |
| `todo.household_session_<name>` | The session's jobs: tick to mark done, add a job by name, delete to take it out |

Events: `household_management_job_done`, `household_management_room_finished`, `household_management_session_ended`.

Actions: `add_job`, `update_job`, `remove_job`, `complete_job`, `raise_job`, `start_session`, `rename_session`,
`add_to_session`, `remove_from_session`, `set_session_job`, `end_session`, `set_room`, `add_room_task`,
`remove_room_task`, `rename_room_task`, `select_room_task`, `set_room_task`, `start_room_project`, `finish_room_project`.
See *Developer tools → Actions* for their fields.

## The card

The integration serves and registers its own dashboard card. Add it with:

```yaml
type: custom:household-management-card
show: regular   # or: session, rooms. Leave out for all of them.
owner: person.kelsie   # optional: just this person's jobs
include_unowned: true  # optional, with owner: plus jobs nobody owns
```

It shows the jobs grouped by room (or, with the toggle, **Due now**, **Coming up** and **Later**),
open sessions and the room project, with one-tap ticks, a **Raise** button on idle ad hoc jobs, and
a **＋ Job** form. `show: session` has **＋ Session**: name it, say how long you've got, and pick
jobs room by room, with a hint for which fit.

## Install

Add this repository to HACS / the Marketplace as a custom **integration** repository, install
it, restart Home Assistant, then add **Household Management** under
*Settings → Devices & services*.

## Development

```sh
pip install -r requirements_test.txt
pytest -q
```

The card's end-to-end test needs Node and Playwright and is skipped without them.
