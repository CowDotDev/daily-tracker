"""`dt version`, `dt update …` and `dt dev …` (plan §16.9). `cli.py` registers them.

`--detach` starts the work in a process of its own, which outlives the app that
asked for it; `dt update status` then says how far it is.
"""

from __future__ import annotations

import sys
import time
from typing import Annotated, Optional

import typer

from .errors import DtError

_DETACH_WAIT = 10.0

Json = Annotated[bool, typer.Option("--json", help="Print one JSON object.")]
Channel = Annotated[Optional[str], typer.Option("--channel", help="stable or edge.")]
Detach = Annotated[bool, typer.Option(
    "--detach", help="Carry on in the background; watch with `dt update status`.")]
Worker = Annotated[bool, typer.Option("--worker", hidden=True)]
Trigger = Annotated[str, typer.Option("--trigger", hidden=True)]


def _say(json_output: bool):
    return None if json_output else lambda line: typer.echo(line, err=True)


def _worker(arguments: list[str]) -> None:
    """Run `dt <arguments>` on its own, and return once it has taken over."""
    from . import updates
    from .platform import processes

    if updates.running():
        raise DtError("busy", "an update is already running")
    with updates.update_state.editing() as state:
        state.pop("notice", None)
    processes.detach([sys.executable, "-P", "-m", "daily_tracker", *arguments, "--worker"],
                     "daily-tracker-update")
    deadline = time.monotonic() + _DETACH_WAIT
    while time.monotonic() < deadline:
        # Running, or already over (it leaves a notice either way).
        if updates.running() or updates.update_state.load().get("notice"):
            return
        time.sleep(0.05)
    raise DtError("failed", "the update did not start; see `dt update log`")


def _as_worker(work, trigger: str, worker: bool):
    """A detached run has nobody to tell, so what went wrong becomes a notice."""
    from . import updates

    try:
        return work()
    except (DtError, OSError) as error:
        noted = updates.update_state.load().get("notice")
        if worker and not noted and getattr(error, "code", "") != "busy":
            message = error.message if isinstance(error, DtError) else str(error)
            kind = "cancelled" if getattr(error, "code", "") == "cancelled" else "failed"
            updates.notice(kind, "", message, trigger=trigger)
        raise


