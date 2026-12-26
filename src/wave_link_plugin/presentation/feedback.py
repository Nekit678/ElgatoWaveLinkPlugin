"""Compute level-control feedback from resolved targets and per-action settings."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Literal, TypeAlias

from ..domain.models import (
    ALL_MIX_ID,
    ChannelMixState,
    ChannelState,
    LevelControlType,
    MixState,
    OutputState,
)

TargetKind: TypeAlias = Literal["channel", "mix", "output"]
MeterKey: TypeAlias = str | tuple[str, str | None]
ScaleKind: TypeAlias = Literal["meter", "volume"]


class LevelControlStyle(StrEnum):
    STATIC = "static"
    DYNAMIC = "dynamic"
    LEVEL_METER_AND_VOLUME_SLIDER = "level-meter-and-volume-slider"
    LEVEL_METER = "level-meter"
    VOLUME_SLIDER = "volume-slider"


@dataclass(frozen=True, slots=True)
class MixIcon:
    id: str
    name: str
    image: str | None = None
    image_name: str | None = None


@dataclass(frozen=True, slots=True)
class LevelDisplayTarget:
    """Only the selected audio object contributes to the visible state."""

    kind: TargetKind
    title: str
    level: float
    is_muted: bool
    meter_key: MeterKey | None
    channel_image: str | None = None
    mix_icon: MixIcon | None = None
    unavailable: TargetKind | None = None
    output_device_id: str | None = None

    @property
    def meter_source(self) -> tuple[str | None, MeterKey | None]:
        # Meter events carry only the output ID, which can repeat across devices.
        return self.output_device_id, self.meter_key

    @property
    def state(self) -> int:
        return int(self.is_muted)

    @property
    def volume_percent(self) -> int:
        return int(self.level * 100 + 0.5)

    @property
    def artwork_key(self) -> tuple[object, ...]:
        return self.kind, self.channel_image, self.mix_icon, self.is_muted, self.unavailable


def channel_target(
    channel: ChannelState | None,
    channel_mix: ChannelMixState | None,
    *,
    all_mixes: bool = False,
) -> LevelDisplayTarget:
    """Distinguish a missing saved mix from an explicit whole-channel selection."""
    if channel is None:
        return LevelDisplayTarget(
            "channel", "Channel unavailable", 0.0, True, None, unavailable="channel"
        )
    if all_mixes:
        return LevelDisplayTarget(
            "channel",
            channel.name,
            channel.level,
            channel.is_muted,
            (channel.id, None),
            channel_image=channel.image,
            mix_icon=MixIcon(ALL_MIX_ID, "All", image_name=ALL_MIX_ID),
        )
    if channel_mix is None:
        return LevelDisplayTarget(
            "channel",
            "Mix unavailable",
            0.0,
            True,
            None,
            channel_image=channel.image,
            unavailable="mix",
        )
    return LevelDisplayTarget(
        "channel",
        channel.name,
        channel_mix.level,
        channel_mix.is_muted,
        (channel.id, channel_mix.id),
        channel_image=channel.image,
        mix_icon=MixIcon(
            channel_mix.id, channel_mix.name, channel_mix.image, channel_mix.image_name
        ),
    )


def mix_target(mix: MixState | None) -> LevelDisplayTarget:
    if mix is None:
        return LevelDisplayTarget("mix", "Mix unavailable", 0.0, True, None, unavailable="mix")
    return LevelDisplayTarget(
        "mix",
        mix.name,
        mix.level,
        mix.is_muted,
        mix.id,
        mix_icon=MixIcon(mix.id, mix.name, mix.image, mix.image_name),
    )


def output_target(output: OutputState | None) -> LevelDisplayTarget:
    if output is None:
        return LevelDisplayTarget(
            "output", "Output unavailable", 0.0, True, None, unavailable="output"
        )
    return LevelDisplayTarget(
        "output",
        output.name,
        output.level,
        output.is_muted,
        output.output_id,
        output_device_id=output.device_id,
    )


@dataclass(frozen=True, slots=True)
class KeyFeedback:
    target: LevelDisplayTarget
    control_type: LevelControlType
    percentage_text: str

    @property
    def cache_key(self) -> tuple[object, ...]:
        return self.target.artwork_key, self.control_type, self.percentage_text


def key_feedback(
    target: LevelDisplayTarget,
    *,
    control_type: LevelControlType = LevelControlType.MUTE,
    set_level: float = 1.0,
    adjustment: float = 0.01,
    style: LevelControlStyle = LevelControlStyle.STATIC,
) -> KeyFeedback:
    # Channel keys use whole percentages and omit the plus sign on positive steps.
    if control_type is LevelControlType.SET:
        text = f"{set_level * 100:g}%"
    elif control_type is LevelControlType.ADJUST and style is LevelControlStyle.STATIC:
        step = adjustment * 100
        text = f"{step:g}%" if target.kind == "channel" else f"{step:+g}%"
    elif target.kind == "channel":
        text = f"{target.volume_percent}%"
    else:
        text = f"{target.level * 100:g}%"
    return KeyFeedback(target, control_type, text)


@dataclass(frozen=True, slots=True)
class DisplayFeedback:
    target: LevelDisplayTarget
    title: str
    scale_kind: ScaleKind
    scale_value: float
    touchbar_mode: Literal["meter", "volume", "combined"] | None

    @property
    def cache_key(self) -> tuple[object, ...]:
        return (
            self.target.artwork_key,
            self.title,
            self.target.volume_percent,
            self.scale_kind,
            round(self.scale_value, 2),
            self.touchbar_mode,
        )


def display_feedback(
    target: LevelDisplayTarget,
    *,
    style: LevelControlStyle = LevelControlStyle.STATIC,
    level_meter: float = 0.0,
    volume_preview: bool = False,
    touchbar: bool = False,
) -> DisplayFeedback:
    """Use a temporary volume scale on an encoder and a permanent marker on Touch Bar."""
    combined = style not in {LevelControlStyle.LEVEL_METER, LevelControlStyle.VOLUME_SLIDER}
    show_volume = style is LevelControlStyle.VOLUME_SLIDER or (
        combined and volume_preview and not touchbar
    )
    scale_kind: ScaleKind = "volume" if show_volume else "meter"
    meter = max(0.0, min(1.0, level_meter)) if isfinite(level_meter) else 0.0
    limit = 16 if target.kind == "channel" else 18
    title = target.title if len(target.title) <= limit else f"{target.title[: limit - 1]}…"
    return DisplayFeedback(
        target=target,
        title=title,
        scale_kind=scale_kind,
        scale_value=target.level if show_volume else meter,
        touchbar_mode=("combined" if combined else scale_kind) if touchbar else None,
    )
