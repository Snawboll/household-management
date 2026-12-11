"""The room project as a standard to-do list.

While planning, adding an item adds it to the room's list and picks it; deleting
unpicks it. Once started the project can't change: items can only be ticked, and
anything added goes on the room's list for its next turn (BR-ROOM-02/04).

Each open session is a to-do list too (BR-SES-01): ticking an item marks the job
done, unticking puts it back; adding an item by a job's name puts that job in the
session; deleting an item takes the job out of the session.
"""

from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseholdConfigEntry
from .entity import ProjectEntity, SessionEntity, async_setup_session_platform
from .people import person_for_user


async def async_setup_entry(
    hass: HomeAssistant, entry: HouseholdConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RoomProjectList(entry.runtime_data, entry)])
    async_setup_session_platform(hass, entry, entry.runtime_data, async_add_entities, SessionList)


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
        """Adding an item picks the job of that name; there's no making jobs here."""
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