def register(app: typer.Typer, responding) -> None:
    update_app = typer.Typer(no_args_is_help=True, help="Check for and install new versions.")
    dev_app = typer.Typer(no_args_is_help=True, help="Run this device from a checkout.")
    app.add_typer(update_app, name="update")
    app.add_typer(dev_app, name="dev")

    @app.command("version")
    def version(as_json: Json = False) -> None:
        """The version in use and where updates come from."""
        from . import SCHEMA_VERSION, update_state, updates, versions
        from .platform import ipc

        with responding(as_json) as response:
            conf = update_state.device_settings()
            build = versions.build_info()
            data = {"version": updates.current_version(), "api_version": ipc.API_VERSION,
                    "schema_version": SCHEMA_VERSION, "source": conf["source"],
                    "channel": conf["channel"], "repo": updates.repo_of(conf),
                    "commit": build.get("commit")}
            source = "releases" if conf["source"] == "release" else conf["source"]
            response.send(data, [f"daily-tracker {data['version']} from {source} "
                                 f"({conf['channel']}), api {ipc.API_VERSION}"])

    def _lines(found: dict) -> list[str]:
        lines = [f"{found['version']} · {found['summary']}"]
        if found["previous"]:
            lines.append(f"previous version {found['previous']}"
                         + (f" ({found['rollback_blocked']})" if found["rollback_blocked"] else ""))
        dev = found["dev"]
        if dev and dev.get("blocked"):
            lines.append(dev["blocked"])
        return lines

    @update_app.command("check")
    def check(
        channel: Channel = None,
        force: Annotated[bool, typer.Option(help="Ask even if told to wait.")] = False,
        idle_seconds: Annotated[Optional[float], typer.Option(hidden=True)] = None,
        as_json: Json = False,
    ) -> None:
        """Ask whether there is a newer version."""
        from . import updates

        with responding(as_json) as response:
            found = updates.check(force=force, channel=channel)
            if idle_seconds is not None or found["mode"] == "auto":
                # A checkout is someone's working copy: it is pulled only when asked.
                found["apply_now"] = bool(found["mode"] == "auto" and found["offer"]
                                          and not found["checkout"]
                                          and updates.may_apply_now(idle_seconds))
            response.send(found, _lines(found))

    @update_app.command("status")
    def status(as_json: Json = False) -> None:
        """What the last check found, and how a running update is doing."""
        from . import updates

        with responding(as_json) as response:
            found = updates.status()
            response.send(found, _lines(found))

    @update_app.command("apply")
    def apply(channel: Channel = None, detach: Detach = False, worker: Worker = False,
              trigger: Trigger = "manual", as_json: Json = False) -> None:
        """Install the newest version and switch to it; rolls back if it does not start."""
        from . import updates

        with responding(as_json) as response:
            if detach:
                extra = ["--channel", channel] if channel else []
                _worker(["update", "apply", "--trigger", trigger, *extra])
                response.send({"started": True}, ["Updating in the background"])
                return
            done = _as_worker(
                lambda: updates.apply(trigger=trigger, channel=channel, say=_say(response.json)),
                trigger, worker)
            response.send(done, [f"Updated from {done['from']} to {done['to']}"]
                          + [f"warning: {w}" for w in done["warnings"]])

    @update_app.command("rollback")
    def rollback(detach: Detach = False, worker: Worker = False,
                 trigger: Trigger = "manual", as_json: Json = False) -> None:
        """Go back to the version before this one."""
        from . import updates

        with responding(as_json) as response:
            if detach:
                _worker(["update", "rollback"])
                response.send({"started": True}, ["Rolling back in the background"])
                return
            done = _as_worker(lambda: updates.rollback(say=_say(response.json)), trigger, worker)
            response.send(done, [f"Back on {done['to']}"])

    @update_app.command("cancel")
    def cancel(as_json: Json = False) -> None:
        """Stop a running update, if it has not started installing."""
        from . import updates

        with responding(as_json) as response:
            updates.cancel()
            response.send({}, ["Asked the update to stop"])

    @update_app.command("skip")
    def skip(as_json: Json = False) -> None:
        """Do not offer this version again."""
        from . import updates

        with responding(as_json) as response:
            version = updates.skip()
            response.send({"skipped": version}, [f"Skipped {version}"])

    @update_app.command("snooze")
    def snooze(as_json: Json = False) -> None:
        """Remind me tomorrow."""
        from . import updates

        with responding(as_json) as response:
            response.send({"until": updates.snooze()}, ["Not offered again until tomorrow"])

    @update_app.command("seen", hidden=True)
    def seen(as_json: Json = False) -> None:
        from . import updates

        with responding(as_json) as response:
            updates.seen()
            response.send({}, [])

    @update_app.command("log")
    def log(
        open_it: Annotated[bool, typer.Option("--open", help="Open it in an editor.")] = False,
        as_json: Json = False,
    ) -> None:
        """What updates did on this device."""
        from . import devmode, update_state
        from .platform import launch

        with responding(as_json) as response:
            path = update_state.log_file()
            conf = update_state.device_settings()
            if conf["source"].startswith("checkout:"):
                # The new commits, so that "View log" shows what an update would bring.
                checkout = devmode.checkout()
                new = devmode._git(checkout, "log", "--format=%h %s", "HEAD..@{upstream}",
                                   check=False)
                update_state.log("new upstream commits:\n" + (new or "  none"))
            if not path.is_file():
                update_state.log("nothing has happened yet")
            if open_it:
                launch.open_editor(path)
            text = path.read_text(encoding="utf-8", errors="replace")
            response.send({"path": str(path)}, text.splitlines()[-40:])

    @update_app.command("bootstrap", hidden=True)
    def bootstrap(
        repo: Annotated[str, typer.Option("--repo")],
        channel: Annotated[str, typer.Option("--channel")] = "stable",
        login: Annotated[bool, typer.Option("--login/--no-login")] = True,
        as_json: Json = False,
    ) -> None:
        """The first install, run by install.sh and install.ps1."""
        from . import updates

        with responding(as_json) as response:
            done = updates.bootstrap(repo, channel, login=login, say=_say(response.json))
            response.send(done, [f"Installed {done['version']}", f"  dt   {done['dt']}",
                                 f"  app  {done['app']}"]
                          + [f"warning: {w}" for w in done["warnings"]])

    @dev_app.command("link")
    def link(path: Annotated[str, typer.Argument(help="The checkout.")],
             as_json: Json = False) -> None:
        """Run dt and the app from a checkout of the repository."""
        from . import devmode

        with responding(as_json) as response:
            done = devmode.link(path, say=_say(response.json))
            response.send(done, [f"This device now runs from {done['checkout']}"]
                          + [f"warning: {w}" for w in done["warnings"]])

    @dev_app.command("unlink")
    def unlink(as_json: Json = False) -> None:
        """Go back to releases, at the channel's latest version."""
        from . import devmode

        with responding(as_json) as response:
            done = devmode.unlink(say=_say(response.json))
            response.send(done, [f"Back on releases, at {done['version']}"]
                          + [f"warning: {w}" for w in done["warnings"]])

    @dev_app.command("reload")
    def reload(detach: Detach = False, worker: Worker = False, as_json: Json = False) -> None:
        """Build what is in the checkout now and restart on it."""
        from . import devmode

        with responding(as_json) as response:
            if detach:
                devmode.checkout()  # say so here if there is none
                _worker(["dev", "reload"])
                response.send({"started": True}, ["Reloading in the background"])
                return
            done = _as_worker(lambda: devmode.reload(say=_say(response.json)), "manual", worker)
            response.send(done, [f"Reloaded from {done['checkout']}"])
