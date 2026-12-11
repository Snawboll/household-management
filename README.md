# Household Management

A Home Assistant integration for keeping a house ticking over, built around two ideas:

- **Jobs.** A *recurring* job repeats every so many days, counted from when it was *last done*.
  Doing one late restarts its clock, so missed days never pile up into a wall of overdue jobs.
  An *ad hoc* job has no schedule: raise it when it needs doing, and it goes quiet once done.
  Any job can have an estimate, and `complete_job` can record how long it took.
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
| `sensor.<job>` | `due`, `soon` or `done` (recurring), `needed` or `idle` (ad hoc), with `kind`, `next_due`, `days_until_due`, `every_days` (these three null for ad hoc), `estimate_minutes`, `raised`, `last_done`, `last_done_by`, `owner`, `room`, `note` |
| `button.<job>_done` | Marks the job done now, recording who pressed it |
| `sensor.<name>_room_project` | `none`, `planning` or `active`, with the room, when it started and progress |
| `select.<name>_room_project_room` | Which room the project is in |
| `todo.<name>_room_project` | The project's tasks. While planning, adding picks a new task; once started, anything added waits for next time |

Events: `household_management_job_done`, `household_management_room_finished`.

Actions: `add_job`, `update_job`, `remove_job`, `complete_job`, `raise_job`, `set_room`, `add_room_task`,
`remove_room_task`, `rename_room_task`, `select_room_task`, `set_room_task`, `start_room_project`, `finish_room_project`.
See *Developer tools → Actions* for their fields.

## The card

The integration serves and registers its own dashboard card. Add it with:

```yaml
type: custom:household-management-card
show: regular   # or: rooms. Leave out for both.
```

It shows the jobs grouped by room (or, with the toggle, **Due now**, **Coming up** and **Later**)
and the room project, with one-tap ticks, a **Raise** button on idle ad hoc jobs, and a **＋ Job**
form.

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
