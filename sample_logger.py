"""
Builds one combined CSV datasheet for a full 4-stage sample run.

Kept free of tkinter so it can be unit tested on its own. One CSV file is
produced per completed sample, containing:
  - sample identification (name, material profile used, date)
  - a per-stage summary table (targets vs what actually happened)
  - the full raw time-series log for all 4 stages, one after another,
    tagged with a "stage" column

This is a single flat file so it opens directly in Excel, with clear
"=== ... ===" section markers for a human reading it top to bottom.
"""

import csv
import os
from datetime import datetime

from profile_store import STAGE_COUNT, STAGE_LABELS

RAW_COLUMNS = ["stage_number", "stage_label", "timestamp", "elapsed_s", "mode",
               "head_rpm", "main_rpm", "force_n", "state"]
SUMMARY_COLUMNS = [
    "stage_number", "stage_label", "head_rpm_target", "main_rpm_target", "force_target_n",
    "duration_target_s", "duration_actual_s", "force_avg_n", "force_min_n", "force_max_n",
]


def _safe_filename_part(text):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text.strip()) or "sample"


class SampleLogger:
    def __init__(self, log_dir):
        self.log_dir = log_dir
        os.makedirs(log_dir, exist_ok=True)
        self.reset()

    def reset(self):
        self.stage_targets = []                       # 4 target dicts
        self.stage_rows = [[] for _ in range(STAGE_COUNT)]   # raw rows per stage
        self.stage_actual_durations = [0] * STAGE_COUNT

    def start_sample(self, stage_targets):
        if len(stage_targets) != STAGE_COUNT:
            raise ValueError(f"A sample must have exactly {STAGE_COUNT} stages.")
        self.reset()
        self.stage_targets = stage_targets

    def log_row(self, stage_index, status, timestamp=None):
        if not (0 <= stage_index < STAGE_COUNT):
            raise IndexError("stage_index out of range")
        row = dict(status)
        row["timestamp"] = timestamp or datetime.now().isoformat(timespec="seconds")
        self.stage_rows[stage_index].append(row)

    def finish_stage(self, stage_index, actual_duration_s):
        if not (0 <= stage_index < STAGE_COUNT):
            raise IndexError("stage_index out of range")
        self.stage_actual_durations[stage_index] = actual_duration_s

    def _stage_summary(self, i):
        target = self.stage_targets[i]
        rows = self.stage_rows[i]
        forces = [r["force_n"] for r in rows] if rows else [0.0]
        return {
            "stage_number": i + 1,
            "stage_label": STAGE_LABELS[i],
            "head_rpm_target": target["head_rpm"],
            "main_rpm_target": target["main_rpm"],
            "force_target_n": target.get("force_target_n", ""),
            "duration_target_s": target["duration_s"],
            "duration_actual_s": self.stage_actual_durations[i],
            "force_avg_n": round(sum(forces) / len(forces), 2),
            "force_min_n": round(min(forces), 2),
            "force_max_n": round(max(forces), 2),
        }

    def save(self, sample_name, material_profile_name=None, timestamp=None):
        if not self.stage_targets:
            raise RuntimeError("No sample in progress; call start_sample() first.")
        ts = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.log_dir, f"sample_{_safe_filename_part(sample_name)}_{ts}.csv")

        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Sample Name", sample_name])
            writer.writerow(["Material Profile", material_profile_name or "Custom"])
            writer.writerow(["Date", datetime.now().isoformat(timespec="seconds")])
            writer.writerow([])
            writer.writerow(["=== STAGE SUMMARY ==="])
            writer.writerow(SUMMARY_COLUMNS)
            for i in range(STAGE_COUNT):
                summary = self._stage_summary(i)
                writer.writerow([summary[c] for c in SUMMARY_COLUMNS])
            writer.writerow([])
            writer.writerow(["=== RAW DATA (all stages) ==="])
            writer.writerow(RAW_COLUMNS)
            for i in range(STAGE_COUNT):
                for row in self.stage_rows[i]:
                    writer.writerow([
                        i + 1, STAGE_LABELS[i], row["timestamp"], row["elapsed_s"], row["mode"],
                        row["head_rpm"], row["main_rpm"], f'{row["force_n"]:.2f}', row["state"],
                    ])
        return path
