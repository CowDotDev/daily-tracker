"""A stand-in for the Copilot CLI: a real program that answers what a test queued.

It lives inside the test's sandbox, which is what lets dt run it at all.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Lines the real CLI (1.0.129) prints, recorded on Linux.
SIGNED_OUT = "Error: No authentication information found.\n"
NO_MODEL = '\nExecution failed: Model "claude-nope" is not available.\n'
NO_NETWORK = ("Error: Failed to load models\n\nError: Failed native model HTTP request: error "
              "sending request for url (https://api.example/meta): client error (Connect): "
              "tcp connect error: Connection refused (os error 111) [ECONNREFUSED]\n")

_SCRIPT = '''
import json, os, sys, time
from pathlib import Path

here = Path(__file__).parent
args = sys.argv[1:]
if "--version" in args:
    print("GitHub Copilot CLI 1.0.129.")
    sys.exit(0)
prompt = sys.stdin.buffer.read().decode("utf-8")
model = args[args.index("--model") + 1]
with open(here / "calls.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps({
        "args": args, "model": model, "prompt": prompt, "cwd": os.getcwd(),
        "home": os.environ.get("COPILOT_HOME"),
        "provider": sorted(k for k in os.environ if k.startswith("COPILOT_PROVIDER"))}) + "\\n")
waiting = here / "queue.json"
queue = json.loads(waiting.read_text(encoding="utf-8")) if waiting.exists() else []
answer = queue.pop(0) if queue else {"text": "OK"}
waiting.write_text(json.dumps(queue), encoding="utf-8")
time.sleep(answer.get("sleep", 0))
if answer.get("usage", True) and not answer.get("exit"):
    tokens = {"inputTokens": 4004, "outputTokens": 10, "cacheReadTokens": 1700,
              "cacheWriteTokens": 2300}
    nano = answer.get("nano", 31104000)
    Path(args[args.index("--usage-output-file") + 1]).write_text(json.dumps(
        {"totalNanoAiu": nano, "modelMetrics": {model: {"usage": tokens}}}), encoding="utf-8")
sys.stdout.buffer.write(answer.get("text", "").encode("utf-8"))
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("exit", 0))
'''


class FakeCopilot:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        script = folder / "copilot.py"
        script.write_text(_SCRIPT, encoding="utf-8")
        if os.name == "nt":
            self.path = folder / "copilot.cmd"
            self.path.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
        else:
            self.path = folder / "copilot"
            self.path.write_text(f"#!{sys.executable}\n{_SCRIPT}", encoding="utf-8")
            self.path.chmod(0o755)

    def answer(self, *answers) -> None:
        """Queue answers: text, or a dict with text, exit, stderr, sleep, nano, usage."""
        queue = [{"text": a} if isinstance(a, str) else a for a in answers]
        (self.folder / "queue.json").write_text(json.dumps(queue), encoding="utf-8")

    def calls(self) -> list[dict]:
        log = self.folder / "calls.jsonl"
        if not log.exists():
            return []
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        for call in calls:  # dt writes it as text, so Windows sends \r\n
            call["prompt"] = call["prompt"].replace("\r\n", "\n")
        return calls
