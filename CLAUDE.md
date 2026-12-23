# Working on this repo

A Home Assistant custom integration (`custom_components/household_management`) with its own
dashboard card. This repo is public: no household details (real names, rooms, jobs) in code,
tests, docs or commit messages. Tests use `person.alex` and `person.sam`.

## The spec comes first

- `docs/REQUIREMENTS.md` is the one spec, of current behaviour. Read the requirements you're
  touching before changing code.
- Before building, say back what you understood the change to be, in the spec's terms, and get
  an OK. Ask when a request could mean two things; don't guess.
- Change the requirement in place in the same commit as the code. No "from 0.x" notes; IDs are
  never reused (retire one by deleting its row).
- Name the IDs a test checks in a comment or case name (`# BR-SKIP-01..05`). `tests/test_traceability.py`
  fails if a requirement has no test and no reason in its `NOT_TESTED`.

## Layout

| File | What's in it |
|---|---|
| `model.py` | Every rule, in plain Python with no HA imports: statuses, due dates, sessions, stages, timers. Most tests are here (`tests/test_model.py`). |
| `manager.py` | HA glue: storage, devices, labels (routine = the Routine label), events, the midnight refresh. |
| `services.py` | Action schemas. `websocket.py` the card's snapshot. `sensor.py`, `button.py`, `todo.py` the entities. |
| `www/household-management-card.js` | The card: one web component, no build step. Filter and lane rules are pure functions near the top (`matchesFilter`, `laneJobs`), exposed as `customElements.get("household-management-card").logic`. |
| `tests/e2e/logic.js` | The card's pure rules, case by case (`tests/test_card_logic.py` runs it). |
| `tests/e2e/drive.js` | The card driven in Chromium against a fake `hass` (`tests/test_card_e2e.py`). Set `HM_SCREENSHOTS=<dir>` for screenshots. |
| `tests/e2e/api.js` | The card API (`<household-job-tile>`, `openJob`) as another card uses it. |

## Checks

```sh
pytest -q -W error::DeprecationWarning   # everything, browser tests included when Node and Playwright are there
ruff check custom_components tests
```

Look at the screenshots after any change to the card.

## Releasing

1. Bump `version` in `manifest.json` and `VERSION` in the card to the same number.
2. Commit, push the branch, then fast-forward `main` to it and push.
3. Installing it on the household's HA (HACS download, restart, check the card resource has `?v=<version>`
   and the log is clean) is done only when the owner asks. Taking a full HA backup is the owner's call.

## Rules

- `docs/INTEGRATION_API.md` and `docs/CARD_API.md` are promises to other integrations and cards (a day planner
  uses both). Don't remove, rename or change the meaning of anything they list without raising their version;
  adding is fine.

- No pull requests unless asked.
- Storage stays minor version 4: new job fields go in `JOB_DEFAULTS`, filled in by `normalise`.
- The card keeps its filter `<select>`s across redraws (see `_render`); replacing one while Android's
  picker is open makes the picker jump.
