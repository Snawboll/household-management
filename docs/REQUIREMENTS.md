# Household Management: requirements

**Status:** v0.1, basic version (Dec 2026).

## Jobs (BR-JOB)
| ID | Requirement |
|---|---|
| BR-JOB-01 | A job has a name (unique, case-insensitive), repeats every N days (1–3650), and optionally has a room (an HA area) and an owner (an HA person). |
| BR-JOB-02 | A job is due N days after it was last done. A job never done is due straight away. Marking it done (button, card or action) records when and who, and restarts its clock from today. Fires `household_management_job_done`. |
| BR-JOB-03 | Status is **due** (today or overdue), **soon** (within about a sixth of its interval: at least 1 day, at most 7), or **done**. It updates at local midnight. |
| BR-JOB-04 | Each job is a device whose area is the job's room. Changing the room in either place changes the other. Removing a job removes its device. |

## Room project (BR-ROOM)
| ID | Requirement |
|---|---|
| BR-ROOM-01 | There is at most one room project. It is **planning** or **active**. |
| BR-ROOM-02 | Picking a room plans a project for it. Picking another room puts the current one aside. |
| BR-ROOM-03 | Tasks are added or removed only while planning. **Start** locks the list and sets a deadline (default 14 days). |
| BR-ROOM-04 | Ticking the last task of an active project finishes the room (fires `household_management_room_finished`). It can also be finished or skipped by hand. |
| BR-ROOM-05 | Unfinished tasks of a finished, skipped or put-aside room come back when that room is next planned. |
| BR-ROOM-06 | After a room is finished, the next room is planned: the one finished longest ago (never-done rooms first, in name order). |

## Card (BR-UI)
| ID | Requirement |
|---|---|
| BR-UI-01 | One card, registered automatically: Due now, Coming up (7 days), Later (collapsed), the room project, and a form to add or edit a job. |

## Later / maybe
Reminders to owners, kids' jobs, skipping or snoozing a job, history and streaks, voice (Assist) intents.
