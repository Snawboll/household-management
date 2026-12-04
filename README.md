# Household Management

A Home Assistant integration for keeping a house ticking over, built around two ideas:

- **Regular jobs.** Each job repeats every so many days, counted from when it was *last done*.
  Doing one late restarts its clock, so missed days never pile up into a wall of overdue jobs.
- **A room project.** One room at a time: choose a short list of tidy-up and organising jobs,
  start it (no new jobs until it's done, though you can reword or remove them), tick them off, then
  confirm to move on to the room that was done longest ago. Anything not done is recorded under
  **Past rooms** and comes back on that room's next turn.

Rooms are your Home Assistant **areas**.

## What you get

| Entity | What it is |
|---|---|
| A device per job, in its room's area | Move the device to another area to move the job |
| `sensor.<job>` | `due`, `soon` or `done`, with `next_due`, `days_until_due`, `every_days`, `last_done`, `last_done_by`, `owner`, `room` |
| `button.<job>_done` | Marks the job done now, recording who pressed it |
| `sensor.<name>_room_project` | `none`, `planning` or `active`, with the room, deadline and progress |
| `select.<name>_room_project_room` | Which room the project is in |
| `todo.<name>_room_project` | The room's tasks. Adding works only while planning |

Events: `household_management_job_done`, `household_management_room_finished`.

Actions: `add_job`, `update_job`, `remove_job`, `complete_job`, `set_room`, `add_room_task`,
`remove_room_task`, `rename_room_task`, `set_room_task`, `start_room_project`, `finish_room_project`.
See *Developer tools → Actions* for their fields.

## The card

The integration serves and registers its own dashboard card. Add it with:

```yaml
type: custom:household-management-card
```

It shows **Due now**, **Coming up** (the next 7 days), **Later** (collapsed) and the room project,
with one-tap ticks and a **＋ Job** form.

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
