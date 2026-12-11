# Household Management: requirements

**Status:** v0.6 (Dec 2026). v0.6: named session lists (step 2 of the Jobs system specification), once-off jobs, and the card's per-person filter. v0.5: ad hoc jobs, estimates and minutes taken, jobs grouped by room (step 1 of the Jobs system specification; named session lists, the timer and room projects per room follow in 0.6 to 0.8). Earlier: v0.2: finishing a room is confirmed, not-done tasks logged. v0.3: each room has a task list and a project picks from it; no deadline; the card can show jobs or rooms on their own. v0.4: notes on jobs and tasks; Start always says Start and explains when nothing is picked.

## Jobs (BR-JOB)
*(From 0.5 the IDs follow the Jobs system specification in the household wiki, Home Assistant › Jobs system specification, 0.5-draft.2.)*

| ID | Requirement |
|---|---|
| BR-JOB-01 | A job has a name (unique, case-insensitive, across both kinds), a kind (**recurring**, the default, **ad hoc** or **once-off**), and optionally a room (an HA area), an owner (an HA person), a note and an estimate. A recurring job repeats every N days (1–3650), which it must have; ad hoc and once-off jobs have no interval. |
| BR-JOB-02 | A recurring job is due N days after it was last done. One never done is due straight away. Marking a job done (button, card or action) records when and who, and restarts a recurring job's clock from today. Fires `household_management_job_done` with the job's id, name, room, who, `kind`, `minutes` (or null) and `session_id` (or null). |
| BR-JOB-03 | A recurring job's status is **due** (today or overdue), **soon** (within about a sixth of its interval: at least 1 day, at most 7), or **done**. It updates at local midnight. An ad hoc job's status is **needed** or **idle**; a once-off job's is **needed** or **done** (BR-ONCE-02). |
| BR-JOB-04 | Each job is a device whose area is the job's room. Changing the room in either place changes the other. Removing a job removes its device. Deleting an area moves its jobs to No room. |
| BR-JOB-05 | The list is grouped by room in area name order, with **No room** last. Within a room: due, then needed ad hoc jobs (oldest raised first), then soon, then the rest by next due date, then idle ad hoc jobs, then done once-off jobs. |
| BR-JOB-06 | Marking a job done can record minutes taken (`minutes`, 1–1440). Each adds `{at, minutes, by}` to the job's durations; the last 10 are kept. (From 0.7.0 the timer fills this in too.) |
| BR-JOB-07 | A job's kind can be changed. Recurring to ad hoc or once-off clears every_days (see BR-ONCE-04 for once-off). Ad hoc to recurring needs every_days, and the job is then due every_days after it was last done, or now if never done. A refused change changes nothing. |
| BR-JOB-08 | Jobs in a room keep running while that room has a project: a project never pauses or hides them. |

