import contextlib
import io
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import probe_os  # noqa: E402


class Probe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_store_report_holds_counts_but_no_names(self):
        sessions = self.root / ".codex/sessions/2026/secret-project"
        sessions.mkdir(parents=True)
        (sessions / "rollout-secret.jsonl").write_text("secret text")
        (sessions / "notes.secretext").write_text("x")
        report = probe_os.agent_stores(self.root)
        self.assertEqual(report["codex"]["files"], {".jsonl": 1, "other": 1})
        self.assertFalse(report["gemini-cli"]["default_folder"])
        self.assertNotIn("secret", json.dumps(report))

    def test_full_run_leaks_no_home_or_host_and_makes_no_llm_call(self):
        output = io.StringIO()
        with mock.patch.object(probe_os, "llm_call") as llm, contextlib.redirect_stdout(output):
            self.assertEqual(probe_os.main([]), 0)
        llm.assert_not_called()
        text = output.getvalue()
        self.assertNotIn(str(Path.home()), text)
        if len(socket.gethostname()) > 3:
            self.assertNotIn(socket.gethostname(), text)
        self.assertIn("filesystem", json.loads(text))

    def test_failed_check_reports_the_type_only(self):
        with mock.patch.object(probe_os, "appearance", side_effect=OSError("/home/someone/private")):
            report = probe_os.build_report(self.root, self.root)
        self.assertEqual(report["appearance"], {"error": "OSError"})

    def test_mac_management_answers_are_parsed(self):
        def fake(args, **kwargs):
            out = "assessments enabled\n" if args[0] == "spctl" else "Enrolled via DEP: No\nMDM enrollment: Yes (User Approved)\n"
            return subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(probe_os.sys, "platform", "darwin"), mock.patch.object(probe_os, "run", fake):
            report = probe_os.mac_security()
        self.assertEqual((report["gatekeeper_enabled"], report["managed_device"], report["enrolled_by_organisation"]), (True, "Yes", "No"))

    def test_throwaway_note_is_removed(self):
        with mock.patch.object(probe_os.time, "sleep"):
            report = probe_os.obsidian_replace(self.root, rounds=3, wait=lambda prompt: "")
        self.assertEqual(report, {"replacements": {"ok": 3}})
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
