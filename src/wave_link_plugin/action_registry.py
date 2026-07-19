"""Wave Link action registrations backed by the reusable SDK registry."""

from __future__ import annotations

from typing import Any

from mirabox_sdk import Action, ActionRegistry, JsonObject

from .contracts import ActionDependencies

ACTION_REGISTRY: ActionRegistry[ActionDependencies] = ActionRegistry()
register_action = ACTION_REGISTRY.register


def create_action(
    action_uuid: str,
    context: str,
    settings: JsonObject,
    dependencies: ActionDependencies,
) -> Action[Any, ActionDependencies] | None:
    """Create a Wave Link action through the plugin-owned registry."""

    return ACTION_REGISTRY.create(action_uuid, context, settings, dependencies)


def registered_action_uuids() -> frozenset[str]:
    return ACTION_REGISTRY.action_uuids
