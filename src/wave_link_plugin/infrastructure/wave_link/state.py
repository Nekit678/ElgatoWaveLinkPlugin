"""Share immutable snapshots and meter samples with action threads."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Hashable
from dataclasses import replace
from itertools import count
from typing import Generic, ParamSpec, TypeVar

from ...domain.models import ChannelMixState, ChannelState, MixState, OutputState, SoundboardState
from .mapping import with_mix_metadata

logger = logging.getLogger(__name__)

_P = ParamSpec("_P")
_T = TypeVar("_T")


def _notify(listeners: tuple[Callable[_P, None], ...], *args: _P.args, **kwargs: _P.kwargs) -> None:
    for listener in listeners:
        try:
            listener(*args, **kwargs)
        except Exception:
            logger.exception("Wave Link listener failed")


class Listeners(Generic[_P]):
    """Report the first registration and last removal to the session owner."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listeners: set[Callable[_P, None]] = set()

    @property
    def active(self) -> bool:
        with self._lock:
            return bool(self._listeners)

    def add(self, listener: Callable[_P, None]) -> bool:
        with self._lock:
            first = not self._listeners
            self._listeners.add(listener)
            return first

    def remove(self, listener: Callable[_P, None]) -> bool:
        with self._lock:
            if listener not in self._listeners:
                return False
            self._listeners.remove(listener)
            return not self._listeners

    def notify(self, *args: _P.args, **kwargs: _P.kwargs) -> None:
        with self._lock:
            listeners = tuple(self._listeners)
        _notify(listeners, *args, **kwargs)


class Snapshot(Generic[_T]):
    """Keep the current collection and its subscribers under the same lock."""

    def __init__(self, lock: threading.RLock, key: Callable[[_T], Hashable]) -> None:
        self._lock = lock
        self._key = key
        self._items: tuple[_T, ...] = ()
        self._listeners: set[Callable[[tuple[_T, ...]], None]] = set()
        # Only the service loop orders reads, events and confirmed writes.
        self._order = count(1)
        self._last_full = 0
        self._changes: dict[Hashable, int] = {}

    def begin_read(self) -> int:
        return next(self._order)

    def reconcile(self, items: tuple[_T, ...], read: int | None = None) -> tuple[_T, ...] | None:
        """A newer full snapshot supersedes a read. Partial changes only win by key."""
        order = next(self._order) if read is None else read
        if order < self._last_full:
            return None
        self._last_full = order
        self._changes = {key: when for key, when in self._changes.items() if when > order}
        if not self._changes:
            return items
        merged = {self._key(item): item for item in items}
        for item in self.current:
            key = self._key(item)
            if key in self._changes:
                merged[key] = item
        return tuple(merged.values())

    def patched(self, changes: tuple[_T, ...]) -> tuple[_T, ...]:
        merged = {self._key(item): item for item in self.current}
        order = next(self._order)
        for item in changes:
            key = self._key(item)
            self._changes[key] = order
            merged[key] = item
        return tuple(merged.values())

    @property
    def current(self) -> tuple[_T, ...]:
        with self._lock:
            return self._items

    def add(self, listener: Callable[[tuple[_T, ...]], None]) -> None:
        with self._lock:
            self._listeners.add(listener)
            items = self._items
        if items:
            _notify((listener,), items)

    def remove(self, listener: Callable[[tuple[_T, ...]], None]) -> None:
        with self._lock:
            self._listeners.discard(listener)

    def store(self, items: tuple[_T, ...]) -> Callable[[], None]:
        """Defer delivery until all related collections have been committed."""
        with self._lock:
            self._items = items
            listeners = tuple(self._listeners)
        return lambda: _notify(listeners, items)

    def publish(self, items: tuple[_T, ...]) -> None:
        deliver = self.store(items)
        deliver()


class WaveLinkState:
    """The service loop is the only writer. Listeners can read from any thread."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.channels = Snapshot[ChannelState](self._lock, lambda item: item.id)
        self.mixes = Snapshot[MixState](self._lock, lambda item: item.id)
        self.outputs = Snapshot[OutputState](
            self._lock, lambda item: (item.device_id, item.output_id)
        )
        self.channel_meters = Listeners[[str, str | None, float]]()
        self.mix_meters = Listeners[[str, float]]()
        self.output_meters = Listeners[[str, float]]()
        self.soundboard_listeners = Listeners[[SoundboardState]]()
        self._soundboard = SoundboardState()

    @property
    def soundboard(self) -> SoundboardState:
        with self._lock:
            return self._soundboard

    def publish_soundboard(self, board: SoundboardState) -> None:
        with self._lock:
            if self._soundboard == board:
                return
            self._soundboard = board
        self.soundboard_listeners.notify(board)

    def replace_mixes(self, mixes: tuple[MixState, ...], read: int | None = None) -> None:
        updated = self.mixes.reconcile(mixes, read)
        if updated is not None:
            self._publish_mixes(updated)

    def _publish_mixes(self, mixes: tuple[MixState, ...]) -> None:
        metadata = {mix.id: mix for mix in mixes}
        current = self.channels.current
        channels = tuple(
            replace(
                channel,
                mixes=tuple(with_mix_metadata(item, metadata) for item in channel.mixes),
            )
            for channel in current
        )
        with self._lock:
            send_mixes = self.mixes.store(mixes)
            send_channels = self.channels.store(channels) if channels != current else None
        send_mixes()
        if send_channels is not None:
            send_channels()

    def update_channel(self, channel: ChannelState) -> None:
        self.channels.publish(self.channels.patched((channel,)))

    def update_mix(self, mix: MixState) -> None:
        previous = next((item for item in self.mixes.current if item.id == mix.id), None)
        mixes = self.mixes.patched((mix,))
        if previous is not None and (previous.name, previous.image, previous.image_name) == (
            mix.name,
            mix.image,
            mix.image_name,
        ):
            self.mixes.publish(mixes)
        else:
            self._publish_mixes(mixes)

    def update_channel_mix(self, channel_id: str, mix: ChannelMixState) -> None:
        channel = self.channel(channel_id)
        mixes = tuple(mix if item.id == mix.id else item for item in channel.mixes)
        self.update_channel(replace(channel, mixes=mixes))

    def update_output(self, output: OutputState) -> None:
        self.merge_outputs((output,))

    def merge_outputs(self, updated: tuple[OutputState, ...]) -> None:
        self.outputs.publish(self.outputs.patched(updated))

    def channel(self, channel_id: str) -> ChannelState:
        for channel in self.channels.current:
            if channel.id == channel_id:
                return channel
        raise LookupError(f"Wave Link channel not found: {channel_id}")

    def channel_mix(self, channel_id: str, mix_id: str) -> ChannelMixState:
        for mix in self.channel(channel_id).mixes:
            if mix.id == mix_id:
                return mix
        raise LookupError(f"Wave Link mix {mix_id} is not available for channel {channel_id}")

    def mix(self, mix_id: str) -> MixState:
        for mix in self.mixes.current:
            if mix.id == mix_id:
                return mix
        raise LookupError(f"Wave Link mix not found: {mix_id}")

    def output(self, device_id: str, output_id: str) -> OutputState:
        for output in self.outputs.current:
            if output.device_id == device_id and output.output_id == output_id:
                return output
        raise LookupError(f"Wave Link output not found: {device_id}/{output_id}")
