"""Bounded Windows resource snapshots, never inspect payloads or model weights."""

import json
import os
import subprocess
from typing import Any


def memory_snapshot() -> dict[str, Any]:
    """Read available physical RAM and this Python process's lifetime peak working set.

    Win32_OperatingSystem reports KiB; Get-Process reports bytes. This is not
    machine B's peak RAM when invoked on A, nor an incremental campaign peak.
    Unknown measurements remain null, never a fabricated zero.
    """
    empty: dict[str, Any] = {
        "available_physical_bytes": None,
        "total_physical_bytes": None,
        "process_lifetime_peak_working_set_bytes": None,
        "measurement": "unavailable",
    }
    if os.name != "nt":
        return empty
    command = (
        "$labOS = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop; "
        f"$labProcess = Get-Process -Id {os.getpid()} -ErrorAction Stop; "
        "@{available_physical_bytes = [long]$labOS.FreePhysicalMemory * 1024; "
        "total_physical_bytes = [long]$labOS.TotalVisibleMemorySize * 1024; "
        "process_lifetime_peak_working_set_bytes = $labProcess.PeakWorkingSet64} "
        "| ConvertTo-Json -Compress"
    )
    try:
        reply = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        values = json.loads(reply.stdout)
        keys = tuple(k for k in empty if k != "measurement")
        if any(type(values.get(k)) is not int or values[k] < 0 for k in keys):
            return empty
        return {**{k: values[k] for k in keys}, "measurement": "Windows CIM/Get-Process"}
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return empty
