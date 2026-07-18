from __future__ import annotations

import argparse
import json
import logging

from wave_link_plugin.logging_config import configure_logging
from wave_link_plugin.plugin import Plugin
from wave_link_plugin.stream_dock import WebSocketStreamDockConnection
from wave_link_plugin.wave_link import WaveLinkService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Wave Link plugin for Stream Dock")
    parser.add_argument("-port", type=int, required=True, help="Stream Dock WebSocket port")
    parser.add_argument("-pluginUUID", dest="plugin_uuid", required=True)
    parser.add_argument("-registerEvent", dest="register_event", required=True)
    parser.add_argument("-info", required=True, help="Stream Dock information as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    logger = logging.getLogger(__name__)

    try:
        info = json.loads(args.info)
    except json.JSONDecodeError as exc:
        logger.error("Stream Dock supplied invalid plugin info JSON: %s", exc)
        return 2
    if not isinstance(info, dict):
        logger.error("Stream Dock plugin info must be a JSON object")
        return 2

    plugin = Plugin(
        plugin_uuid=args.plugin_uuid,
        register_event=args.register_event,
        info=info,
        stream_dock=WebSocketStreamDockConnection(args.port),
        wave_link=WaveLinkService(),
    )

    try:
        plugin.run()
    except KeyboardInterrupt:
        logger.info("Plugin interrupted")
    except Exception:
        logger.exception("Plugin stopped because of an unexpected error")
        return 1
    finally:
        plugin.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
