from __future__ import annotations

import logging
from concurrent.futures import Future
from dataclasses import replace
from html import escape
from typing import Any

from mirabox_sdk import Controller, SendToPluginEvent

from ..action_registry import register_action
from ..contracts import MixState, WaveLinkPort
from .level_control import LevelControlAction, LevelDisplayTarget
from .level_control_rendering import (
    image_data_uri,
    mix_icon_svg_at,
    render_level_display_image,
    render_level_key_image,
    resolved_mix_icon_name,
)
from .mix_level_models import (
    GET_MIXES_REQUEST_CODEC,
    MIX_LEVEL_SETTINGS_CODEC,
    MIXES_MESSAGE_CODEC,
    MixesMessage,
    MixLevelSettings,
    MixLevelStyle,
    MixLevelType,
    MixOption,
)

logger = logging.getLogger(__name__)


def _mix_icon(
    mix: MixState | None,
    color: str,
    x: float,
    y: float,
    size: float,
) -> str:
    if mix is not None:
        icon_name = resolved_mix_icon_name(mix.image_name, mix.id, mix.name)
        icon = mix_icon_svg_at(icon_name, color, x, y, size) if icon_name else None
        image_uri = image_data_uri(mix.image) if icon is None else None
        if image_uri is not None:
            return (
                f'  <image xlink:href="{escape(image_uri, quote=True)}"'
                f' x="{x:g}" y="{y:g}" width="{size:g}" height="{size:g}"'
                ' preserveAspectRatio="xMidYMid meet"/>\n'
            )
        if icon is not None:
            return icon

    fallback = mix_icon_svg_at("headphones", color, x, y, size)
    if fallback is not None:
        return fallback
    return (
        f'  <path d="M{x + size * 0.15:g} {y + size * 0.58:g}V{y + size * 0.45:g}'
        f" A{size * 0.35:g} {size * 0.35:g} 0 0 1 {x + size * 0.85:g} {y + size * 0.45:g}"
        f' V{y + size * 0.58:g}" stroke="{color}" stroke-width="4"'
        ' stroke-linecap="round" fill="none"/>\n'
    )


def _render_mix_key_image(
    mix: MixState | None,
    percentage_text: str,
    is_muted: bool,
    control_type: MixLevelType,
) -> str:
    unavailable = ' data-mix-unavailable="true"' if mix is None else ""
    return render_level_key_image(
        _mix_icon(mix, "#F4F5F6", 42, 24, 44),
        percentage_text,
        is_muted,
        control_type,
        root_attributes=unavailable,
        use_xlink=True,
    )


def _render_mix_display_image(
    mix: MixState | None,
    level: float,
    scale_value: float,
    scale_kind: str,
    is_muted: bool,
    *,
    root_attributes: str = "",
    show_volume_marker: bool = False,
) -> str:
    name = mix.name if mix is not None else "Mix unavailable"
    title = name if len(name) <= 18 else f"{name[:17]}…"
    mute_slash = (
        '  <path d="M10 8L40 38" stroke="#D94B5F" stroke-width="3" stroke-linecap="round"/>\n'
        if is_muted
        else ""
    )
    return render_level_display_image(
        title,
        _mix_icon(mix, "#F4F5F6", 9, 7, 32),
        level,
        scale_value,
        scale_kind,
        is_muted,
        mute_slash=mute_slash,
        root_attributes=(
            root_attributes if mix is not None else f'{root_attributes} data-mix-unavailable="true"'
        ),
        show_volume_marker=show_volume_marker,
        use_xlink=True,
    )


