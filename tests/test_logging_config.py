from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class LoggingConfigurationTests(unittest.TestCase):
    def test_includes_sdk_diagnostics_without_duplicate_messages(self) -> None:
        script = """
import logging
import sys
from pathlib import Path

from wave_link_plugin.logging_config import configure_logging

application_directory = Path(sys.argv[1])
sys.frozen = True
sys.executable = str(application_directory / "WaveLinkPlugin.exe")
configure_logging()
configure_logging()

logging.getLogger("wave_link_plugin.test").info("application diagnostic")
logging.getLogger("mirabox_sdk.connection").info("SDK diagnostic")
for logger_name in ("", "mirabox_sdk"):
    for handler in logging.getLogger(logger_name).handlers:
        handler.flush()
"""

        with tempfile.TemporaryDirectory() as temporary_directory:
            result = subprocess.run(
                [sys.executable, "-c", script, temporary_directory],
                check=False,
                capture_output=True,
                text=True,
            )
            log_file = Path(temporary_directory) / "logs" / "plugin.log"

            self.assertEqual(result.returncode, 0, result.stderr)
            log = log_file.read_text(encoding="utf-8")
            self.assertEqual(log.count("application diagnostic"), 1)
            self.assertEqual(log.count("SDK diagnostic"), 1)
            self.assertEqual(result.stderr.count("application diagnostic"), 1)
            self.assertEqual(result.stderr.count("SDK diagnostic"), 1)


if __name__ == "__main__":
    unittest.main()
