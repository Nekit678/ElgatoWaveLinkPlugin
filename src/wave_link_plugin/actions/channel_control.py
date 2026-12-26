from __future__ import annotations

import logging
from concurrent.futures import Future
from dataclasses import replace
from html import escape
from typing import Any

from mirabox_sdk import Controller, SendToPluginEvent

from ..action_registry import register_action
from ..contracts import ChannelMixState, ChannelState, WaveLinkPort
from .channel_control_models import (
    ALL_MIX_ID,
    CHANNEL_CONTROL_SETTINGS_CODEC,
    CHANNELS_MESSAGE_CODEC,
    GET_CHANNELS_REQUEST_CODEC,
    ChannelControlSettings,
    ChannelControlStyle,
    ChannelControlType,
    ChannelOption,
    ChannelsMessage,
    MixOption,
)
from .level_control import LevelControlAction, LevelDisplayTarget
from .level_control_rendering import (
    image_data_uri as _image_data_uri,
)
from .level_control_rendering import (
    mix_icon_svg_at as _mix_icon_svg_at,
)
from .level_control_rendering import (
    render_level_display_image,
    render_level_key_image,
)
from .level_control_rendering import (
    resolved_mix_icon_name as _resolved_mix_icon_name,
)

logger = logging.getLogger(__name__)

ChannelSelection = tuple[ChannelState | None, ChannelMixState | None]


def _mix_icon_svg(image_name: str, color: str) -> str | None:
    return _mix_icon_svg_at(image_name, color, 21, 85, 28)


