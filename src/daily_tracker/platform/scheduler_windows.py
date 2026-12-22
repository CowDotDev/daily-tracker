"""A Task Scheduler task (Windows). It runs only while you are logged on.

A task cannot carry environment variables, so DT_* folder overrides do not
reach it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

from . import fs, paths, scheduler


def _file() -> Path:
    """The definition we imported, kept to tell whether it is still current."""
    return paths.state_dir() / f"{scheduler.NAME}.xml"


def definitions() -> dict[str, str]:
    program, *arguments = scheduler.command()
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{escape(scheduler.DESCRIPTION)}</Description></RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition><Interval>PT15M</Interval></Repetition>
      <StartBoundary>2026-01-01T00:{scheduler.MINUTES[0]:02d}:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape(subprocess.list2cmdline(arguments))}</Arguments>
    </Exec>
  </Actions>
</Task>
"""
    return {str(_file()): xml}


def _registered() -> bool:
    return scheduler.run(["schtasks", "/Query", "/TN", scheduler.NAME]).returncode == 0


def _current() -> bool:
    return fs.read_bytes(_file()) == definitions()[str(_file())].encode("utf-16")


def install() -> bool:
    if _current() and _registered():
        return False
    fs.atomic_write(_file(), definitions()[str(_file())].encode("utf-16"))
    scheduler.must(["schtasks", "/Create", "/TN", scheduler.NAME, "/XML", str(_file()), "/F"])
    return True


def uninstall() -> bool:
    if not _registered():
        _file().unlink(missing_ok=True)
        return False
    scheduler.must(["schtasks", "/Delete", "/TN", scheduler.NAME, "/F"])
    _file().unlink(missing_ok=True)
    return True


def status() -> dict:
    registered = _registered()
    return {"installed": registered, "active": registered,
            "current": registered and _current()}
