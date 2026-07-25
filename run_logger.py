"""
Handles writing one CSV file per machine run.

Kept separate from the Tkinter GUI so the logging logic (file naming,
header, row format, one-run-at-a-time enforcement) can be unit tested
without needing a display. See tests/test_run_logger.py.
"""

import csv
import os
from datetime import datetime


class RunLogger:
    COLUMNS = ["timestamp", "elapsed_s", "mode", "head_rpm", "main_rpm", "force_n", "state"]

    def __init__(self, log_dir):
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)
        self._file = None
        self._writer = None
        self.current_path = None

    @property
    def is_open(self):
        return self._file is not None

    def start(self, timestamp=None):
        """Open a new CSV file for a run and write its header. `timestamp`
        can be overridden (e.g. in tests) to get a deterministic filename;
        normally it defaults to the current time."""
        if self.is_open:
            raise RuntimeError("A log is already open; close it before starting a new one.")
        ts = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.log_dir, f"run_{ts}.csv")
        self._file = open(path, "w", newline="")
        self._writer = csv.writer(self._file)
        self._writer.writerow(self.COLUMNS)
        self._file.flush()
        self.current_path = path
        return path

    def log(self, status, timestamp=None):
        """Write one row from a parsed status dict (see machine_protocol)."""
        if not self.is_open:
            raise RuntimeError("No log file is open. Call start() first.")
        ts = timestamp or datetime.now().isoformat(timespec="seconds")
        self._writer.writerow([
            ts, status["elapsed_s"], status["mode"], status["head_rpm"],
            status["main_rpm"], f'{status["force_n"]:.2f}', status["state"],
        ])
        self._file.flush()

    def close(self):
        if self.is_open:
            self._file.close()
            self._file = None
            self._writer = None
