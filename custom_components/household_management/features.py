"""Optional features, each behind an on/off switch in Configure (BR-FEAT).

A feature is tried out with its switch, then either becomes part of the integration
(its switch goes) or is dropped. Everything ships off: with every switch off the
integration behaves as it did before the feature existed. No HA imports here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    name: str  # also the feature's item in the feedback list
    description: str


FEATURES: dict[str, Feature] = {
    "undo": Feature("Undo a Done", "Put a job back if it was marked done by mistake (BR-UNDO)."),
    "fixed_schedule": Feature("Fixed schedules", "A recurring job on set days, like every Tuesday (BR-SCHED)."),
    "seasons": Feature("Seasons", "A recurring job only in some months, like October to March (BR-SEASON)."),
}

# The feedback item for the switches themselves (BR-FEAT-04).
SWITCHES_ITEM = "Feature switches"

CONF_FEATURES = "features"
CONF_FEEDBACK_LIST = "feedback_list"
DEFAULT_FEEDBACK_LIST = "todo.jobs_feedback"


def features_on(options: dict) -> frozenset[str]:
    """The switched-on features in a config entry's options, ignoring unknown ids."""
    return frozenset(f for f in options.get(CONF_FEATURES, []) if f in FEATURES)


def feedback_item(feature: str) -> str:
    """The feedback list item for a feature id or name (case ignored)."""
    key = feature.strip().casefold()
    if key in (SWITCHES_ITEM.casefold(), "switches", "feature_switches"):
        return SWITCHES_ITEM
    for fid, f in FEATURES.items():
        if key in (fid, f.name.casefold()):
            return f.name
    raise ValueError(feature)


def feedback_line(day: str, who: str, note: str, description: str | None) -> str:
    """A note added at the top of an item's description, one line each, newest first."""
    line = f"{day}, {who}: {' '.join(note.split())}"
    return f"{line}\n{description}" if description else line
