"""
Shared serial protocol helpers for the Grinding & Polishing Machine GUI.

Deliberately kept free of tkinter / matplotlib / pyserial imports so it can
be unit tested in isolation -- no display, no serial port, no Arduino
needed. See tests/test_protocol.py.
"""

STATUS_FIELDS = [
    "state", "mode", "head_rpm", "main_rpm",
    "force_n", "elapsed_s", "head_rpm_set", "main_rpm_set", "manual_rpm_set",
]

VALID_STATES = {
    "WAITING", "WAITING_NAME", "START_MENU", "MAIN_MENU", "FORCE_ANALYSIS",
    "RPM_SET_UPPER", "RPM_SET_LOWER", "MANUAL_SET", "READY", "RUNNING",
    "STOPPED_DISPLAY",
}


def parse_status_line(line):
    """Parse one 'STATUS,...' line received from the Arduino into a dict.

    Returns None if the line isn't a well-formed status line (wrong prefix,
    wrong number of fields, or a field that can't be converted) -- callers
    should silently drop anything that returns None, since a corrupted or
    partial line on a serial link is expected occasionally, not an error.
    """
    line = line.strip()
    if not line.startswith("STATUS,"):
        return None

    parts = line.split(",")[1:]  # drop the leading "STATUS" token
    if len(parts) != len(STATUS_FIELDS):
        return None

    try:
        return {
            "state": parts[0],
            "mode": parts[1],
            "head_rpm": int(parts[2]),
            "main_rpm": int(parts[3]),
            "force_n": float(parts[4]),
            "elapsed_s": int(parts[5]),
            "head_rpm_set": parts[6] == "1",
            "main_rpm_set": parts[7] == "1",
            "manual_rpm_set": parts[8] == "1",
        }
    except ValueError:
        return None


def build_command(name, value=None):
    """Build one outgoing command line (without the trailing newline)."""
    if value is None:
        return name
    return f"{name}:{value}"
