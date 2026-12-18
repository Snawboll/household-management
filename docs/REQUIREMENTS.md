# Household Management: requirements

**Status:** v0.9 (Dec 2026). v0.9: steps 3 to 5 of the Jobs system specification (0.7-draft.1) in one release: hooks for automations (labels, coming due, skip and snooze), stages and materials, sticky sessions in place of room projects, and a filter on the card. v0.6: named session lists (step 2 of the Jobs system specification), once-off jobs, and the card's per-person filter. v0.5: ad hoc jobs, estimates and minutes taken, jobs grouped by room (step 1 of the Jobs system specification; named session lists, the timer and room projects per room follow in 0.6 to 0.8). Earlier: v0.2: finishing a room is confirmed, not-done tasks logged. v0.3: each room has a task list and a project picks from it; no deadline; the card can show jobs or rooms on their own. v0.4: notes on jobs and tasks; Start always says Start and explains when nothing is picked.

## Jobs (BR-JOB)
*(From 0.5 the IDs follow the Jobs system specification in the household wiki, Home Assistant › Jobs system specification; 0.9 follows 0.7-draft.1, taking its proposed defaults where it left a choice.)*

| ID | Requirement |
|---|---|
| BR-JOB-01 | A job has a name (unique, case-insensitive, across both kinds), a kind (**recurring**, the default, **ad hoc** or **once-off**), and optionally a room (an HA area), an owner (an HA person), a note and an estimate. A recurring job repeats every N days (1–3650), which it must have; ad hoc and once-off jobs have no interval. |
| BR-JOB-02 | A recurring job is due N days after it was last done. One never done is due straight away. Marking a job done (button, card or action) records when and who, and restarts a recurring job's clock from today. Fires `household_management_job_done` with the job's id, name, room, who, `kind`, `minutes` (or null) and `session_id` (or null). |
| BR-JOB-02a | From 0.14.0 a fresh start: a new recurring job with no last-done date is first due on the quietest day within its first interval from today (the day with the fewest other jobs due, routines and other jobs counted separately; the earliest such day), so a batch of new jobs is spread out instead of all due at once. A daily job is due today. `fresh_start` does the same for every recurring job never done (shortest intervals placed first), and the card offers it as **Spread them out** when 3 or more never-done jobs (not daily ones) are due. It uses the skip/snooze date, so the first done clears it. |
| BR-JOB-10 | From 0.16.0 a job can have an **action** (one of Clean, Wipe, Dust, Vacuum, Mop, Sweep, Scrub, Wash, Change, Empty, Take out, Tidy, Sort, Clear, Organise, Check, Test, Review, Replace, Restock, Water, Weed, Spray, Mow) and an **object** (what it's done to, up to 60 characters, such as "Oven"), set with `action` and `object` on `add_job` / `update_job` or in the editor. The job's name is unchanged: it's still how the job is found, said and listed elsewhere. A job that doesn't split (Laundry, Dishwasher) has neither. |
| BR-JOB-03 | A recurring job's status is **due** (today or overdue), **soon** (within about a sixth of its interval: at least 1 day, at most 7), or **done**. It updates at local midnight. An ad hoc job's status is **needed** or **idle**; a once-off job's is **needed** or **done** (BR-ONCE-02). |
| BR-JOB-04 | Each job is a device whose area is the job's room. Changing the room in either place changes the other. Removing a job removes its device. Deleting an area moves its jobs to No room. |
| BR-JOB-05 | The list is grouped by room in area name order, with **No room** last. Within a room: due, then needed ad hoc jobs (oldest raised first), then soon, then the rest by next due date, then idle ad hoc jobs, then done once-off jobs. |
| BR-JOB-06 | Marking a job done can record minutes taken (`minutes`, 1–1440). Each adds `{at, minutes, by}` to the job's durations; the last 10 are kept. (From 0.7.0 the timer fills this in too.) |
| BR-JOB-07 | A job's kind can be changed. Recurring to ad hoc or once-off clears every_days (see BR-ONCE-04 for once-off). Ad hoc to recurring needs every_days, and the job is then due every_days after it was last done, or now if never done. A refused change changes nothing. |
| BR-JOB-08 | Jobs in a room keep running while that room has a sticky session: it never pauses or hides them. |

Each job has `sensor.<job>` (due, soon, done, needed or idle; attributes include kind, every_days, next_due, days_until_due, estimate_minutes, raised, last done, owner, room, note; every_days, next_due and days_until_due are null for ad hoc jobs) and `button.<job>_done`. From 0.6.0 the sensor also has `session` (the open session it's in, or null); from 0.9.0 `labels`, `lead_days`, `due_override`, `materials`, `stages`, `stage_name`, `stage_number` and `stage_count`; from 0.10.0 the state `in_progress` and `stage_waits`, `stage_ready_at` and `round_started`; from 0.12.0 `timer_started`, `timer_by` and `measured_minutes`. Entity ids and unique ids are as in 0.4.0. Raising is on the card only for now; per-job raise buttons and timer switches are a later option (spec 6.1).

## Ad hoc jobs (BR-ADHOC)
| ID | Requirement |
|---|---|
| BR-ADHOC-01 | An ad hoc job lives in its room's list with no due date, no interval and no countdown. |
| BR-ADHOC-02 | It stays in the list after it's done. It can be **raised** (`raise_job`, ad hoc jobs only): status needed, raised set to now. Raising a job that's already raised does nothing (from 0.9.0, so an automation can raise it every time without resetting how long it's waited). Marking it done clears raised and sets it idle. Done while not raised is allowed. |
| BR-ADHOC-03 | A new ad hoc job starts raised, unless added with `raised: false`. |
| BR-ADHOC-04 | A raised job shows how long ago it was raised ("Raised 12 days ago"). Nothing happens automatically however long it waits. |
| BR-ADHOC-05 | The owner field works as for recurring jobs. |

## Once-off jobs (BR-ONCE)
Added in 0.6.0; part of the Jobs system specification from 0.7-draft.1.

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
| BR-SES-07 | **End session** (no confirmation, except a sticky session: BR-SES-16) closes it. Jobs not ticked go back to the list unchanged. Fires `household_management_session_ended` with session_id, name, available_minutes, done (name, minutes, by), not_done, and from 0.9.0 sticky, area_id and room. |
| BR-SES-08 | The last 20 ended sessions are kept (name, started, ended, by whom, time available, done, not done). |
| BR-SES-09 | A session open more than 24 hours ends at the next local midnight, unless it's sticky. |
| BR-SES-10 | Totals: planned_minutes is the sum of the estimates known, unknown_count how many have none, done_minutes the time taken by the jobs ticked (their estimate where no time was given), remaining_minutes the time available less planned (null with no limit). |
| BR-SES-11 | The session's to-do list: ticking marks the job done, unticking undoes it (BR-SES-05), adding an item by a job's name puts that job in the session (a name that isn't a job is refused, except in a sticky session: BR-SES-14), deleting takes the job out. |
| BR-SES-12 | A session can be **sticky** (`start_session` with `sticky: true` and `room`): it belongs to one room and stays open until someone ends it. |
| BR-SES-13 | Its tasks are ordinary jobs; any job can be picked into it. |
| BR-SES-14 | A name typed into a sticky session (card or to-do list) that isn't a job creates a once-off job with that name in the session's room, and puts it in the session. |
| BR-SES-15 | One open sticky session per room; it counts toward the 10. Its name defaults to the room's name ("… 2" if taken). |
| BR-SES-16 | Ending a sticky session on the card takes a second tap. |
| BR-SES-17 | `session_ended` carries `sticky`, `area_id` and `room`. |

## Time (BR-TIME)
| ID | Requirement |
|---|---|
| BR-TIME-01 | Any job (not room tasks) can have an estimate: whole minutes, 1–1440, or none. It shows on the card (e.g. "~20 min", "~1 h 30 min"). |
| BR-TIME-02 | From 0.12.0 any job can be timed (`start_timer`, recording who). The timer is kept in storage as `{started, by}`, so it survives a restart. Starting it again while it runs does nothing. |
| BR-TIME-03 | `stop_timer` records the minutes run (rounded up, at least 1) as a timed row in durations; with `complete` it also marks the job done (a staged job: the whole job). Marking a job done any other way while its timer runs (Done button, tick, session tick, last stage) stops it and records its time in the same step. |
| BR-TIME-04 | `cancel_timer` throws the timer away and records nothing. |
| BR-TIME-05 | Timers on different jobs run at the same time. |
| BR-TIME-06 | A timer running more than 12 hours is stale: stopping it or marking the job done records nothing, unless `minutes` is given. |
| BR-TIME-07 | Once a job has 3 timed runs, `measured_minutes` is the median of the last 5. It shows next to the estimate on the details, and the editor offers "Use measured time" to copy it into the estimate field. The estimate never changes by itself. |

## Stages (BR-STAGE)
| ID | Requirement |
|---|---|
| BR-STAGE-01 | Any job can have ordered stages: none, or 2 to 20 different names of up to 60 characters. |
| BR-STAGE-02 | The job shows its current stage, "Put on (2 of 3)", on the card and in its sensor (`stage_name`, `stage_number`, `stage_count`). |
| BR-STAGE-03 | Ticking the current stage (`complete_stage`) moves the job to the next; ticking the last completes the job (as `complete_job`) and puts it back on the first. |
| BR-STAGE-04 | Each stage tick fires `household_management_stage_done` with the job, `stage`, `stage_number`, `stage_count`, who, and the labels. |
| BR-STAGE-05 | The job's Done button and the card's tick do the current stage. `complete_job` completes the whole job whatever stage it's on. |
| BR-STAGE-06 | A staged job in a session is one item; ticking it there completes the whole job. Unticking restores the stage it was on. |
| BR-STAGE-07 | `set_stages` replaces a job's stages and puts it on the first; an empty list removes them. Changing stages in `update_job` does the same (changing only their waits keeps the job where it is). |
| BR-STAGE-08 | From 0.10.0 a stage after the first can wait on the one before: "Oil +1d" or "Empty +8h" (1 hour to 30 days). Until then the card shows "Oil ready tomorrow" and the job sits with what's coming up rather than at the top. Ticking it early is allowed. The sensor has `stage_waits` (hours per stage, [] when none wait) and `stage_ready_at`. |
| BR-STAGE-09 | From 0.10.0 a job whose first stage is ticked is **in progress** (sensor state `in_progress`) until its last stage is: never due or overdue meanwhile. The card shows "Started 8:40pm · Empty next (3 of 3)" and puts it at the top of its room (and in Due now), unless its stage is waiting. The sensor has `round_started`. |
| BR-STAGE-10 | From 0.10.0 a recurring staged job's next due date counts from when its last round began (its first stage tick), not when it finished: a dishwasher loaded at 8pm and emptied at 7am next day is due again that day. `last_started` is kept; for a job without stages it equals `last_done`. |
| BR-STAGE-11 | From 0.10.0 tapping the stage on the card opens a checklist of every stage with who ticked it and when. Tapping an unticked stage ticks it and every stage before it (`complete_stage` with `stage`, a name or number; one `stage_done` event each). Tapping a ticked one steps back to it (`untick_stage`): it and any after it are unticked. Straight after the last stage finished the job, its round can still be unticked, which undoes the finishing (last done, due date, a session tick) until the job's next stage tick. No event is fired for unticking. |
| BR-STAGE-12 | From 0.13.0 a staged job's current stage can be held until something releases it, such as an appliance that's still running: `hold_stage` (job, optional `reason` and `until`, the time it should be ready) and `release_stage`. A held job is in progress but waiting (it sorts with waiting jobs, not on top); the card shows "Dishwasher running · ready about 9:30pm · then Empty" and the reason in the status chip. Holding again updates `until` and keeps the reason. Ticking, unticking, finishing or changing the stages clears it, and a hold nothing releases lapses after 24 hours. The sensor has `stage_held`, `stage_hold_reason` and `stage_hold_until`. |

## Materials (BR-MAT)
| ID | Requirement |
|---|---|
| BR-MAT-01 | A job can list up to 20 materials (plain names of up to 60 characters; a list, or one string split on new lines or commas). They're stored and shown only: the integration never adds them to a shopping list. |
| BR-MAT-02 | Materials go out in the coming-due event. |
| BR-MAT-03 | They show under the job's note on its row, in the edit sheet, and in the sensor's `materials`. |

## Coming due and labels (BR-DUE, BR-LABEL)
| ID | Requirement |
|---|---|
| BR-DUE-01 | A recurring job can have a lead time (`lead_days`, 0–60; none by default). When it's that many days or fewer from due, `household_management_job_coming_due` fires once for that due date. |
| BR-DUE-02 | The event carries job_id, name, kind, area_id, room, owner, next_due, days_until_due, lead_days, materials, stages and labels. |
| BR-DUE-03 | Automations match on a label, never a job id. |
| BR-DUE-04 | Checked at the midnight refresh, when the integration starts and whenever anything changes. A lead time of 0 fires on the due day. |
| BR-DUE-05 | `coming_due_for` remembers the due date it fired for; skip or snooze moves the date, so it can fire again. Done starts a new cycle. |
| BR-DUE-06 | Ad hoc and once-off jobs, and jobs with no lead time, never fire it. Making a job ad hoc or once-off clears its lead time. |
| BR-DUE-07 | From 0.14.0 lateness is in proportion: a job is **overdue** (red) only once it is late by at least a quarter of its interval, and at least 2 days: weekly after 2 days, fortnightly 4, monthly 8, quarterly 23, yearly 92. Until then it is due, shown in amber as "Due now" ("Due today" on the day). The state stays `due` either way; the sensor has `overdue`. |
| BR-LABEL-01 | A job's labels are the HA labels on its device and on its sensor entity, combined. The integration stores none of its own. `add_job` and `update_job` take `labels` (names or ids; missing ones are created) and set them on the device. |
| BR-LABEL-02 | Every event about a job carries `labels` (ids) and `room`. |
| BR-LABEL-03 | `complete_job`, `complete_stage`, `set_stages`, `raise_job`, `skip_job` and `snooze_job` take `label` in place of `job` and act on every job with it, in one change. A label that doesn't exist, or that no job has, is refused with a message saying so. |
| BR-LABEL-05 | From 0.14.1 the job editor has a label picker: every label in HA as a chip, tapped to put it on or take it off the job, and a box to add new labels (comma between each; made in HA if they don't exist). Saving sends `labels` only when they changed. Before this the editor only listed a job's labels, so they could be changed only through the `update_job` action or on the job's device. |

Linking to shopping and finance (BR-LINK) is done in HA automations on these events, not in the integration.

## Skip and snooze (BR-SKIP)
| ID | Requirement |
|---|---|
| BR-SKIP-01 | `skip_job` moves a recurring job's due date one interval on without recording it as done. |
| BR-SKIP-02 | Counted from the current due date; if that's still today or earlier, from today. |
| BR-SKIP-03 | `snooze_job` pushes the due date out `days` (1–30, default 3), counted from the later of the due date and today. |
| BR-SKIP-04 | Both set `due_override`; marking the job done clears it. |
| BR-SKIP-05 | Recurring jobs only. On the card's edit sheet. Fire `household_management_job_skipped` / `_job_snoozed` with `next_due`. A job in an open session stays in it. |

## Notes (BR-NOTE)
| ID | Requirement |
|---|---|
| BR-NOTE-01 | Each job can have a note (up to 500 characters, line breaks kept), e.g. which product to use or where things go. Its first line shows under the name; the full note is in the edit sheet. |

## Card (BR-UI)
| ID | Requirement |
|---|---|
| BR-UI-01 | One card, registered automatically. `show: regular` shows the jobs (add or edit a job); `show: rooms` shows the sticky (room) sessions. `show: session` shows the open sessions, sticky ones first. The default shows the jobs and any open sessions. `owner: person.x` shows only that person's jobs (`include_unowned: true` adds jobs nobody owns), titles the card "<Name>'s jobs" and presets a new job's owner. It must work on a phone in the HA companion app. |
| BR-UI-04 | `show: session`: each open session is a panel with its jobs (tick, take out), done/total, how long ago it started, and planned time against the time available ("~1 h + 1 ? of 1 h 30 min · 30 min spare"). **＋ Add jobs** opens the picker (BR-SES-02), **Rename** changes the name and time, **End session** ends it straight away. **＋ Session** asks whether to stick it to a room, a name (blank for the date or the room) and the time (No limit, 30 min, 1 h, 1½ h, 2 h, 3 h or any 15–720), then opens the picker (not for a room session, which fills over time). A sticky session's panel has a box to type a new task in (BR-SES-14). Job rows elsewhere show which session a job is in. |
| BR-UI-03 | `show: regular` lists jobs by room (BR-JOB-05), with a toggle to the 0.4.0 view (Due now, Coming up, Later; needed ad hoc jobs count as due now, idle ones go under Later), remembered per browser. Each row shows its name, room (in the due-date view; in the room view the heading says it), status, "Raised N days ago" or "Added N days ago", estimate, Done, and **Raise** on idle ad hoc jobs. The Add/Edit job sheet has a Recurring / Ad hoc / Once-off choice, an estimate, "Needs doing now" for a new ad hoc job, heads-up days (recurring), materials, stages (one per line), the labels (shown only: set them in HA or with `labels` on the actions), and **Skip this time** and **Snooze 3 days** (recurring). |
| BR-UI-05 | A **Filter** button on the jobs list opens selects for person (with Nobody; hidden on an `owner:` card, which is already one person's), room (with No room), status (To do, Coming up, Done, Not needed), kind and label (labels in use). It applies to both views, a **Clear** button resets it, and it's remembered per browser and per `owner`. |
| BR-UI-06 | From 0.11.0 the card is display-first on every view. A tap on the tick ticks the job (or its current stage), and a tap on the stage opens the stage checklist; nothing else changes a job. A tap on a job (in the list or in a session) opens its **details**, read-only: status, schedule and heads-up, next due, last done and by whom, room, who usually does it, estimate, stages (ticked ones marked, the current one arrowed; a tap opens the checklist), materials, labels, session and the full notes. **Edit** turns the sheet into the editor (with Skip, Snooze and Delete); **Cancel** there goes back to the details, and Save closes the sheet. New jobs come from **＋ Job** in the card header. |
| BR-UI-07 | From 0.11.1 the details sheet is styled with the HA theme's colours: the job name large with a status chip (overdue or due today in the error colour, due soon in the warning colour, in progress or needed in the primary colour, up to date or done in the success colour, not needed grey); the schedule under it; the key facts (next due, last done, room, who usually does it, estimate, session) as icon tiles, with HA's own icons in HA; the stages under a progress bar (done of total), each ticked, current or waiting; labels as chips in their HA colour and icon; materials as a ticked list; and the notes last, in a softer box. |
| BR-UI-08 | From 0.12.0 the details sheet holds the job's actions (from 0.13.0 **Mark done**, or the current stage on a staged job, is the green button bottom right, beside Close and Edit): **Mark done** (with the timer's time while one runs), or on a staged job a button for the current stage plus **Finish whole job**; the timer (Start, then the running time with Stop and Cancel; a stale one says it won't be recorded); **Raise** for an idle ad hoc job; and **Skip this time** and **Snooze 3 days** for a recurring one (moved here from the editor). Skip and Snooze leave the details open, showing the new date. A running timer also shows "⏱ 12 min" on the job's row, and running times count up every 30 seconds. |
| BR-UI-09 | From 0.12.1 sections fold: tap a room header, a Due now / Coming up header, or a session card's title to hide its jobs (the header keeps its count; a session keeps its bar). **Collapse all** / **Expand all** in the filter bar folds or opens every section shown. What's folded is remembered per browser, separately for each owner's card. |
| BR-UI-10 | From 0.14.0 the jobs list has three lanes, sorted automatically: **Routines** (recurring every 7 days or more often, staged or not) as a strip of chips with a tick each, to-do first and those done today last; **Jobs** (everything else without stages), by room or by due date as before; and **Projects** (staged jobs that aren't routines). Routines and Projects fold like other sections. The sensor has `routine`. |
| BR-UI-11 | From 0.15.0 every job in the list is a tile like the routines (two or more to a row on a phone): a coloured left edge for its status (amber due or in progress, faint amber coming up, blue needed, red overdue, green up to date, greyed green done today, grey not needed), the name on up to two lines with the owner's initial, one status line ("Due now", "Next Sun 20 Dec", "✓ 8:22am", a staged job's stage, which opens its checklist, a hold reason, a running timer, and the room in the due view or a lane), and the tick on the right. An idle ad hoc job has **Raise** in place of the tick; a done once-off job a greyed tick. Notes, materials, estimate and labels are on the details only. Session cards keep their list rows. |
| BR-UI-12 | From 0.16.0 a tile shows a job with an object as its action's icon then the object ("🧴 Oven"), the action as a small word above the object, or the full name: a button in the filter bar switches between **Icons**, **Words** and **Full names**, remembered per browser (icons by default). A job without an object always shows its name. The details show the action as a word. A job is a routine when it repeats every 14 days or more often (it was 7), or as its `routine` setting says: auto, always or never. By room, each room's routines are a row at the top of its section; by due date, they're one strip at the top. |
| BR-UI-13 | From 0.16.1 a **Routines: due / all** button in the filter bar, on by default and remembered per browser, shows only the routines that are due, in progress or needed, plus any ticked today so the tick stays visible until tomorrow. A room whose only jobs are routines not yet due drops out of the list until one is. Turning it off shows every routine, as in 0.16.0. |
| BR-UI-14 | From 0.17.0 a **search box** at the top of the card narrows the list as you type: every word typed must appear in the job's name, action, object, room, owner or a label. It isn't remembered between visits. A **To do** button in the filter bar, off by default and remembered per browser, shows only the jobs that aren't routines and need doing: due or overdue, in progress, or raised (ad hoc and once-off jobs that are needed). Routines follow their own button (BR-UI-13). Being a routine depends only on how often a job repeats (every 14 days or more often) or its override, never on when it's next due. From 0.17.1 the two buttons read **Due routines only** and **To-do jobs only**, with a tick when on, so neither reads as "show only routines"; inside a room, routines are outlined tiles under a Routines heading, and the rest sit below a dividing line under **Other jobs**. |
| BR-UI-15 | From 0.18.0 a job is a routine when, and only when, it has the HA label **Routine**: how often it repeats doesn't count, and the auto / always / never setting (and the `routine` field on `add_job` / `update_job`) is gone. The editor always offers the Routine label, and picking it makes the label in HA if there isn't one. The labels on any job show as chips in the filter bar: one tap shows only that label's jobs, a second tap shows everything again (the same filter as Label in the Filter panel). New jobs are still spread out among jobs that repeat about as often (every 14 days or less, or more than that). |
| BR-UI-16 | From 0.19.0 tiles always show the action as a small word above the object ("CLEAN" over "Oven"); a job with no object shows its full name. The Icons / Words / Full names switch is gone. Next to the Filter button there are only the label pills. Due routines only, To-do jobs only and Collapse all moved into the Filter panel, with the person, room, status, kind and label lists. The Filter button's count includes the two switches when they're on, and Clear all there turns everything off, the switches included. |

## Data (NFR)
| ID | Requirement |
|---|---|
| NFR-02 | Data stored by an older version keeps working (0.2 room projects and backlogs became room task lists in 0.3). |
| NFR-03 | Storage is version 1, minor version 2 from 0.5.0. Loading minor version 1 data (0.1–0.4) loses nothing: every job becomes recurring with no estimate, durations [], timer null and raised null, and empty `sessions` and `session_log` are added (used from 0.6.0; 0.6.0 needs no new minor version). Tested against storage written by 0.4.0 itself. Downgrading to 0.4.0 loads the data, but 0.4.0 fails on any ad hoc job (it has no every_days), so take a backup before upgrading. 0.5.0 likewise fails on once-off jobs, and ignores sessions. |
| NFR-05 | 0.10.0 is storage minor version 4: jobs gain `stage_waits` ([]), `last_started` (null: due dates count from last done until the job is next done) and `last_round` (null). 0.9.x loads this data and ignores the new fields (a started job shows as due; waits are dropped if a job's stages are saved), but take a backup before upgrading. |
| NFR-04 | 0.9.0 removes room projects (storage minor version 3). Each room task becomes an idle ad hoc job in its room, keeping its note and last done (a name already used gets " (room task)"). A project becomes its room's sticky session: picked tasks go in, ticked ones as done, the rest raised. The old data is kept under `legacy_rooms`; `room_log` stays but isn't shown. The room project sensor, select and to-do entities are removed, and a repair issue names them and any automations or scripts using them. Tested against storage written by 0.4.0 and 0.6.0 themselves. |

## Later / maybe
Reminders to owners, kids' jobs, history and streaks, voice (Assist) intents, per-job raise buttons and timer switches, timer start and stop straight from the list and the session view, a "do by" date for once-off jobs.
