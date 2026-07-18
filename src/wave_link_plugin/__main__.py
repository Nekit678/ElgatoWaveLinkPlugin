from __future__ import annotations

import logging
from argparse import ArgumentParser

from wave_link_plugin.bootstrap import build_application
from wave_link_plugin.logging_config import configure_logging
from wave_link_plugin.mirabox_sdk import build_plugin_argument_parser, run_plugin_cli


def build_parser() -> ArgumentParser:
    return build_plugin_argument_parser(description="Wave Link plugin for Stream Dock")


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    return run_plugin_cli(
        build_application,
        argv,
        description="Wave Link plugin for Stream Dock",
        application_logger=logging.getLogger(__name__),
    )


if __name__ == "__main__":
    raise SystemExit(main())
