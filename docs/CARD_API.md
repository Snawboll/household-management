# Household Management card API, version 1

The small, stable piece of the dashboard card that other cards may use. This file is the
master copy; a card that uses the API may keep its own copy of what it expects. Anything else
in the card (its methods, styles, data and markup) is internal and may change in any release.
A change that could break a user of this API raises `apiVersion` to 2; additions that can't
(a new optional attribute, a new event field) keep 1. Tested in `tests/e2e/api.js` (BR-API).

The integration's entities, actions and events are in [INTEGRATION_API.md](INTEGRATION_API.md).

## What's offered

The card's script (`/household_management/household-management-card.js`, which Household
Management adds to every dashboard) also defines:

### `<household-job-tile>`

One job, drawn by the same code as the Jobs tab's tiles, kept live from Household Management.

| Part | Meaning |
|---|---|
| `static apiVersion` | `1`. |
| `.hass` (property) | Home Assistant's `hass` object. Set it before or after the attributes; set it again when it changes. |
| `job-id` (attribute) | The job's id: the `job_id` attribute of its job sensor. |
| `variant` (attribute, optional) | `routine`: the lighter outlined tile used for routines. |
| `actions` (attribute, optional) | Space-separated extra buttons beside the tick. Version 1 knows `snooze`. Unknown words are ignored. |
| `snooze-days` (attribute, optional) | Days the Snooze button snoozes by, 1 to 30. Default 3, as on the Jobs card. |
| `missing` (attribute, set by the tile) | Present while the job can't be found (not loaded yet, or deleted). The tile then draws nothing. |

Behaviour:

- Tapping the name opens the job's details sheet, the same sheet the Jobs tab opens, with Edit
  and the rest of its actions. A staged job's stage opens its checklist, as on the Jobs tab.
- The tick does what the Jobs tab's tick does (completes the job, or ticks the current stage
  of a staged job), with the same message and Undo (when that switch is on). **Raise** shows
  on an idle ad hoc job, as on the Jobs tab.
- Snooze, when asked for, shows only on a job with a due date (one that repeats has one), as
  a round button left of the tick, and calls `household_management.snooze_job` with `snooze-days`.
- Every action fires a `household-job-action` event from the tile, `bubbles: true,
  composed: true`, with `detail: { job_id, action, phase }`: `action` is `done`, `stage`,
  `raise` or `snooze`; `phase` is `start` when the tap is taken, then `done` or `error` when
  Home Assistant answers.
- Many tiles on one page share one subscription to Household Management.
- Sheets and messages are drawn once per page at the top of the document (in a
  `<household-job-host>` element), so a card that clips its content can't cut them off.

### `HouseholdJobTile.openJob(hass, jobId)` (static)

Opens that job's details sheet on the current page, as the Jobs tab does. Resolves to `true`
once open, or `false` if there's no such job. Usable without any tile on the page.

## Checking for it

```js
const T = customElements.get("household-job-tile");
const ok = T && Math.floor(Number(T.apiVersion)) === 1 && typeof T.openJob === "function";
```

If it's not there (an older Household Management, or the card not loaded yet), fall back to
your own drawing and the job's entity details.
