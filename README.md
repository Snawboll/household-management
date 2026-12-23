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
  A **sticky** session belongs to a room and stays open until you end it: a place to collect that
  room's jobs (a bedroom makeover, say). Type a new task into it and it becomes a once-off job there.
- **Stages and materials.** A job can have ordered stages (Fill, Put on, Empty): the Done button ticks
  the current stage, and the last one completes the job. Once started, a job is *in progress* rather
  than overdue, and its next due date counts from when it started. Tap the stage on the card for a
  checklist: tick ahead, or untick to step back (even just after the last stage finished it). A stage
  can wait on the one before, e.g. "Oil +1d". A job can also list the materials it needs.
- **Skip and snooze.** Skip moves a recurring job's due date one interval on without recording it as
  done; snooze pushes this due date out a few days (3 by default).
- **Hooks for automations.** The integration never calls other integrations. Instead it fires events,
  each carrying the job's Home Assistant **labels**, so an automation can match on a label rather than
  a job: for example, add a job's materials to a shopping list when it's coming due, or complete a job
  when a matching payment shows up. A recurring job with a lead time fires
  `household_management_job_coming_due` once, that many days before it's due.

Jobs can each have a **note** (which product, where things go).

Rooms are your Home Assistant **areas**.

## What you get

| Entity | What it is |
|---|---|
| A device per job, in its room's area | Move the device to another area to move the job |
| `sensor.<job>` | `due`, `soon` or `done` (recurring), `needed` or `idle` (ad hoc), `needed` or `done` (once-off), or `in_progress` once a staged job is started, with `kind`, `next_due`, `days_until_due`, `every_days` (these three null unless recurring), `overdue`, `routine`, `action`, `object`, `estimate_minutes`, `raised`, `session`, `last_done`, `last_done_by`, `owner`, `room`, `note`, `labels`, `lead_days`, `due_override`, `materials`, `stages`, `stage_name`, `stage_number`, `stage_count`, `stage_waits`, `stage_ready_at`, `round_started`, `timer_started`, `timer_by`, `measured_minutes` |
| `button.<job>_done` | Marks the job done now (or, with stages, ticks the current stage), recording who pressed it |
| `sensor.household_sessions` | How many sessions are open |
| `sensor.household_session_<name>` | One open session: `active`, with planned, done and remaining minutes, `sticky` and `room`. Goes when the session ends |
| `todo.household_session_<name>` | The session's jobs: tick to mark done, add a job by name (in a sticky session, a new name makes a once-off job), delete to take it out |

Events (all start `household_management_`): `job_done`, `job_undone`, `stage_done`, `job_coming_due`, `job_skipped`,
`job_snoozed` and `session_ended`. Every event about a job carries its `job_id`, `name`, `room` and `labels`.

