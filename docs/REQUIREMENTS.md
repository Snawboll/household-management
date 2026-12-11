# Household Management: requirements

**Status:** v0.5 (Dec 2026). v0.5: ad hoc jobs, estimates and minutes taken, jobs grouped by room (step 1 of the Jobs system specification; named session lists, the timer and room projects per room follow in 0.6 to 0.8). Earlier: v0.2: finishing a room is confirmed, not-done tasks logged. v0.3: each room has a task list and a project picks from it; no deadline; the card can show jobs or rooms on their own. v0.4: notes on jobs and tasks; Start always says Start and explains when nothing is picked.

## Jobs (BR-JOB)
| ID | Requirement |
|---|---|
| BR-JOB-01 | A job has a name (unique, case-insensitive), a kind (**recurring**, the default, or **ad hoc**), and optionally a room (an HA area), an owner (an HA person), a note and an estimate. A recurring job repeats every N days (1–3650), which it must have; an ad hoc job has none. |
| BR-JOB-02 | A recurring job is due N days after it was last done. One never done is due straight away. Marking a job done (button, card or action) records when and who, and restarts a recurring job's clock from today. Fires `household_management_job_done` with the job's id, name, room, who, `kind` and `minutes` (or null). |
| BR-JOB-03 | A recurring job's status is **due** (today or overdue), **soon** (within about a sixth of its interval: at least 1 day, at most 7), or **done**. It updates at local midnight. |
| BR-JOB-04 | Each job is a device whose area is the job's room. Changing the room in either place changes the other. Removing a job removes its device. Entity ids and unique ids don't change when a job's kind changes. |
| BR-JOB-05 | Each job has `sensor.<job>` (due, soon, done, needed or idle; attributes include kind, every_days, next_due, days_until_due, estimate_minutes, raised, last done, owner, room, note) and `button.<job>_done`. For an ad hoc job every_days, next_due and days_until_due are null. There are no per-job raise buttons or timer switches (a possible later option). |

## Ad hoc jobs (BR-ADHOC)
| ID | Requirement |
|---|---|
| BR-ADHOC-01 | An ad hoc job has no interval, due date or countdown. A new one starts **raised** (needed now) unless added with `raised: false`. |
| BR-ADHOC-02 | Its status is **needed** (raised) or **idle**. `raise_job` (ad hoc jobs only) makes it needed and records when; raising one already needed keeps the first time. The card shows how long ago it was raised ("Raised 3 days ago"). Nothing happens automatically however long it waits. |
| BR-ADHOC-03 | Marking an ad hoc job done clears raised, sets it idle and records last done; it stays in the list. |
| BR-ADHOC-04 | A job's kind can be changed. Recurring to ad hoc clears every_days. Ad hoc to recurring needs every_days, and the job is then due every_days after it was last done, or now if never done. A refused change changes nothing. |

## Time (BR-TIME)
| ID | Requirement |
|---|---|
| BR-TIME-01 | Any job (not room tasks) can have an estimate: whole minutes, 1–1440, or none. It shows on the card (e.g. "~20 min", "~1 h 30 min"). |
| BR-TIME-02 | `complete_job` takes optional `minutes` (1–1440). Each adds `{at, minutes, by}` to the job's durations; the last 10 are kept. (From 0.7.0 a timer fills this in.) |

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
| BR-ROOM-08 | Jobs in a room keep running while that room has a project: a project never pauses or hides them. |

## Notes (BR-NOTE)
| ID | Requirement |
|---|---|
| BR-NOTE-01 | Each job and each room task can have a note (up to 500 characters, line breaks kept), e.g. which product to use or where things go. Its first line shows under the name; the full note is in the edit sheet. A room project's to-do items show the note as their description. |

## Card (BR-UI)
| ID | Requirement |
|---|---|
| BR-UI-01 | One card, registered automatically. `show: regular` shows the jobs (add or edit a job); `show: rooms` shows the room project, the other rooms with their lists, and Past rooms. The default shows both. It must work on a phone in the HA companion app. |
| BR-UI-02 | While planning, the button always says **Start**. Pressed with nothing picked, it shows "No tasks selected" under it instead of starting. |
| BR-UI-03 | Jobs are grouped by room in area name order, with **No room** last (it also holds jobs whose area no longer exists). Within a room: due, then needed ad hoc jobs (oldest raised first), then soon, then the rest by next due date, then idle ad hoc jobs. A toggle switches to the 0.4.0 view (Due now, Coming up, Later; needed ad hoc jobs count as due now, idle ones go under Later); the choice is remembered per browser. |
| BR-UI-04 | Each job row shows its name, room (in the due-date view; in the room view the heading says it), status or "Raised N days ago", estimate, a Done button, and for idle ad hoc jobs a **Raise** button. Raising is on the card only. The Add/Edit job sheet has a Recurring / Ad hoc choice, an estimate field, and for a new ad hoc job "Needs doing now" (on by default). |

## Data (NFR)
| ID | Requirement |
|---|---|
| NFR-02 | Data stored by an older version keeps working (0.2 room projects and backlogs became room task lists in 0.3). |
| NFR-03 | Storage is version 1, minor version 2 from 0.5.0. Loading minor version 1 data (0.1–0.4) loses nothing: every job becomes recurring with no estimate, durations [], timer null and raised null, and empty `sessions` and `session_log` are added (unused until 0.6.0). Tested against storage written by 0.4.0 itself. |

## Later / maybe
Reminders to owners, kids' jobs, skipping or snoozing a job, history and streaks, voice (Assist) intents, per-job raise buttons and timer switches.

Planned: 0.6.0 named session lists, 0.7.0 timer and measured time, 0.8.0 room projects per room.
