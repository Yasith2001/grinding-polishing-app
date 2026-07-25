"""
Stores reusable material profiles: for each material, the Head RPM, Main
RPM, target Force, and Duration for each of the 4 processing stages.

Kept free of tkinter so it can be unit tested on its own. Profiles persist
to a JSON file next to the script (or wherever you point `path`), so they
survive restarts -- click a saved profile and its 4 stages load straight
back into the Sample Run tab.

Storage format (profiles.json):
{
  "Aluminium 6061": [
    {"head_rpm": 120, "main_rpm": 300, "force_target_n": 4.5, "duration_s": 60},
    {"head_rpm": 150, "main_rpm": 350, "force_target_n": 4.0, "duration_s": 60},
    {"head_rpm": 180, "main_rpm": 400, "force_target_n": 3.5, "duration_s": 60},
    {"head_rpm": 200, "main_rpm": 450, "force_target_n": 3.0, "duration_s": 60},
    {"head_rpm": 100, "main_rpm": 250, "force_target_n": 1.5, "duration_s": 90}
  ],
  ...
}
Stages correspond, in order, to: Grind 1, Grind 2, Grind 3, Grind 4, Polish
(see STAGE_LABELS below).
"""

import json
import os

STAGE_LABELS = ["Grind 1", "Grind 2", "Grind 3", "Grind 4", "Polish"]
STAGE_COUNT = len(STAGE_LABELS)
STAGE_FIELDS = ["head_rpm", "main_rpm", "force_target_n", "duration_s"]


def empty_stage():
    return {"head_rpm": 0, "main_rpm": 0, "force_target_n": 0.0, "duration_s": 0}


def validate_stages(stages):
    if not isinstance(stages, list) or len(stages) != STAGE_COUNT:
        raise ValueError(f"A profile must have exactly {STAGE_COUNT} stages.")
    for stage in stages:
        for field in STAGE_FIELDS:
            if field not in stage:
                raise ValueError(f"Stage is missing required field '{field}'.")


class ProfileStore:
    def __init__(self, path):
        self.path = path
        directory = os.path.dirname(os.path.abspath(path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        if not os.path.exists(self.path):
            self._write({})

    def _read(self):
        try:
            with open(self.path, "r") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _write(self, data):
        with open(self.path, "w") as f:
            json.dump(data, f, indent=2)

    def list_names(self):
        return sorted(self._read().keys())

    def get(self, name):
        return self._read().get(name)

    def save(self, name, stages):
        name = name.strip()
        if not name:
            raise ValueError("Profile name cannot be empty.")
        validate_stages(stages)
        data = self._read()
        data[name] = stages
        self._write(data)

    def delete(self, name):
        data = self._read()
        if name in data:
            del data[name]
            self._write(data)
            return True
        return False

    def exists(self, name):
        return name in self._read()
