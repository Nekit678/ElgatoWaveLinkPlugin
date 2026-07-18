from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .action import Action
from .contracts import ActionDependencies

ActionType = type[Action]

_ACTION_TYPES: dict[str, ActionType] = {}


def register_action(action_uuid: str) -> Callable[[ActionType], ActionType]:
    """Register an Action class for an exact manifest UUID."""

    def decorator(action_type: ActionType) -> ActionType:
        if action_uuid in _ACTION_TYPES:
            raise ValueError(f"Action is already registered: {action_uuid}")
        _ACTION_TYPES[action_uuid] = action_type
        return action_type

    return decorator


def create_action(
    action_uuid: str,
    context: str,
    settings: dict[str, Any],
    dependencies: ActionDependencies,
) -> Action | None:
    action_type = _ACTION_TYPES.get(action_uuid)
    if action_type is None:
        return None
    return action_type(action_uuid, context, settings, dependencies)


def registered_action_uuids() -> frozenset[str]:
    return frozenset(_ACTION_TYPES)
