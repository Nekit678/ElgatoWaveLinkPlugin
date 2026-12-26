"""Immutable snapshots of controllable Wave Link audio objects."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from .levels import validate_level

ALL_MIX_ID = "all"
ALL_SOUNDS = "all"
UNCATEGORIZED = "uncategorized"


class SoundboardMode(StrEnum):
    PLAY = "play"
    SHUFFLE = "shuffle"


@dataclass(frozen=True, slots=True)
class SoundState:
    id: str
    name: str
    category_id: str | None = None
    image: str | None = None
    is_playing: bool = False
    progress: float | None = None
    is_user_image: bool = False


@dataclass(frozen=True, slots=True)
class SoundCategoryState:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class SoundboardState:
    """An empty library is distinct from a missing or unsupported connection."""

    status: Literal["loading", "ready", "unsupported", "error"] = "loading"
    sounds: tuple[SoundState, ...] = ()
    categories: tuple[SoundCategoryState, ...] = ()


class LevelControlType(StrEnum):
    """Operations available to a level control."""

    MUTE = "mute"
    SET = "set"
    ADJUST = "adjust"


def _validate_audio_state(level: float, is_muted: bool) -> None:
    validate_level(level)
    if not isinstance(is_muted, bool):
        raise TypeError("is_muted must be a boolean")


@dataclass(frozen=True, slots=True)
class ChannelMixState:
    """One channel's contribution to the mix identified by id."""

    id: str
    name: str
    level: float
    is_muted: bool
    image: str | None = None
    image_name: str | None = None

    def __post_init__(self) -> None:
        _validate_audio_state(self.level, self.is_muted)


@dataclass(frozen=True, slots=True)
class ChannelState:
    """Global channel controls and the ordered mix states for this channel."""

    id: str
    name: str
    is_muted: bool
    image: str | None = None
    mixes: tuple[ChannelMixState, ...] = ()
    level: float = 0.0

    def __post_init__(self) -> None:
        _validate_audio_state(self.level, self.is_muted)
        if not isinstance(self.mixes, tuple) or not all(
            isinstance(mix, ChannelMixState) for mix in self.mixes
        ):
            raise TypeError("mixes must be a tuple of ChannelMixState instances")


@dataclass(frozen=True, slots=True)
class MixState:
    """Master controls and metadata for a mix across all channels."""

    id: str
    name: str
    level: float
    is_muted: bool
    image: str | None = None
    image_name: str | None = None

    def __post_init__(self) -> None:
        _validate_audio_state(self.level, self.is_muted)


@dataclass(frozen=True, slots=True)
class OutputState:
    """Physical output identified by the pair (device_id, output_id)."""

    device_id: str
    output_id: str
    name: str
    level: float
    is_muted: bool

    def __post_init__(self) -> None:
        _validate_audio_state(self.level, self.is_muted)