def _render_channel_mix_image(
    channel_image: str | None,
    mix_image: str | None,
    mix_image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
    level: float,
    is_muted: bool,
    percentage_text: str | None = None,
    control_type: ChannelControlType = ChannelControlType.MUTE,
    *,
    root_attributes: str = "",
) -> str:
    channel_image_uri = _image_data_uri(channel_image)
    if channel_image_uri is None:
        channel_icon = (
            '  <path d="M42 43H54L70 30V76L54 63H42V43Z" fill="#E8EAED"/>\n'
            '  <path d="M79 42C87 50 87 59 79 67" stroke="#E8EAED"'
            ' stroke-width="5" stroke-linecap="round"/>\n'
        )
    else:
        channel_icon = (
            f'  <image xlink:href="{escape(channel_image_uri, quote=True)}"'
            ' x="37" y="20" width="54" height="54"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )

    detail_color = "#FF3C4E" if is_muted else "#C7C9CC"
    icon_name = _resolved_mix_icon_name(mix_image_name, mix_id, mix_name)
    mix_icon = _mix_icon_svg(icon_name, detail_color) if icon_name else None
    mix_image_uri = _image_data_uri(mix_image) if mix_icon is None else None
    if mix_icon is None:
        if mix_image_uri is None:
            mix_icon = (
                f'  <path d="M22 101V97C22 89 28 84 35 84C42 84 48 89 48 97V101"'
                f' stroke="{detail_color}" stroke-width="4" stroke-linecap="round"/>\n'
                f'  <path d="M22 98V108M48 98V108" stroke="{detail_color}"'
                ' stroke-width="5" stroke-linecap="round"/>\n'
            )
        else:
            mix_icon = (
                f'  <image xlink:href="{escape(mix_image_uri, quote=True)}"'
                ' x="21" y="85" width="28" height="28"'
                ' preserveAspectRatio="xMidYMid meet"/>\n'
            )

    if percentage_text is None:
        percentage_text = f"{int(max(0.0, min(1.0, level)) * 100 + 0.5)}%"
    return render_level_key_image(
        channel_icon,
        percentage_text,
        is_muted,
        control_type,
        secondary_icon=mix_icon,
        use_xlink=True,
        percentage_x=106,
        percentage_anchor="end",
        unmuted_detail_color="#C7C9CC",
        root_attributes=root_attributes,
    )


def _render_dial_card_image(
    channel_image: str | None,
    channel_name: str,
    mix_image: str | None,
    mix_image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
    level: float,
    scale_value: float,
    scale_kind: str,
    is_muted: bool,
    *,
    root_attributes: str = "",
    show_volume_marker: bool = False,
) -> str:
    channel_image_uri = _image_data_uri(channel_image)
    if channel_image_uri is None:
        channel_icon = (
            '  <rect x="9" y="7" width="32" height="32" rx="5" fill="#D83A9D"/>\n'
            '  <path d="M22 29V17.5L33 15.5V26" stroke="#17191D"'
            ' stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>\n'
            '  <circle cx="19.5" cy="30" r="3.6" fill="#17191D"/>\n'
            '  <circle cx="30.5" cy="27" r="3.6" fill="#17191D"/>\n'
        )
    else:
        channel_icon = (
            f'  <image xlink:href="{escape(channel_image_uri, quote=True)}"'
            ' x="9" y="7" width="32" height="32" rx="5"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )

    detail_color = "#D94B5F" if is_muted else "#D9DADD"
    icon_name = _resolved_mix_icon_name(mix_image_name, mix_id, mix_name)
    mix_icon = (
        _mix_icon_svg_at(icon_name, detail_color, 161, 8, 30) if icon_name is not None else None
    )
    mix_image_uri = _image_data_uri(mix_image) if mix_icon is None else None
    if mix_icon is None and mix_image_uri is not None:
        mix_icon = (
            f'  <image xlink:href="{escape(mix_image_uri, quote=True)}"'
            ' x="161" y="8" width="30" height="30"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )
    if mix_icon is None:
        mix_icon = _mix_icon_svg_at("mixes", detail_color, 161, 8, 30) or ""

    title = channel_name if len(channel_name) <= 16 else f"{channel_name[:15]}…"
    mute_slash = (
        '  <path d="M162 9L190 37" stroke="#D94B5F" stroke-width="3" stroke-linecap="round"/>\n'
        if is_muted
        else ""
    )
    return render_level_display_image(
        title,
        channel_icon,
        level,
        scale_value,
        scale_kind,
        is_muted,
        trailing_icon=mix_icon,
        mute_slash=mute_slash,
        title_clip_width=108,
        root_attributes=root_attributes,
        show_volume_marker=show_volume_marker,
        use_xlink=True,
    )


def _render_touchbar_image(
    channel_image: str | None,
    channel_name: str,
    mix_image: str | None,
    mix_image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
    level: float,
    level_meter: float,
    is_muted: bool,
    style: ChannelControlStyle,
) -> str:
    if style is ChannelControlStyle.LEVEL_METER:
        scale_mode = "meter"
        scale_value = level_meter
    elif style is ChannelControlStyle.VOLUME_SLIDER:
        scale_mode = "volume"
        scale_value = level
    else:
        scale_mode = "combined"
        scale_value = level_meter
    scale_kind = "volume" if scale_mode == "volume" else "meter"
    return _render_dial_card_image(
        channel_image,
        channel_name,
        mix_image,
        mix_image_name,
        mix_id,
        mix_name,
        level,
        scale_value,
        scale_kind,
        is_muted,
        root_attributes=f' data-touchbar="true" data-scale-mode="{scale_mode}"',
        show_volume_marker=scale_mode == "combined",
    )


@register_action(
    "com.nekit678.wave-link.channel-control", settings_codec=CHANNEL_CONTROL_SETTINGS_CODEC
)
class ChannelControlAction(
    LevelControlAction[ChannelControlSettings, ChannelState, ChannelSelection]
):
    """Control and display one Wave Link channel's state within a mix."""

    _request_name = "getChannels"
    _refresh_operation = "refresh Wave Link channels"
    _logger = logger

    def _items(self, wave_link: WaveLinkPort) -> tuple[ChannelState, ...]:
        return wave_link.channels

    def _refresh_items(self, wave_link: WaveLinkPort) -> Future[tuple[ChannelState, ...]]:
        return wave_link.refresh_channels()

    def _add_item_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.add_channel_listener(self._on_channels_changed)

    def _remove_item_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.remove_channel_listener(self._on_channels_changed)

    def _add_meter_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.add_channel_meter_listener(self._on_channel_meter_changed)

    def _remove_meter_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.remove_channel_meter_listener(self._on_channel_meter_changed)

    def _decode_requested_controller(self, event: SendToPluginEvent) -> Controller | None:
        return event.decode_message(GET_CHANNELS_REQUEST_CODEC).controller

    def _on_channels_changed(self, channels: tuple[ChannelState, ...]) -> None:
        self._items_changed(channels)

    def _on_channel_meter_changed(
        self,
        channel_id: str,
        mix_id: str | None,
        level: float,
    ) -> None:
        self._meter_changed((channel_id, mix_id), level)

    def _resolve_selection(self, channels: tuple[ChannelState, ...]) -> ChannelSelection:
        if not channels:
            return None, None

        if self.settings.channel_id is None:
            channel = channels[0]
        else:
            channel = next(
                (item for item in channels if item.id == self.settings.channel_id),
                None,
            )
        if channel is None:
            return None, None

        if self.settings.mix_id == ALL_MIX_ID:
            channel_mix = None
            selected_mix_id = ALL_MIX_ID
        elif self.settings.mix_id is None:
            channel_mix = channel.mixes[0] if channel.mixes else None
            selected_mix_id = channel_mix.id if channel_mix is not None else None
        else:
            channel_mix = next(
                (item for item in channel.mixes if item.id == self.settings.mix_id),
                None,
            )
            selected_mix_id = self.settings.mix_id

        settings = replace(
            self.settings,
            channel_id=channel.id,
            mix_id=selected_mix_id,
        )
        if settings != self.settings:
            self.set_settings(settings)
        return channel, channel_mix

    def _is_operable(self, selection: ChannelSelection) -> bool:
        channel, channel_mix = selection
        return channel is not None and (
            channel_mix is not None or self.settings.mix_id == ALL_MIX_ID
        )

    def _display_target(self, selection: ChannelSelection) -> LevelDisplayTarget:
        channel, channel_mix = selection
        if channel is None:
            return LevelDisplayTarget(0.0, True, None, (None, "Wave Link", None, None, None, None))
        meter_key = (channel.id, channel_mix.id if channel_mix is not None else None)
        if self.settings.mix_id == ALL_MIX_ID:
            return LevelDisplayTarget(
                channel.level,
                channel.is_muted,
                meter_key,
                (channel.image, channel.name, None, ALL_MIX_ID, ALL_MIX_ID, "All"),
            )
        if channel_mix is None:
            return LevelDisplayTarget(
                0.0,
                True,
                meter_key,
                (channel.image, channel.name, None, None, None, None),
            )
        return LevelDisplayTarget(
            channel_mix.level,
            channel_mix.is_muted,
            meter_key,
            (
                channel.image,
                channel.name,
                channel_mix.image,
                channel_mix.image_name,
                channel_mix.id,
                channel_mix.name,
            ),
        )

    def _render_key_image(
        self,
        selection: ChannelSelection,
        target: LevelDisplayTarget,
    ) -> str:
        channel, channel_mix = selection
        if channel is None:
            channel_image = None
            mix_image = None
            mix_image_name = None
            mix_id = None
            mix_name = None
        elif self.settings.mix_id == ALL_MIX_ID:
            channel_image = channel.image
            mix_image = None
            mix_image_name = ALL_MIX_ID
            mix_id = ALL_MIX_ID
            mix_name = "All"
        else:
            channel_image = channel.image
            mix_image = channel_mix.image if channel_mix is not None else None
            mix_image_name = channel_mix.image_name if channel_mix is not None else None
            mix_id = channel_mix.id if channel_mix is not None else None
            mix_name = channel_mix.name if channel_mix is not None else None
        return _render_channel_mix_image(
            channel_image,
            mix_image,
            mix_image_name,
            mix_id,
            mix_name,
            target.level,
            target.is_muted,
            self._configured_percentage_text(),
            self.settings.control_type,
            root_attributes=self._unavailable_attributes(selection),
        )

    def _render_display_image(
        self,
        selection: ChannelSelection,
        target: LevelDisplayTarget,
        scale_value: float,
        scale_kind: str,
        *,
        root_attributes: str = "",
        show_volume_marker: bool = False,
    ) -> str:
        channel, channel_mix = selection
        if channel is None:
            name = "Channel unavailable"
            channel_image = None
            mix_image = None
            mix_image_name = None
            mix_id = None
            mix_name = None
        elif self.settings.mix_id == ALL_MIX_ID:
            name = channel.name
            channel_image = channel.image
            mix_image = None
            mix_image_name = ALL_MIX_ID
            mix_id = ALL_MIX_ID
            mix_name = "All"
        else:
            name = channel.name if channel_mix is not None else "Mix unavailable"
            channel_image = channel.image
            mix_image = channel_mix.image if channel_mix is not None else None
            mix_image_name = channel_mix.image_name if channel_mix is not None else None
            mix_id = channel_mix.id if channel_mix is not None else None
            mix_name = channel_mix.name if channel_mix is not None else None
        return _render_dial_card_image(
            channel_image,
            name,
            mix_image,
            mix_image_name,
            mix_id,
            mix_name,
            target.level,
            scale_value,
            scale_kind,
            target.is_muted,
            root_attributes=f"{root_attributes}{self._unavailable_attributes(selection)}",
            show_volume_marker=show_volume_marker,
        )

    def _unavailable_attributes(self, selection: ChannelSelection) -> str:
        channel, channel_mix = selection
        if channel is None:
            return ' data-channel-unavailable="true"'
        if channel_mix is None and self.settings.mix_id != ALL_MIX_ID:
            return ' data-mix-unavailable="true"'
        return ""

    def _configured_percentage_text(self) -> str | None:
        if self.settings.control_type is ChannelControlType.SET:
            return f"{self.settings.set_level * 100:g}%"
        if (
            self.settings.control_type is ChannelControlType.ADJUST
            and self.settings.style is ChannelControlStyle.STATIC
        ):
            return f"{self.settings.adjustment * 100:g}%"
        return None

    def _toggle_mute_operation(
        self,
        wave_link: WaveLinkPort,
        selection: ChannelSelection,
    ) -> tuple[Future[Any], str]:
        channel, channel_mix = selection
        assert channel is not None
        if channel_mix is None:
            return wave_link.toggle_channel_mute(channel.id), "toggle channel mute"
        return (
            wave_link.toggle_channel_mix_mute(channel.id, channel_mix.id),
            "toggle channel mix mute",
        )

    def _set_level_operation(
        self,
        wave_link: WaveLinkPort,
        selection: ChannelSelection,
    ) -> tuple[Future[Any], str]:
        channel, channel_mix = selection
        assert channel is not None
        if channel_mix is None:
            return (
                wave_link.set_channel_level(
                    channel.id,
                    self.settings.set_level,
                    self.settings.fade_seconds,
                ),
                "set channel level",
            )
        return (
            wave_link.set_channel_mix_level(
                channel.id,
                channel_mix.id,
                self.settings.set_level,
                self.settings.fade_seconds,
            ),
            "set channel mix level",
        )

    def _adjust_level_operation(
        self,
        wave_link: WaveLinkPort,
        selection: ChannelSelection,
        adjustment: float,
    ) -> tuple[Future[Any], str]:
        channel, channel_mix = selection
        assert channel is not None
        if channel_mix is None:
            return (
                wave_link.adjust_channel_level(channel.id, adjustment),
                "adjust channel level",
            )
        return (
            wave_link.adjust_channel_mix_level(channel.id, channel_mix.id, adjustment),
            "adjust channel mix level",
        )

    def _send_items_to_property_inspector(
        self,
        channels: tuple[ChannelState, ...] | None = None,
    ) -> None:
        if channels is None:
            wave_link = self._wave_link
            channels = wave_link.channels if wave_link is not None else ()
        self._send_property_inspector_message(
            ChannelsMessage(
                channels=tuple(
                    ChannelOption(
                        id=channel.id,
                        name=channel.name,
                        mixes=(
                            MixOption(id=ALL_MIX_ID, name="All"),
                            *(
                                MixOption(id=channel_mix.id, name=channel_mix.name)
                                for channel_mix in channel.mixes
                            ),
                        ),
                    )
                    for channel in channels
                ),
                selected_channel_id=self.settings.channel_id or "",
                selected_mix_id=self.settings.mix_id or "",
            ),
            CHANNELS_MESSAGE_CODEC,
        )
