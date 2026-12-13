"""Each job's Done button (BR-JOB-02, BR-ADHOC-02). On a job with stages it ticks the
current stage (BR-STAGE-05). There's deliberately no per-job raise button: raising is
on the card for now (spec section 6.1)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseholdConfigEntry
from .entity import JobEntity, async_setup_job_platform
from .people import person_for_user


async def async_setup_entry(
    hass: HomeAssistant, entry: HouseholdConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_setup_job_platform(
        hass, entry, entry.runtime_data, async_add_entities, lambda m, j: [JobDoneButton(m, j)]
    )


class JobDoneButton(JobEntity, ButtonEntity):
    _attr_translation_key = "done"

    def __init__(self, manager, job_id: str) -> None:
        super().__init__(manager, job_id, "done")

    async def async_press(self) -> None:
        user_id = self._context.user_id if self._context else None
        by = person_for_user(self.hass, user_id)
        self.manager.run(lambda m: m.complete_stage(self.job_id, by))
