"""Claude statusLine command. Retain only time windows, never session content."""

import json
import os
import sys
import tempfile
import time
from pathlib import Path


def record(home, payload):
    limits = payload.get("rate_limits") or {}
    windows = []
    for name in ("five_hour", "seven_day"):
        window = limits.get(name) or {}
        if all(type(window.get(k)) in (int, float) for k in ("used_percentage", "resets_at")):
            windows.append({k: window[k] for k in ("used_percentage", "resets_at")})
    with tempfile.NamedTemporaryFile(mode="w", dir=home, delete=False) as f:
        json.dump({"at": time.time(), "limits": windows}, f)
    os.replace(f.name, home / ".cao-quota.json")
    print("CAO · " + " / ".join(f"{w['used_percentage']}%" for w in windows))


if __name__ == "__main__":
    record(Path(sys.argv[1]), json.load(sys.stdin))
