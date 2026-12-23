# Household Management: requirements

This is the one spec. It describes how the integration and its card behave **now**. When behaviour changes, change the requirement here in the same commit: don't add "from version x" notes. Why things are the way they are lives in the commit history.

Everything here is built. Ideas not built yet are under **Later / maybe** at the end.

Each ID is either referenced by a test (in `tests/`) or listed in `tests/test_traceability.py` with the reason it isn't tested; that test fails if an ID is neither, or if a test names an ID that isn't here. IDs are never reused; gaps in the numbers are retired IDs.

## Jobs (BR-JOB)
| ID | Requirement |
|---|---|
| BR-JOB-01 | A job has a name (unique, case-insensitive), a kind (**recurring**, the default, **ad hoc** or **once-off**), and optionally a room (an HA area), an owner (an HA person), a note and an estimate. A recurring job repeats every N days (1–3650), which it must have; ad hoc and once-off jobs have no interval. |
| BR-JOB-02 | A recurring job is due N days after it was last done (a staged job: BR-STAGE-10). One never done is due straight away, unless spread out (BR-JOB-02a). Marking a job done (button, card or action) records when and who, and restarts a recurring job's clock from today. Fires `household_management_job_done` with the job's id, name, room, who, `kind`, `minutes` (or null), `session_id` (or null) and `labels`. |
| BR-JOB-02a | **Fresh start.** A new recurring job with no last-done date is first due on the quietest day within its first interval from today: the day with the fewest other jobs due, counting jobs that repeat every 14 days or more often separately from the rest, the earliest such day. A daily job is due today. `fresh_start` does the same for every recurring job never done (shortest intervals placed first), and the card offers it as **Spread them out** when 3 or more never-done, non-daily jobs are due (not on an `owner:` card). It sets the skip/snooze date, so the first done clears it. |
| BR-JOB-03 | A recurring job's status is **due** (today or overdue), **soon** (within about a sixth of its interval: at least 1 day, at most 7), **done**, or **in progress** (BR-STAGE-09). It updates at local midnight. An ad hoc job is **needed** or **idle**; a once-off job **needed** or **done**. With a due date set (BR-SKIP-06), an ad hoc or once-off job is **due** from that day; before it, a raised ad hoc job is needed, and an idle one is **soon** in the last 7 days. |
| BR-JOB-04 | Each job is a device whose area is the job's room. Changing the room in either place changes the other. Removing a job removes its device. Deleting an area moves its jobs to No room. |
| BR-JOB-05 | Jobs are grouped by room in area name order, with **No room** last. Within a room: due, then needed ad hoc and once-off jobs (oldest raised first), then soon, then the rest by next due date, then idle ad hoc jobs, then done once-off jobs. |
| BR-JOB-06 | Marking a job done can record minutes taken (`minutes`, 1–1440). Each adds `{at, minutes, by}` to the job's durations; the last 10 are kept. The timer fills this in too (BR-TIME-03). |
| BR-JOB-07 | A job's kind can be changed. Recurring to ad hoc or once-off clears every_days and the lead time. Ad hoc to recurring needs every_days; the job is then due every_days after it was last done, or now if never done. A refused change changes nothing. |
| BR-JOB-08 | Jobs in a room keep running while that room has a sticky session: it never pauses or hides them. |
| BR-JOB-11 | A job can have a **next-time person** (`assign_job` with `person`, or on its details): who's doing it next time, separate from its owner. Until then the job counts as theirs: its tile shows their initial, the Person filter and a person's own card (`owner:`) go by them, and the details say "Next time". Marking the whole job done clears it (a stage doesn't; skip and snooze don't), so the owner is back; unticking the finished round brings it back. `assign_job` with no person clears it. |
| BR-JOB-10 | A job can have an **action** (Clean, Wipe, Dust, Vacuum, Mop, Sweep, Scrub, Wash, Change, Empty, Take out, Tidy, Sort, Clear, Organise, Check, Test, Review, Replace, Restock, Water, Weed, Spray or Mow) and an **object** (what it's done to, up to 60 characters, such as "Oven"), set with `action` and `object` on `add_job` / `update_job` or in the editor. The name is unchanged by them and is still how the job is found and listed elsewhere. A job that doesn't split ("Laundry") has neither. |

**Entities.** Each job has `sensor.<job>` and `button.<job>_done`. The sensor's state is due, soon, done, needed, idle or in_progress. Its attributes: kind, every_days, next_due, days_until_due (null for ad hoc and once-off jobs, unless a due date is set), overdue, estimate_minutes, measured_minutes, raised, last done and by whom, owner, assignee, room, note, action, object, routine, labels, lead_days, due_override, materials, stages, stage_name, stage_number, stage_count, stage_waits, stage_ready_at, round_started, stage_held, stage_hold_reason, stage_hold_until, timer_started, timer_by and session (the open session it's in, or null). Entity and unique ids never change once made.

