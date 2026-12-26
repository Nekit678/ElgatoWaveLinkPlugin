"""Soundboard settings and the public subset of the library shown in Stream Dock."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from uuid import UUID

from mirabox_sdk import JsonCodecDecodeError, JsonObject

from ..domain.models import ALL_SOUNDS, UNCATEGORIZED, SoundboardMode, SoundboardState
from .level_control_models import optional_string, required_string


@dataclass(frozen=True, slots=True)
class SoundboardSettings:
    mode: SoundboardMode = SoundboardMode.PLAY
    sound_id: str | None = None
    category_id: str = ALL_SOUNDS
    extra: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SoundboardSettingsCodec:
    def decode(self, value: JsonObject) -> SoundboardSettings:
        raw_mode = optional_string(value, "mode")
        try:
            mode = SoundboardMode(raw_mode) if raw_mode is not None else SoundboardMode.PLAY
        except ValueError as exc:
            raise JsonCodecDecodeError("expected 'play' or 'shuffle'", path=("mode",)) from exc

        sound_id = optional_string(value, "soundId")
        if sound_id is not None and not sound_id.strip():
            raise JsonCodecDecodeError("expected a non-empty sound ID", path=("soundId",))
        category_id = required_string(value, "categoryId") if "categoryId" in value else ALL_SOUNDS
        if category_id not in (ALL_SOUNDS, UNCATEGORIZED):
            try:
                UUID(category_id)
            except ValueError as exc:
                raise JsonCodecDecodeError(
                    "expected 'all', 'uncategorized' or a category UUID", path=("categoryId",)
                ) from exc
        extra = deepcopy(value)
        for key in ("mode", "soundId", "categoryId"):
            extra.pop(key, None)
        return SoundboardSettings(mode, sound_id, category_id, extra)

    def encode(self, value: SoundboardSettings) -> JsonObject:
        result = deepcopy(value.extra)
        result["mode"] = value.mode.value
        result["categoryId"] = value.category_id
        if value.sound_id is not None:
            result["soundId"] = value.sound_id
        return result


SOUNDBOARD_SETTINGS_CODEC = SoundboardSettingsCodec()


def soundboard_payload(board: SoundboardState, settings: SoundboardSettings) -> JsonObject:
    # Artwork and progress belong on the key and never enter the inspector or settings.
    return {
        "event": "soundboard",
        "status": board.status,
        "mode": settings.mode.value,
        "selectedSoundId": settings.sound_id or "",
        "selectedCategoryId": settings.category_id,
        "sounds": [
            {"id": item.id, "name": item.name, "categoryId": item.category_id or ""}
            for item in board.sounds
        ],
        "categories": [{"id": item.id, "name": item.name} for item in board.categories],
    }
