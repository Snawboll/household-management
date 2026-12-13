"""Each open session as a standard to-do list (BR-SES-01, BR-SES-11): ticking an item
marks the job done, unticking puts it back; adding an item by a job's name puts that
job in the session (in a sticky session a new name makes a once-off job in its room,
BR-SES-14); deleting an item takes the job out of the session.
"""

from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseholdConfigEntry
from .entity import SessionEntity, async_setup_session_platform
from .people import person_for_user


async def async_setup_entry(
    hass: HomeAssistant, entry: HouseholdConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_setup_session_platform(hass, entry, entry.runtime_data, async_add_entities, SessionList)


class SessionList(SessionEntity, TodoListEntity):
    _attr_translation_key = "session_list"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, manager, session_id: str) -> None:
        super().__init__(manager, session_id, "todo", f"{manager.entry_id}_session_{session_id}_list")

    @property
    def todo_items(self) -> list[TodoItem]:
        session = self.session
        if session is None:
            return []
        return [
            TodoItem(
                uid=j["id"],
                summary=j["name"],
                description=j.get("note") or None,
                status=TodoItemStatus.COMPLETED if j["done"] else TodoItemStatus.NEEDS_ACTION,
            )
            for j in self.model.describe_session(session)["jobs"]
        ]

    def _by(self) -> str | None:
        return person_for_user(self.hass, self._context.user_id if self._context else None)

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Adding an item picks the job of that name. Only a sticky session makes a new
        (once-off) job for a name it doesn't know."""
        self.manager.run(lambda m: m.add_to_session([item.summary or ""], self.session_id))

    async def async_update_todo_item(self, item: TodoItem) -> None:
        by = self._by()

        def apply(m) -> None:
            job = m.require_job(item.uid)
            if item.summary and item.summary != job["name"]:
                raise ServiceValidationError("Rename the job itself, not its place in a session")
            if item.status is not None:
                m.set_session_job(item.uid, item.status == TodoItemStatus.COMPLETED, by=by)

        self.manager.run(apply)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        def apply(m) -> None:
            for uid in uids:
                m.remove_from_session(uid)

        self.manager.run(apply)