Actions: `add_job`, `update_job` (both take `labels`, `materials`, `stages`, `lead_days`, `action` and
`object`), `remove_job`, `complete_job`, `complete_stage` (optionally up to a given `stage`), `untick_stage`,
`hold_stage` / `release_stage` (hold a stage while an appliance runs, with a reason and when it should be
ready), `set_stages`, `raise_job`, `fresh_start`,
`start_timer`, `stop_timer` (`complete` to mark it done too), `cancel_timer`,
`skip_job`, `snooze_job`, `set_due_date` (a date on any job until it's next done), `assign_job` (who's doing it
next time), `start_session`
(`sticky` and `room` for a room's session), `rename_session`, `add_to_session`, `remove_from_session`,
`set_session_job`, `end_session`, `add_feedback`, `undo_done`. `complete_job`, `complete_stage`, `set_stages`, `raise_job`, `skip_job`,
`snooze_job`, `set_due_date` and `assign_job` take `label` in place of `job`, and then act on every job with that label.
See *Developer tools → Actions* for their fields.

For example, a dishwasher job with stages Fill, Put on, Empty can follow the machine: when it starts,
`complete_stage` with `stage: Put on` and `hold_stage` with `reason: Dishwasher running` and `until` its finish
time; when it finishes, `release_stage`, and the job shows Empty as ready.

### Optional features

*Configure* on the integration has a switch for each optional feature, all off to start with, and the
to-do list feedback goes to (`todo.jobs_feedback` unless changed). While a feature is on, the card's
**Feedback** button adds a dated note to that feature's item in the list. A feature either becomes a
normal part of the integration or is dropped once it has been tried. Now:

- **Undo a Done**: `undo_done` (job or label) puts a job back as it was before it was last marked done, for
  24 hours; the card offers Undo on its message and on the job's details.
- **Fixed schedules**: `schedule_rule` on a recurring job (weekly on some days, every 1 to 4 weeks; monthly on a date
  or on the nth weekday), in place of every so many days.
- **Seasons**: `active_months` on a recurring job; out of season it rests until its season starts.

## The card

The integration serves and registers its own dashboard card. Add it with:

```yaml
type: custom:household-management-card
show: regular   # or: session, rooms, suggest. Leave out for jobs and sessions.
owner: person.alex   # optional: just this person's jobs
include_unowned: true  # optional, with owner: plus jobs nobody owns
```

It shows the jobs as compact tiles (a coloured status edge, "CLEAN" over "Oven", one status line and a
tick), grouped by room or by due date (**Due now**, **Coming up**, **Later**), and any open sessions.

- A **search box** at the top narrows the list as you type.
- **Label pills** next to the **Filter** button show one label's jobs in a tap.
- A job's details can set a **due date**, who's doing it **next time**, and add it to a session;
  a session's **Add from the list** lets you tap ＋ on jobs as you browse.
- The **Filter** panel has **Show** (all jobs; all, but routines only when due, the default; or only
  what's to do), **Person**, **Room** and **Kind**, plus **Clear all** and **Collapse all**. It's
  remembered per browser.
- A job is a **routine** when it has the Home Assistant label **Routine**. Routines come first in each
  room; staged jobs that aren't routines are **Projects**, at the bottom.

It's display-first: tapping a job shows its details, with **Mark done**, a **timer**, and **Skip this
time** and **Snooze** for recurring jobs; **Edit** there opens the editor, so a stray tap can't change a
job's settings. A timed job records how long it took, and after 3 timed runs shows its measured time.
New jobs start spread out over their first interval rather than all due at once (**Spread them out**
does the same for older never-done jobs), and a job only turns red once it's late by a quarter of its
interval. Tap a section header to fold it away. `show: session` has **＋ Session**: name it, say how
long you've got, and pick jobs room by room, with a hint for which fit, or stick it to a room.
`show: rooms` shows just the sticky room sessions. `show: suggest` is one row for a hub: the next job to do (what's in an open session first,
then the most overdue), with ↻ for another, ▶ to start its timer and ✓ for done.

The full behaviour is in [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

### Using it from other cards and integrations

Other integrations can rely on what [docs/INTEGRATION_API.md](docs/INTEGRATION_API.md) lists: the entities, their
attributes, the actions and the events. Other cards can draw a job with `<household-job-tile>` and open its details with
`openJob`, as [docs/CARD_API.md](docs/CARD_API.md) describes. Both are versioned; anything else may change.

### Upgrading from 0.6 or earlier

0.9.0 drops room projects. Each room task becomes an idle ad hoc job in its room, and a room project
becomes that room's sticky session (picked tasks go into it, ticked ones as done). The three room project
entities are removed, and a repair notice lists them and any automations or scripts that used them. The
old data is kept in storage under `legacy_rooms`. Take a backup first, so you can go
back: older versions don't know about stages, skips or sticky sessions.

0.10.0 adds an `in_progress` state and three fields per job (storage minor version 4). 0.9.x can still
read the data: it ignores the new fields, so a started job shows as due again and stage waits are lost
if a job is saved. Take a backup before upgrading anyway.

## Install

Add this repository to HACS / the Marketplace as a custom **integration** repository, install
it, restart Home Assistant, then add **Household Management** under
*Settings → Devices & services*.

## Development

```sh
pip install -r requirements_test.txt
pytest -q
```

The card's browser tests (`tests/e2e/`) need Node and Playwright and are skipped without them.
`tests/test_traceability.py` checks every requirement in `docs/REQUIREMENTS.md` is named by a test.
