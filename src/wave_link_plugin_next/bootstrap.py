"""Assemble the registered actions and their shared Wave Link service."""

from __future__ import annotations

from mirabox_sdk import (
    PluginLaunchArguments,
    StreamDockApplication,
    create_stream_dock_application,
)

from . import actions as _actions  # noqa: F401
from .action_registry import ACTION_REGISTRY
from .contracts import ActionDependencies
from .infrastructure.wave_link.service import WaveLinkService

__all__ = ["ACTION_REGISTRY", "build_application"]


def build_application(launch_arguments: PluginLaunchArguments) -> StreamDockApplication:
    wave_link = WaveLinkService()
    return create_stream_dock_application(
        launch_arguments,
        action_factory=ACTION_REGISTRY,
        action_dependencies_factory=lambda ctx: ActionDependencies(ctx.stream_dock, wave_link),
        services=(wave_link,),
    )