## Ad hoc jobs (BR-ADHOC)
| ID | Requirement |
|---|---|
| BR-ADHOC-01 | An ad hoc job has no interval and no countdown, and no due date unless one is set (BR-SKIP-06). It stays in the list after it's done. |
| BR-ADHOC-02 | It can be **raised** (`raise_job`, ad hoc jobs only): status needed, raised set to now. Raising one that's already raised does nothing, so an automation can raise it every time without resetting how long it's waited. Marking it done clears raised and sets it idle. Done while not raised is allowed. |
| BR-ADHOC-03 | A new ad hoc job starts raised, unless added with `raised: false`. |
| BR-ADHOC-04 | A raised job shows how long ago it was raised ("Raised 12 days ago"). Nothing happens by itself however long it waits. |
| BR-ADHOC-05 | The owner works as for recurring jobs. |

## Once-off jobs (BR-ONCE)
| ID | Requirement |
|---|---|
| BR-ONCE-01 | A **once-off** job (kind `once`; "once off", "once-off" and "one-off" are accepted) is done just once. It has no interval. `raised` is set to when it was added. |
| BR-ONCE-02 | It's **needed** from when it's added ("Added 3 days ago") until it's done, then **done**. A done once-off job sorts last, says when it goes, and has a greyed tick in place of the Done button. `raise_job` stays ad hoc only. |
| BR-ONCE-03 | At local midnight a once-off job done 7 or more days ago is removed (device and entities too), unless it's in an open session; then it goes at the first midnight after that session ends. |
| BR-ONCE-04 | Making a job once-off makes it needed from now (a raised ad hoc job keeps when it was raised). A done once-off job made ad hoc is idle. Made recurring, it needs every_days (BR-JOB-07). |