Each job has `sensor.<job>` (due, soon, done, needed or idle; attributes include kind, every_days, next_due, days_until_due, estimate_minutes, raised, last done, owner, room, note; every_days, next_due and days_until_due are null for ad hoc jobs) and `button.<job>_done`. From 0.6.0 the sensor also has `session` (the open session it's in, or null). Entity ids and unique ids are as in 0.4.0. Raising is on the card only for now; per-job raise buttons and timer switches are a later option (spec 6.1).

## Ad hoc jobs (BR-ADHOC)
| ID | Requirement |
|---|---|
| BR-ADHOC-01 | An ad hoc job lives in its room's list with no due date, no interval and no countdown. |
| BR-ADHOC-02 | It stays in the list after it's done. It can be **raised** (`raise_job`, ad hoc jobs only): status needed, raised set to now (raising again moves it to now). Marking it done clears raised and sets it idle. Done while not raised is allowed. |
| BR-ADHOC-03 | A new ad hoc job starts raised, unless added with `raised: false`. |
| BR-ADHOC-04 | A raised job shows how long ago it was raised ("Raised 12 days ago"). Nothing happens automatically however long it waits. |
| BR-ADHOC-05 | The owner field works as for recurring jobs. |

## Once-off jobs (BR-ONCE)
Not in the Jobs system specification (0.5-draft.2); added in 0.6.0 at Elijah's request. To be folded into the spec.

| ID | Requirement |
|---|---|
| BR-ONCE-01 | A **once-off** job (kind `once`; "once off", "once-off" and "one-off" are accepted) is something to do just once. It has no interval. `raised` is set to when it was added. |
| BR-ONCE-02 | It's **needed** from when it's added (it shows "Added N days ago") until it's done, then **done**. A done once-off job sorts last in its room, shows when it goes, and has no Done button on the card. `raise_job` stays ad hoc only. |
| BR-ONCE-03 | At local midnight, a once-off job done 7 or more days ago is removed (device and entities too), unless it's in an open session; then it goes at the first midnight after that session ends. |
| BR-ONCE-04 | Making a job once-off makes it needed from now (an ad hoc job that's raised keeps when it was raised). A done once-off job made ad hoc is idle. Made recurring, it needs every_days, as BR-JOB-07. |

Open question: should once-off jobs be able to have a "do by" date?

## Sessions (BR-SES)
Step 2 of the Jobs system specification (section 5.4).

| ID | Requirement |
|---|---|
| BR-SES-01 | A **session** is a named list of jobs to do in one go. It has a name (up to 60 characters, unique among open sessions, case-insensitive; default "Session Sat 12 Dec", then "… 2" and so on), when it started and who started it, the time available (15–720 minutes, or no limit), its jobs, and ticks. Up to 10 can be open at once, and a job can be in only one. Each open session has `sensor.household_session_<name>` (state `active`; attributes: started, started_by, available_minutes, planned_minutes, unknown_count, done_minutes, remaining_minutes, done, total) and `todo.household_session_<name>`; `sensor.household_sessions` counts the open sessions. Ending a session removes its entities from the registry, so the name can be used again. Renaming keeps the entity ids. |
| BR-SES-02 | Jobs are picked by room (area name order, No room last), and within a room: due, needed, soon, idle, then the rest. The picker shows each job's estimate ("?" if none), whether it fits the time left, and which other session it's in (it can't be picked then). Done once-off jobs aren't offered. |
| BR-SES-03 | Actions: `start_session` (name, available_minutes, jobs), `rename_session` (session, name and/or available_minutes), `add_to_session` (job or jobs, session), `remove_from_session` (job), `set_session_job` (job, done, minutes), `end_session` (session). Where `session` is left out it means the only open session; if several are open the action is refused and names them. |
| BR-SES-04 | Ticking a session's job marks it done (as `complete_job`, with minutes if given) and records the tick. Completing a job any other way while it's in an open session ticks it there too. |
| BR-SES-05 | Unticking puts the job back as it was before (last done, by whom, raised) and drops that time taken, unless the job has been done again since; then that stands and only the tick goes. |
| BR-SES-06 | Taking a job out of a session (or deleting it from the session's to-do list) leaves it done if it was ticked. Deleting a job takes it out of its session. |
| BR-SES-07 | **End session** (no confirmation) closes it. Jobs not ticked go back to the list unchanged. Fires `household_management_session_ended` with session_id, name, available_minutes, done (name, minutes, by) and not_done. |
| BR-SES-08 | The last 20 ended sessions are kept (name, started, ended, by whom, time available, done, not done). |
| BR-SES-09 | A session open more than 24 hours ends at the next local midnight. |
| BR-SES-10 | Totals: planned_minutes is the sum of the estimates known, unknown_count how many have none, done_minutes the time taken by the jobs ticked (their estimate where no time was given), remaining_minutes the time available less planned (null with no limit). |
| BR-SES-11 | The session's to-do list: ticking marks the job done, unticking undoes it (BR-SES-05), adding an item by a job's name puts that job in the session (a name that isn't a job is refused), deleting takes the job out. |

## Time (BR-TIME)
| ID | Requirement |
|---|---|
| BR-TIME-01 | Any job (not room tasks) can have an estimate: whole minutes, 1–1440, or none. It shows on the card (e.g. "~20 min", "~1 h 30 min"). BR-TIME-02 to 07 (the timer and measured time) come in 0.7.0. |

## Rooms (BR-ROOM)
*(v0.3 owner reframe: a room's task list is like the shopping catalogue, and a room project is like a shop.)*

| ID | Requirement |
|---|---|
| BR-ROOM-01 | Each room (an HA area) has its own list of tidy-up tasks, kept for good. Each task remembers when it was last done, by whom, and how many times. |
| BR-ROOM-02 | Tasks can be added to any room's list at any time, and reworded or deleted. A task in a project under way can be reworded but not deleted. Adding to the room of a project being planned picks the task too; adding to the room of a project under way saves it for the room's next turn. |
| BR-ROOM-03 | A room project is planned for one room at a time: pick which of the room's tasks to do this time. Tasks show when they were last done, longest ago first. A project being planned can be moved to another room. |
| BR-ROOM-04 | **Start** locks the project: no tasks can be picked, unpicked or removed, and it can't be swapped for another room until it's finished. There's no deadline; the card shows how long ago it started. |
| BR-ROOM-05 | Tasks are ticked off as they're done. A room is finished only when someone confirms it, and the card shows what's done, what isn't, and the next room first. Finishing resets the clock (last done) on each task done; tasks not done keep theirs. Fires `household_management_room_finished`. |
| BR-ROOM-06 | Tasks not ticked when a room is finished are recorded as **not done**. The last 50 finished projects are kept (room, dates, who finished it, done with who did each, not done) and shown under **Past rooms**. |
| BR-ROOM-07 | After a room is finished, the next room is planned: the one finished longest ago (never-done rooms first, in name order). |

## Notes (BR-NOTE)
| ID | Requirement |
|---|---|
| BR-NOTE-01 | Each job and each room task can have a note (up to 500 characters, line breaks kept), e.g. which product to use or where things go. Its first line shows under the name; the full note is in the edit sheet. A room project's to-do items show the note as their description. |

## Card (BR-UI)
| ID | Requirement |
|---|---|
| BR-UI-01 | One card, registered automatically. `show: regular` shows the jobs (add or edit a job); `show: rooms` shows the room project, the other rooms with their lists, and Past rooms. `show: session` shows the open sessions. The default shows all three (sessions only while one is open). `owner: person.x` shows only that person's jobs (`include_unowned: true` adds jobs nobody owns), titles the card "<Name>'s jobs" and presets a new job's owner. It must work on a phone in the HA companion app. |
| BR-UI-02 | While planning, the button always says **Start**. Pressed with nothing picked, it shows "No tasks selected" under it instead of starting. |
| BR-UI-04 | `show: session`: each open session is a panel with its jobs (tick, take out), done/total, how long ago it started, and planned time against the time available ("~1 h + 1 ? of 1 h 30 min · 30 min spare"). **＋ Add jobs** opens the picker (BR-SES-02), **Rename** changes the name and time, **End session** ends it straight away. **＋ Session** asks for a name (blank for the date) and the time (No limit, 30 min, 1 h, 1½ h, 2 h, 3 h or any 15–720), then opens the picker. Job rows elsewhere show which session a job is in. |
| BR-UI-03 | `show: regular` lists jobs by room (BR-JOB-05), with a toggle to the 0.4.0 view (Due now, Coming up, Later; needed ad hoc jobs count as due now, idle ones go under Later), remembered per browser. Each row shows its name, room (in the due-date view; in the room view the heading says it), status, "Raised N days ago" or "Added N days ago", estimate, Done, and **Raise** on idle ad hoc jobs. The Add/Edit job sheet has a Recurring / Ad hoc / Once-off choice, an estimate, and "Needs doing now" for a new ad hoc job. |

## Data (NFR)
| ID | Requirement |
|---|---|
| NFR-02 | Data stored by an older version keeps working (0.2 room projects and backlogs became room task lists in 0.3). |
| NFR-03 | Storage is version 1, minor version 2 from 0.5.0. Loading minor version 1 data (0.1–0.4) loses nothing: every job becomes recurring with no estimate, durations [], timer null and raised null, and empty `sessions` and `session_log` are added (used from 0.6.0; 0.6.0 needs no new minor version). Tested against storage written by 0.4.0 itself. Downgrading to 0.4.0 loads the data, but 0.4.0 fails on any ad hoc job (it has no every_days), so take a backup before upgrading. 0.5.0 likewise fails on once-off jobs, and ignores sessions. |

## Later / maybe
Reminders to owners, kids' jobs, skipping or snoozing a job, history and streaks, voice (Assist) intents, per-job raise buttons and timer switches.

Planned: 0.7.0 timer and measured time, 0.8.0 room projects per room.
