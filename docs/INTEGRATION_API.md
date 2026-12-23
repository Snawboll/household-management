# Household Management integration API, version 1

What other integrations, automations and cards may rely on. Anything not listed here is
internal and may change in any release. Removing or renaming something listed, or changing
what it means, raises the version to 2 and is called out in the release notes. Adding
something new keeps version 1. `tests/test_integration_api.py` reads this file and fails if
anything listed in a table below has gone (BR-API-06).

The dashboard card's own API (`<household-job-tile>`, `openJob`) is in [CARD_API.md](CARD_API.md).

## Finding the entities

Find them in the entity registry by **platform `household_management`** and by the entity's
domain, never by entity id: entity ids are made from names and people rename them. Each
entity's unique id says what it is:

| Entity | Unique id | One per |
|---|---|---|
| `sensor` job | `<entry_id>_job_<job_id>_status` | job |
| `button` done | `<entry_id>_job_<job_id>_done` | job |
| `sensor` sessions | `<entry_id>_sessions` | integration |
| `sensor` session | `<entry_id>_session_<session_id>` | open session |
| `todo` session list | `<entry_id>_session_<session_id>_list` | open session |

## Job sensor

State: one of `due`, `soon`, `done`, `needed`, `idle`, `in_progress`.

| Attribute | Meaning |
|---|---|
| `job_id` | The job's id. Stable for the job's life; every action takes it as `job`. |
| `kind` | `recurring`, `adhoc` or `once`. |
| `next_due` | Next due date (`YYYY-MM-DD`), or null. |
| `days_until_due` | Days from today to `next_due` (negative when late), or null. |
| `overdue` | True once late by a quarter of the interval (BR-DUE-07). |
| `every_days` | Repeat interval in days (recurring), else null. |
| `estimate_minutes` | Time estimate, or null. |
| `raised` | When an ad hoc or once-off job was raised, or null. |
| `routine` | True if it has the Routine label. |
| `labels` | Its label ids. |
| `session` | Name of the open session it's in, or null. |
| `owner` | Person entity who usually does it, or null. |
| `assignee` | Person entity doing it next time, or null. |
| `room` | Area name, or null. |
| `action` | Short action word ("CLEAN"), or null. |
| `object` | Short object name ("Oven"), or null. |
| `stages` | Stage names, in order (empty when it has none). |
| `stage_name` | Current stage's name, or null. |
| `stage_number` | Current stage, from 1, or null. |
| `stage_count` | How many stages (0 when none). |
| `timer_started` | When a running timer started, or null. |
| `last_done` | When it was last done, or null. |
| `last_done_by` | Person entity who last did it, or null. |
| `due_override` | A due date set by hand, or null. |

Present only while their feature switch is on (they're absent, not null, when it's off):

| Attribute | Switch |
|---|---|
| `schedule_rule`, `schedule_text` | Fixed schedules |
| `active_months`, `in_season`, `season_starts` | Seasons |

## Session sensors

The sessions sensor's state is how many sessions are open; its `sessions` attribute lists
them as `{id, name, started}`. Each open session's sensor has state `active` and:

| Attribute | Meaning |
|---|---|
| `session_id` | The session's id. |
| `sticky` | True for a room session that stays open. |
| `room` | Area name for a room session, or null. |
| `started` | When it started. |
| `done` | Jobs ticked in it. |
| `total` | Jobs in it. |
| `planned_minutes` | Sum of its jobs' estimates. |
| `available_minutes` | Time set aside, or null. |

## Actions

All in the `household_management` domain. `job` takes a job id or name. Most return a
response with the job as the sensor describes it. Fields are as in Developer tools.

| Action | Does |
|---|---|
| `add_job` | Add a job. |
| `update_job` | Change a job. |
| `remove_job` | Delete a job. |
| `complete_job` | Mark it done. |
| `complete_stage` | Tick the current (or a given) stage; the last completes the job. |
| `untick_stage` | Untick a stage. |
| `raise_job` | Mark an ad hoc job as needed. |
| `skip_job` | Skip this time. |
| `snooze_job` | Put it off by `days` (1–30). |
| `set_due_date` | Set (or clear) a due date. |
| `assign_job` | Set who does it next time. |
| `start_timer` | Start timing it. |
| `stop_timer` | Stop and record the time. |
| `cancel_timer` | Stop without recording. |
| `start_session` | Open a session. |
| `add_to_session` | Put jobs in a session. |
| `remove_from_session` | Take jobs out of a session. |
| `end_session` | Close a session. |

## Events

Fired as `household_management_<name>`. Each carries `entry_id`; each job event carries
`job_id`, `name` and `labels`, and `room` when the job has one.

| Event | When |
|---|---|
| `job_done` | A job was marked done. |
| `stage_done` | A stage was ticked. |
| `job_skipped` | A job was skipped. |
| `job_snoozed` | A job was snoozed. |
| `job_coming_due` | A job's heads-up day came (lead days before it's due). |
| `job_undone` | A Done was undone (Undo a Done switch). |
| `session_ended` | A session was closed. |
