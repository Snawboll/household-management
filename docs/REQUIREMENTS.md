# Household Management: requirements

**Status:** v0.3 (Dec 2026). v0.2: finishing a room is confirmed, not-done tasks logged. v0.3: each room has a task list and a project picks from it; no deadline; the card can show jobs or rooms on their own. v0.4: notes on jobs and tasks; Start always says Start and explains when nothing is picked.

## Jobs (BR-JOB)
| ID | Requirement |
|---|---|
| BR-JOB-01 | A job has a name (unique, case-insensitive), repeats every N days (1–3650), and optionally has a room (an HA area) and an owner (an HA person). |
| BR-JOB-02 | A job is due N days after it was last done. A job never done is due straight away. Marking it done (button, card or action) records when and who, and restarts its clock from today. Fires `household_management_job_done`. |
| BR-JOB-03 | Status is **due** (today or overdue), **soon** (within about a sixth of its interval: at least 1 day, at most 7), or **done**. It updates at local midnight. |
| BR-JOB-04 | Each job is a device whose area is the job's room. Changing the room in either place changes the other. Removing a job removes its device. |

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
| BR-UI-02 | While planning, the button always says **Start**. Pressed with nothing picked, it shows "No tasks selected" under it instead of starting. |
| BR-UI-01 | One card, registered automatically. `show: regular` shows the jobs (Due now, Coming up, Later, add or edit a job); `show: rooms` shows the room project, the other rooms with their lists, and Past rooms. The default shows both. |

## Later / maybe
Reminders to owners, kids' jobs, skipping or snoozing a job, history and streaks, voice (Assist) intents.
