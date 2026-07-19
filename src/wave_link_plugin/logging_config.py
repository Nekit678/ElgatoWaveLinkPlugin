from __future__ import annotations

import logging
import sys
from pathlib import Path

from mirabox_sdk import configure_logging as configure_sdk_logging

_SDK_FILE_HANDLER_NAME = "wave_link_plugin.sdk_file"


def _application_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def configure_logging() -> None:
    log_directory = _application_directory() / "logs"
    log_directory.mkdir(parents=True, exist_ok=True)

    sdk_logger = logging.getLogger("mirabox_sdk")
    for handler in tuple(sdk_logger.handlers):
        if handler.get_name() == _SDK_FILE_HANDLER_NAME:
            sdk_logger.removeHandler(handler)
            handler.close()

    root_logger = logging.getLogger()
    for handler in tuple(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    file_handler = logging.FileHandler(log_directory / "plugin.log", encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)

    previous_sdk_handlers = frozenset(sdk_logger.handlers)
    sdk_logger = configure_sdk_logging(level=logging.INFO)
    for handler in frozenset(sdk_logger.handlers) - previous_sdk_handlers:
        handler.setFormatter(formatter)
    file_handler.set_name(_SDK_FILE_HANDLER_NAME)
    sdk_logger.addHandler(file_handler)
