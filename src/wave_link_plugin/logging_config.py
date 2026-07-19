from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from mirabox_sdk import configure_logging as configure_sdk_logging

_SDK_FILE_HANDLER_NAME = "wave_link_plugin.sdk_file"
_SDK_PAYLOAD_ENVIRONMENT_VARIABLE = "WAVE_LINK_LOG_PROTOCOL_PAYLOAD"
_LOG_FILE_MAX_BYTES = 5 * 1024 * 1024
_LOG_FILE_BACKUP_COUNT = 3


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
    file_handler = RotatingFileHandler(
        log_directory / "plugin.log",
        maxBytes=_LOG_FILE_MAX_BYTES,
        backupCount=_LOG_FILE_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)

    include_sdk_payload = os.environ.get(_SDK_PAYLOAD_ENVIRONMENT_VARIABLE, "0") == "1"
    sdk_level = logging.DEBUG if include_sdk_payload else logging.INFO
    previous_sdk_handlers = frozenset(sdk_logger.handlers)
    sdk_logger = configure_sdk_logging(
        level=sdk_level,
        include_payload=include_sdk_payload,
    )
    for handler in frozenset(sdk_logger.handlers) - previous_sdk_handlers:
        handler.setFormatter(formatter)
    file_handler.set_name(_SDK_FILE_HANDLER_NAME)
    sdk_logger.addHandler(file_handler)
    if include_sdk_payload:
        logging.getLogger(__name__).warning(
            "Full MiraBox protocol payload logging is enabled; logs may contain sensitive data"
        )
