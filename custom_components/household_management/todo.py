"""The room project as a standard to-do list.

While planning, adding an item adds it to the room's list and picks it; deleting
unpicks it. Once started the project can't change: items can only be ticked, and
anything added goes on the room's list for its next turn (BR-ROOM-02/04).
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
        TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
        | TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, manager, entry) -> None:
        super().__init__(manager, entry, "room_project_list")

    @property
    def todo_items(self) -> list[TodoItem]:
        project = self.model.describe_project()
        if project is None:
            return []
        return [
            TodoItem(
                uid=t["id"],
                summary=t["name"],
                description=t.get("note") or None,
                status=TodoItemStatus.COMPLETED if t["done"] else TodoItemStatus.NEEDS_ACTION,
            )
            for t in project["tasks"]
        ]

    def _by(self) -> str | None:
        return person_for_user(self.hass, self._context.user_id if self._context else None)

    async def async_create_todo_item(self, item: TodoItem) -> None:
        self.manager.run(lambda m: m.add_room_task(None, item.summary or "", item.description))

    async def async_update_todo_item(self, item: TodoItem) -> None:
        by = self._by()

        def apply(m) -> None:
            task = m.require_room_task(item.uid)
            if item.summary and item.summary != task["name"]:
                m.rename_room_task(item.uid, item.summary)
            if item.description is not None and item.description != task.get("note", ""):
                m.rename_room_task(item.uid, note=item.description)
            if item.status is not None:
                m.set_task_done(item.uid, item.status == TodoItemStatus.COMPLETED, by)

        self.manager.run(apply)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        def apply(m) -> None:
            for uid in uids:
                m.select_task(uid, False)

        self.manager.run(apply)
