"""Run a flow and leave the vault in a state you can act on (plan §8.4, §9).

A flow gathers in code and asks the model in steps. This module does what is the
same for all of them: write the sections on success, and on failure either wait
and try again, or leave an issue in the note. It never blocks capture: nothing
here is on that path.

Each flow is a module here that calls `register`; importing this package loads
them, so every path that can run a flow has them.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .. import coordination, issues, llm, markdown, registry, schedule, vault
from ..ctx import Ctx
from ..errors import DtError
from ..llm import guard
from ..platform import fs


@dataclass(frozen=True)
class Options:
    model: str | None = None  # a one-off model: asking for it is the approval
    issue_id: str | None = None  # a rerun of this issue
    step: str | None = None  # the step `model` is for; None: every step
    regenerate: bool = False
    fresh: bool = False
    if_not_done: bool = False  # leave a day alone that is written or has an issue
    only: str | None = None  # write only this step's section again
    progress: Callable[[dict], None] | None = None


@dataclass(frozen=True)
class Session:
    ctx: Ctx
    day: dt.date
    options: Options
    attempt: str
    kept: dict = field(default_factory=dict)  # sections that stand even if a later step fails
    after: list = field(default_factory=list)  # other writes, once the sections are in
    info: dict = field(default_factory=dict)  # more to report about a run

    def keep(self, section: str, body: str | Callable[[], str]) -> None:
        self.kept[section] = body

    def progress(self, step: str, **more) -> None:
        if self.options.progress:
            self.options.progress({"progress": step, **more})

    def step(self, step: guard.Step) -> guard.Answer:
        model = self.options.model if self.options.step in (None, step.name) else None
        return guard.run(self.ctx, step, day=self.day, model=model, attempt=self.attempt,
                         issue_id=self.options.issue_id)


@dataclass(frozen=True)
class Flow:
    name: str  # plan, wrapup or weekly
    label: str  # "Wrap-up"
    section: str  # the generated section a problem is reported in
    write: Callable[[Session], dict[str, str]]  # {section: new content}
    flag: str | None = None  # frontmatter set once it is done
    steps: tuple[str, ...] = ()  # its model calls in order; the last writes `section`
    # A step whose problems are reported in a section of its own: (label, section)
    places: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    # The one day a longer period goes by, so that asking on any of its days is the same run
    anchor: Callable[[Ctx, dt.date], dt.date] | None = None
    done: Callable[[Ctx, dt.date], bool] | None = None  # None: `flag` in the daily note
    finished: Callable[[Ctx, dt.date], bool] | None = None  # may `flag` be set now?
    then: Callable[[Ctx, dt.date, Options], dict | None] | None = None  # runs after this one

    def written(self, ctx: Ctx, day: dt.date) -> bool:
        if self.done:
            return self.done(ctx, day)
        return bool(self.flag and schedule.day_flags(ctx, day)[0].get(self.flag))


FLOWS: dict[str, Flow] = {}
_WAIT = 300.0


def register(flow: Flow) -> None:
    FLOWS[flow.name] = flow
    coordination.RUNNERS[flow.name] = lambda ctx, day: execute(ctx, flow.name, day)


def _flow(name: str) -> Flow:
    if name not in FLOWS:
        raise DtError("not_available", f"the {name} flow is not built yet")
    return FLOWS[name]


def _clean(body: str) -> str:
    """The model may not start a section or forge a marker."""
    return markdown.contain(body.replace("\r\n", "\n").replace("<!-- dt:", "<!-- ").strip("\n"))


def execute(ctx: Ctx, name: str, day: dt.date, options: Options = Options()) -> dict:
    """Run one flow for one day. The status says how it ended.

    A flow that follows from it reports under its own name, and its trouble is its own.
    """
    flow = _flow(name)
    if flow.anchor:
        day = flow.anchor(ctx, day)
    result = _execute(ctx, flow, day, options)
    if flow.then and result["status"] == "ran" and not options.only:
        followed = flow.then(ctx, day, options)
        if followed:
            result["weekly"] = followed
    return result


def _execute(ctx: Ctx, flow: Flow, day: dt.date, options: Options) -> dict:
    name = flow.name
    # Long enough to wait out another dt that is writing the same thing.
    with fs.locked(ctx.state_dir / "flows.lock", timeout=_WAIT):
        current = issues.for_flow(ctx, name, day)
        if options.issue_id and (current is None or current.id != options.issue_id):
            raise issues.gone(ctx, options.issue_id)
        if options.if_not_done:
            if current is not None:
                return {"status": "issue", "issue": current.as_json(),
                        "class": current.klass, "message": current.message}
            if flow.written(ctx, day):
                return {"status": "skipped", "message": "already written"}
        if llm.program(ctx) is None:
            # No issue: another device may well be able to run it.
            message = llm.copilot.message_for("not_installed", "")
            if options.issue_id:
                raise DtError("not_installed", message)
            return {"status": "unavailable", "message": message}
        waiting = any((f, d) == (name, day) for f, d, _ in issues.retries(ctx))
        attempt = ("regenerate" if options.regenerate
                   else "retry" if waiting or options.issue_id else "first")
        if options.fresh:
            guard.forget(ctx, day, flow.steps)
        elif options.regenerate:  # what is asked for again is not answered from before
            guard.forget(ctx, day, (options.only,) if options.only else flow.steps[-1:])
        session = Session(ctx, day, options, attempt)
        try:
            sections = flow.write(session)
        except guard.StepFailed as failure:
            return _unresolved(ctx, flow, session, failure, current)
        return _finish(ctx, flow, session, sections)


def _write(ctx: Ctx, flow: Flow, path: str, note: registry.NoteType,
           sections: dict[str, str]) -> None:
    for section, body in sections.items():
        vault.replace_generated(ctx, path, note, section, _clean(body))


def _finish(ctx: Ctx, flow: Flow, session: Session, sections: dict[str, str]) -> dict:
    day, options = session.day, session.options
    type_name = issues.note_type_of(flow.name)
    note = registry.load(ctx.vault.root).note_type(type_name)
    with vault.write_lock(ctx):
        current = issues.for_flow(ctx, flow.name, day)  # sync may have changed it meanwhile
        if options.issue_id and (current is None or current.id != options.issue_id):
            raise issues.gone(ctx, options.issue_id)
        path = vault.ensure_note(ctx, type_name, day).path
        # Writing one section again leaves a problem with another part as it is.
        resolves = current and (not options.only or current.step == options.only)
        if resolves:
            issues.clear(ctx, current)
        _write(ctx, flow, path, note, sections)
        for write in session.after:
            write(path)
        if (flow.flag and not options.only
                and (flow.finished is None or flow.finished(ctx, day))):
            vault.set_frontmatter(ctx, path, {flow.flag: True})
        if resolves:
            issues.resolved(ctx, current.id, "retried")
    if not options.only:
        issues.stop_retrying(ctx, flow.name, day)
    return {"status": "ran", "path": path, **session.info}


def _unresolved(ctx: Ctx, flow: Flow, session: Session, failure: guard.StepFailed,
                current: issues.Issue | None) -> dict:
    day, options = session.day, session.options
    said = {"class": failure.klass, "message": failure.message, "step": failure.step}
    if options.issue_id:
        current = issues.for_flow(ctx, flow.name, day)  # sync may have changed it meanwhile
        if current is None or current.id != options.issue_id:
            raise issues.gone(ctx, options.issue_id)
    if failure.klass == "transient" and current is not None:
        return {"status": "failed", **said}  # the issue stays as it is, to try again later
    if failure.klass == "transient":
        at = issues.back_off(ctx, flow.name, day)
        if at is not None:
            return {"status": "retry_later", "next_at": at.isoformat(timespec="seconds"), **said}
    issue_id = current.id if current else issues.new_id(flow.name, day)
    issue = issues.Issue(
        issue_id, flow.name, failure.klass, failure.step,
        failure.attempts + (current.attempts if current else 0), ctx.device.device_id,
        failure.usd + (current.cost if current else 0), failure.input_tokens, failure.model,
        day.isoformat(), message=failure.message)
    label, section = flow.places.get(failure.step, (flow.label, flow.section))
    type_name = issues.note_type_of(flow.name)
    note = registry.load(ctx.vault.root).note_type(type_name)
    with vault.write_lock(ctx):
        # What the steps before the failed one got is worth keeping.
        kept = {name: body() if callable(body) else body for name, body in session.kept.items()}
        if current:
            issues.clear(ctx, current)
        if kept:
            path = vault.ensure_note(ctx, type_name, day).path
            _write(ctx, flow, path, note, {n: b for n, b in kept.items() if n != section})
        issue = issues.put(ctx, issue, label=label, section=section, day=day)
    issues.save_details(ctx, issue_id, {
        "code": failure.code, "model": failure.model, "checks": failure.checks,
        "answer": failure.raw, "prompt": failure.prompt,
        "at": ctx.calendar().now().isoformat(timespec="seconds")})
    issues.stop_retrying(ctx, flow.name, day)
    return {"status": "issue", "issue": issue.as_json(), **said}


def dismiss(ctx: Ctx, issue_id: str) -> issues.Issue:
    """Take the placeholder out and leave the section to you.

    The flow counts as done for that day, or it would run again and write over you.
    """
    with fs.locked(ctx.state_dir / "flows.lock"), vault.write_lock(ctx):
        issue = issues.get(ctx, issue_id)
        issues.clear(ctx, issue)
        flow = FLOWS.get(issue.flow)
        if flow and flow.flag and (flow.finished is None
                                   or flow.finished(ctx, dt.date.fromisoformat(issue.date))):
            vault.set_frontmatter(ctx, issue.path, {flow.flag: True})
        issues.resolved(ctx, issue.id, "dismissed")
    issues.stop_retrying(ctx, issue.flow, dt.date.fromisoformat(issue.date))
    return issue


from . import plan, wrapup, weekly  # noqa: E402,F401  register the flows