## Sessions (BR-SES)
| ID | Requirement |
|---|---|
| BR-SES-01 | A **session** is a named list of jobs to do in one go: a name (up to 60 characters, unique among open sessions, case-insensitive; default "Session Sat 12 Dec", then "… 2" and so on), when and by whom it started, the time available (15–720 minutes, or no limit), its jobs and its ticks. Up to 10 can be open at once; a job can be in only one. Each open session has `sensor.household_session_<name>` (state `active`; attributes started, started_by, available_minutes, planned_minutes, unknown_count, done_minutes, remaining_minutes, done, total) and `todo.household_session_<name>`. `sensor.household_sessions` counts the open sessions. Ending a session removes its entities from the registry, so the name can be used again. Renaming keeps the entity ids. |
| BR-SES-02 | The picker lists jobs by room (BR-JOB-05 order), with each job's estimate ("?" if none), whether it fits the time left, and which other session it's in (it can't be picked then). Done once-off jobs aren't offered. |
| BR-SES-03 | Actions: `start_session` (name, available_minutes, jobs, sticky, room), `rename_session` (session; name and/or available_minutes), `add_to_session` (job or jobs, session), `remove_from_session` (job), `set_session_job` (job, done, minutes), `end_session` (session). Where `session` is left out it means the only open session; with several open the action is refused and names them. |
| BR-SES-04 | Ticking a session's job marks it done (as `complete_job`, with minutes if given) and records the tick. Completing a job any other way while it's in an open session ticks it there too. |
| BR-SES-05 | Unticking puts the job back as it was (last done, by whom, raised) and drops that time taken, unless the job has been done again since; then that stands and only the tick goes. |
| BR-SES-06 | Taking a job out of a session (or deleting it from the session's to-do list) leaves it done if it was ticked. Deleting a job takes it out of its session. |
| BR-SES-07 | **End session** closes it (a sticky one takes a second tap on the card: BR-SES-16). Jobs not ticked go back unchanged. Fires `household_management_session_ended` with session_id, name, available_minutes, done (name, minutes, by), not_done, sticky, area_id and room. |
| BR-SES-08 | The last 20 ended sessions are kept (name, started, ended, by whom, time available, done, not done). |
| BR-SES-09 | A session open more than 24 hours ends at the next local midnight, unless it's sticky. |
| BR-SES-10 | Totals: planned_minutes is the sum of the known estimates, unknown_count how many have none, done_minutes the time taken by the ticked jobs (their estimate where no time was given), remaining_minutes the time available less planned (null with no limit). |
| BR-SES-11 | The session's to-do list: ticking marks the job done, unticking undoes it (BR-SES-05), adding an item by a job's name puts that job in the session (a name that isn't a job is refused, except in a sticky session: BR-SES-14), deleting takes the job out. |
| BR-SES-12 | A session can be **sticky** (`start_session` with `sticky: true` and `room`): it belongs to one room and stays open until someone ends it. |
| BR-SES-13 | A sticky session's tasks are ordinary jobs; any job can be picked into it. |
| BR-SES-14 | A name typed into a sticky session (card or to-do list) that isn't a job creates a once-off job with that name in the session's room, in the session. |
| BR-SES-15 | One open sticky session per room; it counts toward the 10. Its name defaults to the room's name ("… 2" if taken). |
| BR-SES-16 | Ending a sticky session on the card takes a second tap. |
| BR-SES-17 | `session_ended` carries `sticky`, `area_id` and `room`. |

## Time (BR-TIME)
| ID | Requirement |
|---|---|
| BR-TIME-01 | Any job can have an estimate: whole minutes, 1–1440, or none. It shows as "~20 min" or "~1 h 30 min". |
| BR-TIME-02 | Any job can be timed (`start_timer`, recording who). The timer is stored as `{started, by}`, so it survives a restart. Starting it again while it runs does nothing. |
| BR-TIME-03 | `stop_timer` records the minutes run (rounded up, at least 1) as a timed row in durations; with `complete` it also marks the job done (a staged job: the whole job). Marking a job done any other way while its timer runs (Done button, tick, session tick, last stage) stops it and records its time in the same step. |
| BR-TIME-04 | `cancel_timer` throws the timer away and records nothing. |
| BR-TIME-05 | Timers on different jobs run at the same time. |
| BR-TIME-06 | A timer running more than 12 hours is stale: stopping it or marking the job done records nothing, unless `minutes` is given. |
| BR-TIME-07 | Once a job has 3 timed runs, `measured_minutes` is the median of the last 5. The details show it next to the estimate, and the editor offers **Use measured time** to copy it in. The estimate never changes by itself. |

## Stages (BR-STAGE)
| ID | Requirement |
|---|---|
| BR-STAGE-01 | Any job can have ordered stages: none, or 2 to 20 different names of up to 60 characters. |
| BR-STAGE-02 | The job's current stage ("Put on (2 of 3)") shows on its tile and in its sensor (`stage_name`, `stage_number`, `stage_count`). |
| BR-STAGE-03 | Ticking the current stage (`complete_stage`) moves the job to the next; ticking the last completes the job (as `complete_job`) and puts it back on the first. |
| BR-STAGE-04 | Each stage tick fires `household_management_stage_done` with the job, `stage`, `stage_number`, `stage_count`, who and the labels. |
| BR-STAGE-05 | The job's Done button and the card's tick do the current stage. `complete_job` completes the whole job whatever stage it's on. |
| BR-STAGE-06 | A staged job in a session is one item; ticking it there completes the whole job. Unticking restores the stage it was on. |
| BR-STAGE-07 | `set_stages` replaces a job's stages and puts it on the first; an empty list removes them. Changing stages in `update_job` does the same (changing only their waits keeps the job where it is). |
| BR-STAGE-08 | A stage after the first can wait on the one before: "Oil +1d" or "Empty +8h" (1 hour to 30 days). Until then the tile says "Oil ready tomorrow" and the job sorts with what's coming up, not at the top. Ticking it early is allowed. The sensor has `stage_waits` (hours per stage, [] when none wait) and `stage_ready_at`. |
| BR-STAGE-09 | A job whose first stage is ticked is **in progress** (state `in_progress`) until its last stage is: never due or overdue meanwhile. The tile says "Empty next (3 of 3)", and the job sorts at the top of its room (and in Due now) unless its stage is waiting. The sensor has `round_started`. |
| BR-STAGE-10 | A recurring staged job's next due date counts from when its last round began (its first stage tick), not when it finished: a dishwasher loaded at 8pm and emptied at 7am next day is due again that evening. `last_started` is kept; for a job without stages it equals `last_done`. |
| BR-STAGE-11 | Tapping the stage on a tile opens a checklist of every stage with who ticked it and when. Tapping an unticked stage ticks it and every stage before it (`complete_stage` with `stage`, a name or number; one `stage_done` event each). Tapping a ticked one steps back to it (`untick_stage`): it and any after it are unticked. Straight after the last stage finished the job, the round can still be unticked, which undoes the finishing (last done, due date, a session tick) until the job's next stage tick. Unticking fires no event. |
| BR-STAGE-12 | A staged job's current stage can be held until something releases it, such as an appliance still running: `hold_stage` (job, optional `reason` and `until`, when it should be ready) and `release_stage`. A held job is in progress but waiting (it sorts with waiting jobs); the tile says "Dishwasher running · ready about 9:30pm · then Empty". Holding again updates `until` and keeps the reason. Ticking, unticking, finishing or changing the stages clears the hold, and a hold nothing releases lapses after 24 hours. The sensor has `stage_held`, `stage_hold_reason` and `stage_hold_until`. |

## Materials (BR-MAT)
| ID | Requirement |
|---|---|
| BR-MAT-01 | A job can list up to 20 materials (plain names of up to 60 characters; a list, or one string split on new lines or commas). They're stored and shown only: the integration never adds them to a shopping list. |
| BR-MAT-02 | Materials go out in the coming-due event. |
| BR-MAT-03 | They show on the job's details, in the editor, and in the sensor's `materials`. |

## Coming due, lateness and labels (BR-DUE, BR-LABEL)
| ID | Requirement |
|---|---|
| BR-DUE-01 | A recurring job can have a lead time (`lead_days`, 0–60; none by default). When it's that many days or fewer from due, `household_management_job_coming_due` fires once for that due date. |
| BR-DUE-02 | The event carries job_id, name, kind, area_id, room, owner, next_due, days_until_due, lead_days, materials, stages and labels. |
| BR-DUE-03 | Automations match on a label, never a job id. |
| BR-DUE-04 | It's checked at the midnight refresh, when the integration starts and whenever anything changes. A lead time of 0 fires on the due day. |
| BR-DUE-05 | `coming_due_for` remembers the due date it fired for; skip or snooze moves the date, so it can fire again. Done starts a new cycle. |
| BR-DUE-06 | Ad hoc and once-off jobs, and jobs with no lead time, never fire it. |
| BR-DUE-07 | A due job is **overdue** only once it's late by at least a quarter of its interval and at least 2 days (2 days for a job with no interval) (weekly after 2 days, fortnightly 4, monthly 8, quarterly 23, yearly 92). Until then it's due, shown in amber ("Due today", "Due now"); overdue is red. The state stays `due` either way; the sensor has `overdue`. |
| BR-LABEL-01 | A job's labels are the HA labels on its device and on its sensor entity, combined. The integration stores none of its own. `add_job` and `update_job` take `labels` (names or ids; missing ones are made in HA) and set them on the device; on `update_job` that is the job's whole set. |
| BR-LABEL-02 | Every event about a job carries `labels` (ids) and `room`. |
| BR-LABEL-03 | `complete_job`, `complete_stage`, `set_stages`, `raise_job`, `skip_job`, `snooze_job`, `set_due_date` and `assign_job` take `label` in place of `job` and act on every job with it, in one change. A label that doesn't exist, or that no job has, is refused with a message saying so. |
| BR-LABEL-05 | The editor has a label picker: every label in HA as a chip (always including **Routine**, made in HA on save if it isn't there), tapped to put it on or take it off, and a box for new labels (comma between each; made in HA if they don't exist). Saving sends `labels` only when they changed. |

Linking to shopping and finance is done in HA automations on these events, not in the integration.

## Skip and snooze (BR-SKIP)
| ID | Requirement |
|---|---|
| BR-SKIP-01 | `skip_job` moves a recurring job's due date one interval on without recording it as done. |
| BR-SKIP-02 | Counted from the current due date; if that's today or earlier, from today. |
| BR-SKIP-03 | `snooze_job` pushes the due date out `days` (1–30, default 3), counted from the later of the due date and today. |
| BR-SKIP-04 | Skip, snooze and a set due date (BR-SKIP-06) all set `due_override`; marking the job done clears it, so a recurring job goes back to its schedule and an ad hoc or once-off job to no due date. Changing a job's kind clears it too. |
| BR-SKIP-06 | **Set due date** (`set_due_date` with `date`, or on the job's details): any kind of job is due on that date, earlier or later than its schedule, until it's next done. Today or later, within 10 years. No date goes back to the schedule. A job's own sheet picks the date, with **Back to schedule** (or **No due date**) when one is set. An ad hoc or once-off job's details call it "Due by", and its tile shows it like a recurring job's. |
| BR-SKIP-05 | Recurring jobs only. They're on the job's details (BR-UI-08). They fire `household_management_job_skipped` / `_job_snoozed` with `next_due`. A job in an open session stays in it. |

## Notes (BR-NOTE)
| ID | Requirement |
|---|---|
| BR-NOTE-01 | Each job can have a note (up to 500 characters, line breaks kept), such as which product to use. It shows in full on the details and in the editor, not on the tile. |

## Card (BR-UI)
| ID | Requirement |
|---|---|
| BR-UI-01 | One card, registered automatically. `show: regular` shows the jobs, `show: rooms` the sticky (room) sessions, `show: session` the open sessions (sticky first), `show: suggest` the next job to do in one row (BR-UI-17); the default shows the jobs and any open sessions. `owner: person.x` shows only that person's jobs, going by who's doing it next time, else the owner (BR-JOB-11; `include_unowned: true` adds jobs nobody has), titles the card "<Name>'s jobs" and presets a new job's owner. It must work on a phone in the HA companion app. New jobs come from **＋ Job** in the card header. |
| BR-UI-03 | **The jobs screen**, top to bottom: the search box (BR-UI-14); **By room** / **By due date** (remembered per browser); the Filter button and the label pills (BR-UI-16); the Filter panel when open (BR-UI-05); **Spread them out** when it applies (BR-JOB-02a); then the lanes (BR-UI-10). By room: one section per room (BR-JOB-05). By due date: **Due now** (due, in progress and needed jobs), **Coming up** (any other job due within 7 days) and **Later** (the rest, idle ad hoc and done once-off jobs included). "No jobs match the filter" shows when the filters leave nothing; "Nothing to do here. Nice." when Show hides everything that's left. |
| BR-UI-04 | `show: session`: each open session is a panel with its jobs (tick, take out), done/total, how long ago it started, and planned time against the time available ("~1 h + 1 ? of 1 h 30 min · 30 min spare"). **＋ Add jobs** opens the picker (BR-SES-02), **Rename** changes the name and time, **End session** ends it. **＋ Session** asks whether to stick it to a room, a name (blank for the date or the room) and the time (No limit, 30 min, 1 h, 1½ h, 2 h, 3 h or any 15–720), then opens the picker (not for a room session, which fills over time). A sticky session's panel has a box to type a new task in (BR-SES-14). Session panels list their jobs as rows, not tiles. **Add from the list** on a session's panel shows the jobs list (with its search and filters, whatever the card shows) under a bar saying "Adding to <session> · N jobs" with **Done**: each tile's tick is ＋ to add it, ✓ to take it out again, or greyed (and "In <other session>") if it's in another session. A job's details also offer **＋ <session>** for each open session, or **Take out of <session>**. |
| BR-UI-05 | **The Filter panel.** The Filter button opens it; its count is how many of Show (when not "Show all jobs"), Person, Room, Kind and the label pill are set. Inside: **Show** (BR-UI-13), **Person** (who's doing it next time, else the owner: BR-JOB-11; with Nobody; not on an `owner:` card), **Room** (with No room) and **Kind** (Recurring, Ad hoc, Once-off), then **Clear all** (when anything is set: clears them all, the label pill included, and sets Show to "Show all jobs") and **Collapse all** (BR-UI-09). Every filter applies to both views and every lane. Choices are remembered per browser and per `owner`; the panel itself starts closed. Its lists stay the same elements across redraws, so an open picker on Android doesn't jump. |
| BR-UI-06 | The card is display-first. A tap on a tile's tick ticks the job (or its current stage); a tap on its stage opens the stage checklist; a tap anywhere else on it opens the job's **details**. Nothing else changes a job. The details are read-only: status, schedule and heads-up, next due, last done and by whom, room, who usually does it, estimate (and measured time), the action as a word, stages (ticked ones marked, the current one arrowed; a tap opens the checklist), materials, labels, session and the full note. **Edit** turns the sheet into the editor (with Delete); **Cancel** there goes back to the details, and Save closes the sheet. The editor has the name, action and object, kind, interval, room, owner, estimate, "Needs doing now" for a new ad hoc job, heads-up days (recurring), materials, stages (one per line, "+1d" for a wait), note and labels (BR-LABEL-05). |
| BR-UI-07 | The details use the HA theme's colours: the name large with a status chip (overdue or due today in the error colour, due soon in the warning colour, in progress or needed in the primary colour, up to date or done in the success colour, not needed grey); the schedule under it; the key facts as icon tiles with HA's icons; the stages under a progress bar (done of total); labels as chips in their HA colour and icon; materials as a ticked list; the note last, in a softer box. |
| BR-UI-08 | The details hold the job's actions: the green button bottom right, beside Close and Edit, is **Mark done** (with the timer's time while one runs), or on a staged job the current stage, with **Finish whole job** too; the timer (Start, then the running time with Stop and Cancel; a stale one says it won't be recorded); **Raise** for an idle ad hoc job; **Skip this time** and **Snooze 3 days** for a recurring one, which leave the details open showing the new date; **Set due date** (BR-SKIP-06) for any job; **Next time** with a button per person (BR-JOB-11; tapping the chosen one again clears it); and adding to or taking out of a session (BR-UI-04). A running timer shows "⏱ 12 min" on the tile, counting up every 30 seconds. |
| BR-UI-09 | Sections fold: tap a room header, a lane header, a Due now / Coming up / Later header, or a session's title to hide its jobs (the header keeps its count; a session keeps its bar). **Collapse all** in the Filter panel folds every section shown, and reads **Expand all** once they're all folded. What's folded is remembered per browser, for each `owner` separately; a new browser starts with Later folded. |
| BR-UI-10 | **Lanes.** What passes the filters splits into: **Routines** (jobs that are routines: BR-UI-15), **Projects** (staged jobs that aren't routines), and the rest. By room, each room's section has its routines first under a Routines heading, as outlined tiles, then the rest under **Other jobs** (that heading only when both are there). By due date, the routines are one **Routines** strip at the top, then a **Jobs** heading over the rest (when there are routines or projects). Projects are one section at the bottom in both views. Routines go to-do first, then coming up, then the rest, then done today. The Routines and Projects headers say how many are to do. |
| BR-UI-11 | Every job in the list is a tile, two or more to a row on a phone: a coloured left edge for its status (amber due or in progress, faint amber coming up, blue needed, red overdue, green up to date, greyed green done today, grey not needed); the name (BR-UI-12) on up to two lines with the initial of who's doing it next time, else the owner; one status line ("Due now", "Next Sun 20 Dec", "✓ 8:22am", "Raised 3 days ago", the stage, a hold, a running timer, and the room when the tile isn't under its room's heading); and the tick on the right. An idle ad hoc job has **Raise** in place of the tick; a done once-off job a greyed tick. Note, materials, estimate and labels are on the details only. |
| BR-UI-12 | A tile with an object shows the action as a small word above the object ("CLEAN" over "Oven"); a job with no object shows its full name. |
| BR-UI-13 | **Show** has three choices. **Show all jobs**. **Show all, but routines only when due** (the default in a new browser): routines show only when to do (due, in progress or needed) or done today, so the tick stays visible until tomorrow; other jobs all show. **Show only what's to do**: every job, routine or not, shows only when to do or done today. A room with nothing left to show drops out of the list. |
| BR-UI-14 | A **search box** above the list narrows it as you type: every word typed must appear (any case) in the job's name, action, object, room, owner, next-time person or a label. It works with the filters, isn't in the Filter count, and isn't remembered between visits. It's hidden when there are no jobs. |
| BR-UI-15 | A job is a **routine** when, and only when, it has the HA label **Routine** (any case). How often it repeats doesn't count. The sensor and the card snapshot have `routine`. |
| BR-UI-16 | **Label pills.** Next to the Filter button, every label on any job is a pill in its HA colour. One tap shows only that label's jobs; a second tap shows everything again. Only one label at a time. |
| BR-UI-17 | **Suggest a job** (`show: suggest`, one row for a hub dashboard, no header): "Next" and the job to do now, with its estimate and why it's up ("📋 In <session>", or when it's due). First come the jobs not yet ticked in an open session, due or not (a session is a list of what to do now), ordinary sessions before room sessions; then the rest that are to do (due, needed or in progress). Either way: not waiting on a stage, the signed-in person's (BR-JOB-11) or nobody's, or anyone's on a login with no person; most overdue (or longest raised) first, jobs with no estimate ("time unknown") after. A tap on the job opens its details; **↻** shows the next one, **▶** starts its timer and opens its details, **✓** marks it done (one stage of a staged job, BR-STAGE-05). "Nothing to do. Nice." when there's none. |

## Feature switches (BR-FEAT)

Optional features are tried out behind a switch, then either become part of the integration (the switch goes) or are dropped.

| ID | Requirement |
|---|---|
| BR-FEAT-01 | The integration's **Configure** is one page: a switch for each optional feature, all off to start with, and the **feedback list** (a to-do list entity, `todo.jobs_feedback` unless changed). Saving reloads the integration. |
| BR-FEAT-02 | With every switch off, everything behaves as if the features didn't exist. A switched-off feature's fields stay on the jobs (nothing is deleted) but are ignored and not shown. The card's snapshot lists the features that are on (`features`, id and name), and the card draws a feature's parts only then. |
| BR-FEAT-03 | A feature's actions are always there but refuse while it's off: "<Feature> is switched off. Turn it on under the integration's Configure." |
| BR-FEAT-04 | **Feedback**: `add_feedback` (feature: id or name, or "Feature switches"; note, up to 500 characters) adds a line "<day> <Mon>, <person>: <note>" (the person for the signed-in user, else the user's name, else "Someone"; the note on one line) to the top of that feature's item in the feedback list, adding the item if it isn't there. A feature that doesn't exist, or a feedback list that isn't there, is refused. While any feature is on, the card's header has **Feedback**: pick a switched-on feature or Feature switches, write a note, **Save** ("Thanks, noted"). Ticking an item in the list is up to the household (happy with it); nothing reads it. |

## Undo a Done (BR-UNDO, switch: Undo a Done)

| ID | Requirement |
|---|---|
| BR-UNDO-01 | `undo_done` (job) puts a job back as it was before its last Done, however it was done (the Done button, the card, `complete_job`, a label, `stop_timer` with complete, a session tick, the last stage): when it was last done and by whom, raised, its due date (a skip, snooze or set date included), who's doing it next time, coming-due, the time logged and its session tick. A staged job goes back to its last stage not ticked (as BR-STAGE-11); a done once-off job is needed again and isn't removed. Fires `household_management_job_undone` (job_id, name, room, labels, by). |
| BR-UNDO-02 | A Done can be undone for 24 hours, until the job is done again or one of its stages is ticked, and not after it's been unticked in its session. One level only: after an undo, the Done before it can't be undone. Otherwise `undo_done` is refused. Every Done keeps what it changed, switch on or off. |
| BR-UNDO-03 | With `label` in place of `job`, every job with that label whose Done can still be undone; refused if there's none. |
| BR-UNDO-04 | On the card, a Done's message ("✓ Mop · next Mon, 28 Dec") has **Undo** for 8 seconds, and the job's details have **↩ Undo done** while it can be undone. Switched off: neither shows, and `undo_done` is refused (BR-FEAT-03). |

## Fixed schedules (BR-SCHED, switch: Fixed schedules)

| ID | Requirement |
|---|---|
| BR-SCHED-01 | A recurring job can follow the calendar instead of repeating so many days after it was done: `add_job` / `update_job` take `schedule_rule` (empty goes back to every so many days). A new schedule replaces any set date and counts from the week it was set. Only a recurring job can have one. |
| BR-SCHED-02 | The schedules (RRULE, case ignored): weekly on one or more days, every 1 to 4 weeks (`FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH`); monthly on a day, 1 to 28 or the last (`FREQ=MONTHLY;BYMONTHDAY=1`, `=-1`); monthly on the first to fourth or last weekday (`FREQ=MONTHLY;BYDAY=1SA`, `-1FR`). Anything else is refused ("… isn't a schedule"). The card's editor offers them as **Repeats**: every so many days, on set days of the week (day chips and every 1–4 weeks), on a date each month, or on a weekday each month. |
| BR-SCHED-03 | A schedule sets the job's `every_days` to its usual gap (7 × weeks ÷ days a week, or 30 for monthly), so due soon (BR-JOB-03) and overdue (BR-DUE-07) work as for any recurring job. |
| BR-SCHED-04 | It's next due on the first occurrence after it was last done, but done in its "soon" window before an occurrence, or on the day, counts for that occurrence. Missed occurrences don't pile up: it's due from the first one missed. Never done: the next occurrence from today. Dates are days in HA's time zone, so clock changes don't move them. |
| BR-SCHED-05 | `sensor.<job>` has `schedule_rule` and `schedule_text` ("Every Tue", "Every 2 weeks on Mon, Thu", "Monthly on the 1st", "Monthly on the last day", "Monthly on the first Sat"), which the details show in place of "Weekly". |
| BR-SCHED-06 | A set date, skip or snooze still wins until it's next done (BR-SKIP). Skip moves it to the occurrence after the one due (or after today, if that's past). |
| BR-SCHED-07 | Switched off: the schedule is kept but ignored (the job repeats every `every_days` as before), the attributes and editor fields aren't there, and setting one is refused (BR-FEAT-03). |

## Seasons (BR-SEASON, switch: Seasons)

| ID | Requirement |
|---|---|
| BR-SEASON-01 | A recurring job can be in season only in some months: `add_job` / `update_job` take `active_months` (1–12; none, or all twelve, is all year). The card's editor has twelve month chips. A season can wrap the year end (October to March). |
| BR-SEASON-02 | A due date out of season, a set, skipped or snoozed one included, moves to the 1st of the next month in season (on a fixed schedule, its first occurrence from then). |
| BR-SEASON-03 | Out of season it has no state of its own: it's done until its season comes near. `sensor.<job>` has `active_months`, `in_season` and `season_starts`; the tile says "Back in Oct", and the details "Oct–Mar only". |
| BR-SEASON-04 | Coming-due (BR-DUE-01) fires for the moved date. |
| BR-SEASON-05 | Switched off: the months are kept but ignored, the attributes and editor chips aren't there, and setting them is refused (BR-FEAT-03). |

## APIs for other integrations and cards (BR-API)

| ID | Requirement |
|---|---|
| BR-API-01 | The card's script defines `<household-job-tile>` with `apiVersion` 1 and a static `openJob`, as `docs/CARD_API.md` says. A change that could break a user of it raises the version. |
| BR-API-02 | The tile draws one job (by `job-id`) with the Jobs tab's own tile, `variant="routine"` as a routine; a job it can't find sets `missing` and draws nothing. All tiles on a page share one subscription. |
| BR-API-03 | The tile's tick, Raise and Snooze (`actions="snooze"`, by `snooze-days`, only on a job with a due date) do what the Jobs tab does, and fire `household-job-action` with `{job_id, action, phase}`: `start` on the tap, then `done` or `error`. |
| BR-API-04 | The tile's name opens the Jobs tab's details sheet (with Edit), drawn at the top of the page so the card around the tile can't clip it. |
| BR-API-05 | `openJob(hass, jobId)` opens that sheet without a tile, resolving `true`, or `false` for no such job. |
| BR-API-06 | `docs/INTEGRATION_API.md` (version 1) lists the entities, how to find them, the job and session sensors' attributes, the actions and the events other integrations may rely on; a test fails if any of them goes. |

## Data (NFR)
| ID | Requirement |
|---|---|
| NFR-02 | Data stored by an older version keeps working. |
| NFR-03 | Storage is version 1, minor version 4. Loading minor version 1 data (0.1–0.4) loses nothing: every job becomes recurring with no estimate, durations [], timer null and raised null, and empty `sessions` and `session_log` are added. Tested against storage written by 0.4.0 itself. Older versions can't read newer data safely, so take a backup before upgrading. |
| NFR-04 | Minor version 3 removed room projects. Each room task becomes an idle ad hoc job in its room, keeping its note and last done (a name already used gets " (room task)"). A project becomes its room's sticky session: picked tasks go in, ticked ones as done, the rest raised. The old data is kept under `legacy_rooms`; `room_log` stays but isn't shown. The old room project entities are removed, and a repair issue names them and any automations or scripts using them. Tested against storage written by 0.4.0 and 0.6.0 themselves. |
| NFR-05 | Minor version 4 adds `stage_waits` ([]), `last_started` (null: due dates count from last done until the job is next done) and `last_round` (null) to each job. Fields added since (action, object and the rest) take their defaults on load, with no new minor version. |

## Later / maybe
Reminders to owners, kids' jobs, history and streaks, voice (Assist) intents, per-job raise buttons and timer switches, timer start and stop straight from the list and the session view, a chosen priority order at the top of a session (Suggest a job would follow it).
