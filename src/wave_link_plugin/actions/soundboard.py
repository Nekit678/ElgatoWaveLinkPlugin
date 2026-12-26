"""Trigger Wave Link sounds from a Stream Dock key."""

from __future__ import annotations

from concurrent.futures import Future
from dataclasses import replace

from mirabox_sdk import (
    DidReceiveSettingsEvent,
    JsonObject,
    KeyDownEvent,
    SendToPluginEvent,
    WillAppearEvent,
    WillDisappearEvent,
)

from ..action_registry import register_action
from ..application.selection import SoundboardSelection, select_soundboard
from ..contracts import ActionDependencies
from ..domain.models import SoundboardMode, SoundboardState
from ..presentation.soundboard import (
    SoundboardFeedback,
    render_soundboard_image,
    soundboard_feedback,
)
from .soundboard_models import SOUNDBOARD_SETTINGS_CODEC, SoundboardSettings, soundboard_payload
from .wave_link_action import WaveLinkAction


@register_action("com.nekit678.wave-link.soundboard", settings_codec=SOUNDBOARD_SETTINGS_CODEC)
class SoundboardAction(WaveLinkAction[SoundboardSettings, SoundboardState]):
    """Follow a saved sound or the sound Wave Link picked for this Shuffle key."""

    def __init__(
        self,
        action: str,
        context: str,
        settings: SoundboardSettings,
        dependencies: ActionDependencies,
    ) -> None:
        super().__init__(action, context, settings, dependencies)
        self._last_feedback: SoundboardFeedback | None = None
        self._pending_shuffle: Future[str] | None = None
        self._seen_playing: set[str] = set()
        self._shuffled_id: str | None = None

    def on_will_appear(self, event: WillAppearEvent) -> None:
        with self._lock:
            if self._visible:
                self.on_will_disappear()
            self._visible = True
            self._last_feedback = None
            self.set_title("")
            self._wave_link.add_soundboard_listener(self._on_soundboard_changed)
            self._apply(self._items())

    def on_will_disappear(self, _event: WillDisappearEvent | None = None) -> None:
        with self._lock:
            if not self._visible:
                return
            self._visible = False
            self._inspector_visible = False
            self._last_inspector_payload = None
            self._reset_shuffle()
            self._wave_link.remove_soundboard_listener(self._on_soundboard_changed)

    def _reset_shuffle(self) -> None:
        self._pending_shuffle = None
        self._seen_playing.clear()
        self._shuffled_id = None

    def update_settings_from_wire(self, settings: JsonObject) -> None:
        with self._lock:
            previous = self.settings
            super().update_settings_from_wire(settings)
            if (
                previous.mode != self.settings.mode
                or previous.category_id != self.settings.category_id
            ):
                self._reset_shuffle()

    def on_did_receive_settings(self, event: DidReceiveSettingsEvent) -> None:
        with self._lock:
            if self._visible:
                self._apply(self._items())

    def _items(self) -> SoundboardState:
        return self._wave_link.soundboard

    def _resolve(self, board: SoundboardState) -> SoundboardSelection:
        settings = self.settings
        selection = select_soundboard(
            board, settings.mode, settings.sound_id, settings.category_id, self._shuffled_id
        )
        if (
            settings.mode is SoundboardMode.PLAY
            and settings.sound_id is None
            and selection.sound is not None
        ):
            self.set_settings(replace(settings, sound_id=selection.sound.id))
        return selection

    def on_key_down(self, event: KeyDownEvent) -> None:
        with self._lock:
            if not self._visible:
                return
            board = self._items()
            selection = self._resolve(board)
            if not selection.available:
                self.show_alert()
                self._refresh()
                return
            if self.settings.mode is SoundboardMode.PLAY:
                assert selection.sound is not None
                self._watch(self._wave_link.trigger_sound(selection.sound.id), "trigger sound")
                return

            self._seen_playing = {s.id for s in board.sounds if s.is_playing}
            request = self._wave_link.trigger_random_sound(self.settings.category_id)
            self._pending_shuffle = request

            def selected(sound_id: str) -> None:
                # Responses can arrive after another press or a change of category.
                if self._pending_shuffle is request:
                    self._pending_shuffle = None
                    self._shuffled_id = sound_id
                    self._apply(self._items())

            self._watch(request, "trigger random sound", selected)

    def _on_soundboard_changed(self, board: SoundboardState) -> None:
        with self._background_update():
            if not self._visible:
                return
            if board.status != "ready":
                self._reset_shuffle()
            elif self._pending_shuffle is not None and not self._pending_shuffle.done():
                # Short clips can start and stop before Wave Link returns their ID.
                self._seen_playing.update(s.id for s in board.sounds if s.is_playing)
            self._apply(board)

    def _apply(self, board: SoundboardState) -> None:
        selection = self._resolve(board)
        if self._shuffled_id is not None:
            if selection.sound is not None:
                self._seen_playing.add(self._shuffled_id)
            elif self._shuffled_id in self._seen_playing:
                self._shuffled_id = None
        feedback = soundboard_feedback(
            board,
            selection.sound,
            selection.category,
            category_id=self.settings.category_id,
            shuffle=self.settings.mode is SoundboardMode.SHUFFLE,
            available=selection.available,
        )
        previous = self._last_feedback
        if previous is None or previous.playing != feedback.playing:
            self.set_state(int(feedback.playing))
        if previous != feedback:
            self.set_image(render_soundboard_image(feedback))
            self._last_feedback = feedback
        self._sync_inspector(board)

    def _inspector_payload(self, items: SoundboardState) -> JsonObject:
        return soundboard_payload(items, self.settings)

    def _refresh(self) -> None:
        self._watch(self._wave_link.refresh_soundboard(), "refresh Wave Link Soundboard")

    def on_send_to_plugin(self, event: SendToPluginEvent) -> None:
        with self._lock:
            if self._visible and event.message.name == "getSoundboard":
                self._sync_inspector(self._items(), force=True)
                self._refresh()
