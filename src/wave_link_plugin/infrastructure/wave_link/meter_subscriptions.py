"""Reconcile level-meter subscriptions on a single Wave Link session."""

from __future__ import annotations

import asyncio
import logging
from typing import Literal, TypeAlias

from wavelink_adapter import WaveLinkAPI

from ...domain.models import ChannelState, MixState, OutputState

logger = logging.getLogger(__name__)

MeterKind: TypeAlias = Literal["channel", "mix", "output"]
_Meter: TypeAlias = tuple[str, str | None]


def _meter_order(meter: _Meter) -> tuple[str, str]:
    return meter[0], meter[1] or ""


class MeterSubscriptionManager:
    """Track confirmed subscriptions until the adapter disconnects.

    Pass an empty snapshot when the last listener of a kind goes away.
    """

    def __init__(self, client: WaveLinkAPI) -> None:
        self._client = client
        self._subscribed: dict[MeterKind, set[_Meter]] = {
            "channel": set(),
            "mix": set(),
            "output": set(),
        }
        self._locks = {kind: asyncio.Lock() for kind in self._subscribed}

    async def sync_channels(self, channels: tuple[ChannelState, ...]) -> bool:
        desired: set[_Meter] = set()
        for channel in channels:
            desired.add((channel.id, None))
            desired.update((channel.id, mix.id) for mix in channel.mixes)
        return await self._sync("channel", desired)

    async def sync_mixes(self, mixes: tuple[MixState, ...]) -> bool:
        return await self._sync("mix", {(mix.id, None) for mix in mixes})

    async def sync_outputs(self, outputs: tuple[OutputState, ...]) -> bool:
        return await self._sync("output", {(output.output_id, None) for output in outputs})

    async def _sync(self, kind: MeterKind, desired: set[_Meter]) -> bool:
        """Return whether every requested change has been confirmed."""
        # A listener change may arrive while a snapshot refresh is awaiting confirmation.
        async with self._locks[kind]:
            subscribed = self._subscribed[kind]
            for enabled, changes in ((True, desired - subscribed), (False, subscribed - desired)):
                for target_id, sub_id in sorted(changes, key=_meter_order):
                    try:
                        await self._client.subscribe_level_meter(
                            kind, target_id, enabled, sub_id=sub_id
                        )
                    except Exception as exc:
                        logger.warning(
                            "Cannot %s Wave Link %s meter %s/%s: %s",
                            "enable" if enabled else "disable",
                            kind,
                            target_id,
                            sub_id or "all",
                            exc,
                        )
                        continue
                    if enabled:
                        subscribed.add((target_id, sub_id))
                    else:
                        subscribed.remove((target_id, sub_id))
            return subscribed == desired
