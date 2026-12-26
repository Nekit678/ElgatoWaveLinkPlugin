"""Wave Link action registrations for the new plugin implementation."""

from mirabox_sdk import ActionRegistry

from .contracts import ActionDependencies

ACTION_REGISTRY: ActionRegistry[ActionDependencies] = ActionRegistry()
register_action = ACTION_REGISTRY.register
