"""The user's crontab (Linux without a systemd user session).

Only the lines between our two markers are ever touched.
"""

from __future__ import annotations

import shlex

from ..errors import DtError
from . import scheduler

BEGIN = f"# >>> {scheduler.NAME} >>>"
END = f"# <<< {scheduler.NAME} <<<"


def _line() -> str:
    assignments = [f"{name}={shlex.quote(value)}"
                   for name, value in scheduler.environment().items()]
    command = " ".join(shlex.quote(part) for part in scheduler.command())
    body = " ".join([*assignments, command]).replace("%", "\\%")  # % ends a cron command
    minutes = ",".join(map(str, scheduler.MINUTES))
    return f"{minutes} * * * * {body} >/dev/null 2>&1"


def definitions() -> dict[str, str]:
    return {"crontab": f"{BEGIN}\n{_line()}\n{END}\n"}


def _read() -> str:
    result = scheduler.run(["crontab", "-l"])
    if result.returncode == 0:
        return result.stdout
    if "no crontab" in result.stderr.lower():
        return ""
    # Writing now could wipe jobs that we merely failed to read.
    raise DtError("scheduler_failed", f"cannot read your crontab: {result.stderr.strip()}")


def _split(text: str) -> tuple[str, str]:
    """(your lines, our block)."""
    lines = text.splitlines(keepends=True)
    bare = [line.strip() for line in lines]
    if BEGIN not in bare:
        return text, ""
    start = bare.index(BEGIN)
    if END not in bare[start:]:
        raise DtError("scheduler_failed",
                      f"your crontab has '{BEGIN}' without its end marker; remove it by hand")
    end = bare.index(END, start) + 1
    return "".join(lines[:start] + lines[end:]), "".join(lines[start:end])


def install() -> bool:
    text = _read()
    yours, ours = _split(text)
    wanted = definitions()["crontab"]
    if ours == wanted:
        return False
    if yours and not yours.endswith("\n"):
        yours += "\n"
    scheduler.must(["crontab", "-"], yours + wanted)
    return True


def uninstall() -> bool:
    yours, ours = _split(_read())
    if not ours:
        return False
    scheduler.must(["crontab", "-"], yours)
    return True


def status() -> dict:
    ours = _split(_read())[1]
    return {"installed": bool(ours), "active": bool(ours),
            "current": ours == definitions()["crontab"]}