@register_action("com.nekit678.wave-link.mix-level")
class MixLevelAction(LevelControlAction[MixLevelSettings, MixState, MixState | None]):
    """Control and display one Wave Link mix's master level."""

    settings_codec = MIX_LEVEL_SETTINGS_CODEC
    _request_name = "getMixes"
    _refresh_operation = "refresh Wave Link mixes"
    _logger = logger

    def _items(self, wave_link: WaveLinkPort) -> tuple[MixState, ...]:
        return wave_link.mixes

    def _refresh_items(self, wave_link: WaveLinkPort) -> Future[tuple[MixState, ...]]:
        return wave_link.refresh_mixes()

    def _add_item_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.add_mix_listener(self._on_mixes_changed)

    def _remove_item_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.remove_mix_listener(self._on_mixes_changed)

    def _add_meter_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.add_mix_meter_listener(self._on_mix_meter_changed)

    def _remove_meter_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.remove_mix_meter_listener(self._on_mix_meter_changed)

    def _decode_requested_controller(self, event: SendToPluginEvent) -> Controller | None:
        return event.decode_message(GET_MIXES_REQUEST_CODEC).controller

    def _on_mixes_changed(self, mixes: tuple[MixState, ...]) -> None:
        self._items_changed(mixes)

    def _on_mix_meter_changed(self, mix_id: str, level: float) -> None:
        self._meter_changed(mix_id, level)

    def _resolve_selection(self, mixes: tuple[MixState, ...]) -> MixState | None:
        if not mixes:
            return None
        if self.settings.mix_id is not None:
            return next((item for item in mixes if item.id == self.settings.mix_id), None)

        mix = mixes[0]
        self.set_settings(replace(self.settings, mix_id=mix.id))
        return mix

    def _is_operable(self, mix: MixState | None) -> bool:
        return mix is not None

    def _display_target(self, mix: MixState | None) -> LevelDisplayTarget:
        if mix is None:
            return LevelDisplayTarget(0.0, True, None, (None,))
        return LevelDisplayTarget(
            mix.level,
            mix.is_muted,
            mix.id,
            (mix.id, mix.name, mix.image, mix.image_name),
        )

    def _render_key_image(
        self,
        mix: MixState | None,
        target: LevelDisplayTarget,
    ) -> str:
        return _render_mix_key_image(
            mix,
            self._configured_percentage_text(mix),
            target.is_muted,
            self.settings.control_type,
        )

    def _render_display_image(
        self,
        mix: MixState | None,
        target: LevelDisplayTarget,
        scale_value: float,
        scale_kind: str,
        *,
        root_attributes: str = "",
        show_volume_marker: bool = False,
    ) -> str:
        return _render_mix_display_image(
            mix,
            target.level,
            scale_value,
            scale_kind,
            target.is_muted,
            root_attributes=root_attributes,
            show_volume_marker=show_volume_marker,
        )

    def _configured_percentage_text(self, mix: MixState | None) -> str:
        if self.settings.control_type is MixLevelType.SET:
            value = self.settings.set_level
        elif (
            self.settings.control_type is MixLevelType.ADJUST
            and self.settings.style is MixLevelStyle.STATIC
        ):
            return f"{self.settings.adjustment * 100:+g}%"
        else:
            value = mix.level if mix is not None else 0.0
        return f"{value * 100:g}%"

    def _toggle_mute_operation(
        self,
        wave_link: WaveLinkPort,
        mix: MixState | None,
    ) -> tuple[Future[Any], str]:
        assert mix is not None
        return wave_link.toggle_mix_mute(mix.id), "toggle mix mute"

    def _set_level_operation(
        self,
        wave_link: WaveLinkPort,
        mix: MixState | None,
    ) -> tuple[Future[Any], str]:
        assert mix is not None
        return (
            wave_link.set_mix_level(
                mix.id,
                self.settings.set_level,
                self.settings.fade_seconds,
            ),
            "set mix level",
        )

    def _adjust_level_operation(
        self,
        wave_link: WaveLinkPort,
        mix: MixState | None,
        adjustment: float,
    ) -> tuple[Future[Any], str]:
        assert mix is not None
        return wave_link.adjust_mix_level(mix.id, adjustment), "adjust mix level"

    def _send_items_to_property_inspector(
        self,
        mixes: tuple[MixState, ...] | None = None,
    ) -> None:
        if mixes is None:
            wave_link = self._wave_link
            mixes = wave_link.mixes if wave_link is not None else ()
        self._send_property_inspector_message(
            MixesMessage(
                mixes=tuple(MixOption(id=mix.id, name=mix.name) for mix in mixes),
                selected_mix_id=self.settings.mix_id or "",
            ),
            MIXES_MESSAGE_CODEC,
        )
