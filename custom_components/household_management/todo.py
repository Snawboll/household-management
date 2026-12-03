"""The room project's task list as a standard to-do list (BR-ROOM-03).

Adding and deleting work only while planning; once the project is started the
list is locked and can only be ticked off.
"""

from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseholdConfigEntry
from .entity import ProjectEntity
from .people import person_for_user


async def async_setup_entry(
    hass: HomeAssistant, entry: HouseholdConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RoomProjectList(entry.runtime_data, entry)])


class RoomProjectList(ProjectEntity, TodoListEntity):
    _attr_translation_key = "room_project_list"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, manager, entry) -> None:
        super().__init__(manager, entry, "room_project_list")

    @property
    def todo_items(self) -> list[TodoItem]:
        project = self.model.project
        if project is None:
            return []
        return [
            TodoItem(
                uid=t["id"],
                summary=t["name"],
                status=TodoItemStatus.COMPLETED if t["done"] else TodoItemStatus.NEEDS_ACTION,
            )
            for t in project["tasks"]
        ]

    def _by(self) -> str | None:
        return person_for_user(self.hass, self._context.user_id if self._context else None)

    async def async_create_todo_item(self, item: TodoItem) -> None:
        self.manager.run(lambda m: m.add_task(item.summary or ""))

    async def async_update_todo_item(self, item: TodoItem) -> None:
        by = self._by()

        def apply(m) -> dict | None:
            task = m._require_task(item.uid)
            if item.summary and item.summary != task["name"]:
                m.rename_task(item.uid, item.summary)
            if item.status is not None:
                return m.set_task_done(item.uid, item.status == TodoItemStatus.COMPLETED, by)
            return None

        if self.manager.run(apply):
            self.manager.move_to_next_room()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        def apply(m) -> None:
            for uid in uids:
                m.remove_task(uid)

        self.manager.run(apply)
