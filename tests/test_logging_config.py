from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_PAYLOAD_ENVIRONMENT_VARIABLE = "WAVE_LINK_LOG_PROTOCOL_PAYLOAD"
_PAYLOAD_SECRET = "protocol-payload-secret"


class LoggingConfigurationTests(unittest.TestCase):
    @staticmethod
    def run_logging_process(
        temporary_directory: str,
        *,
        include_payload: bool | None,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        if include_payload is None:
            environment.pop(_PAYLOAD_ENVIRONMENT_VARIABLE, None)
        else:
            environment[_PAYLOAD_ENVIRONMENT_VARIABLE] = "1" if include_payload else "0"
        return subprocess.run(
            [sys.executable, "-c", LoggingConfigurationTests.script, temporary_directory],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
        )

    script = f"""
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from unittest.mock import patch

from mirabox_sdk import SetGlobalSettingsCommand, WebSocketStreamDockConnection
from wave_link_plugin.logging_config import configure_logging

application_directory = Path(sys.argv[1])
sys.frozen = True
sys.executable = str(application_directory / "WaveLinkPlugin.exe")
configure_logging()
configure_logging()

logging.getLogger("wave_link_plugin.test").info("application diagnostic")
logging.getLogger("mirabox_sdk.connection").info("SDK diagnostic")
with patch("mirabox_sdk.connection.websocket.WebSocketApp"):
    connection = WebSocketStreamDockConnection(12345)
    connection.send(SetGlobalSettingsCommand("plugin", {{"secret": "{_PAYLOAD_SECRET}"}}))
for logger_name in ("", "mirabox_sdk"):
    for handler in logging.getLogger(logger_name).handlers:
        handler.flush()
file_handler = next(
    handler
    for handler in logging.getLogger().handlers
    if isinstance(handler, RotatingFileHandler)
)
print(f"rotation={{file_handler.maxBytes}}:{{file_handler.backupCount}}")
"""

    def test_redacts_protocol_payloads_by_default_without_duplicate_messages(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            result = self.run_logging_process(temporary_directory, include_payload=None)
            log_file = Path(temporary_directory) / "logs" / "plugin.log"

            self.assertEqual(result.returncode, 0, result.stderr)
            log = log_file.read_text(encoding="utf-8")
            self.assertEqual(log.count("application diagnostic"), 1)
            self.assertEqual(log.count("SDK diagnostic"), 1)
            self.assertEqual(result.stderr.count("application diagnostic"), 1)
            self.assertEqual(result.stderr.count("SDK diagnostic"), 1)
            self.assertNotIn(_PAYLOAD_SECRET, log)
            self.assertNotIn(_PAYLOAD_SECRET, result.stderr)
            self.assertNotIn("logs may contain sensitive data", log)
            self.assertIn("rotation=5242880:3", result.stdout)

    def test_can_explicitly_include_protocol_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            result = self.run_logging_process(temporary_directory, include_payload=True)
            log_file = Path(temporary_directory) / "logs" / "plugin.log"

            self.assertEqual(result.returncode, 0, result.stderr)
            log = log_file.read_text(encoding="utf-8")
            self.assertIn(_PAYLOAD_SECRET, log)
            self.assertIn(_PAYLOAD_SECRET, result.stderr)
            self.assertIn("logs may contain sensitive data", log)


if __name__ == "__main__":
    unittest.main()
