"""Every agent source against the contract kit, one class for each surface and layout."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from support import Sandbox

import harness_fixtures as fixtures
from harness_contract import Contract

from daily_tracker.harness import registry

SPEC = Path(__file__).parent / "fixtures" / "harness" / "example-agent.yaml"


class CodexCli(Contract, Sandbox):
    builder_class, surface_name = fixtures.Codex, "cli"


class CodexDesktop(Contract, Sandbox):
    builder_class, surface_name = fixtures.Codex, "desktop"


class CodexIde(Contract, Sandbox):
    builder_class, surface_name = fixtures.Codex, "ide"


class ClaudeCodeCli(Contract, Sandbox):
    builder_class, surface_name = fixtures.ClaudeCode, "cli"


class ClaudeCodeDesktop(Contract, Sandbox):
    builder_class, surface_name = fixtures.ClaudeCode, "desktop"


class ClaudeCodeIde(Contract, Sandbox):
    builder_class, surface_name = fixtures.ClaudeCode, "ide"


class CopilotCli(Contract, Sandbox):
    builder_class, surface_name = fixtures.Copilot, "cli"


class CopilotApp(Contract, Sandbox):
    builder_class, surface_name = fixtures.Copilot, "desktop"


class CopilotVsCode(Contract, Sandbox):
    builder_class, surface_name = fixtures.Copilot, "ide"


class OpenCodeSessionParts(Contract, Sandbox):
    builder_class = fixtures.OpenCodeSessionParts


class OpenCodeDatabase(Contract, Sandbox):
    builder_class = fixtures.OpenCode


class OpenCodeOlderDatabase(Contract, Sandbox):
    builder_class = fixtures.OpenCodeParts


class OpenCodeJsonFiles(Contract, Sandbox):
    builder_class = fixtures.OpenCodeFiles


class GeminiCli(Contract, Sandbox):
    builder_class = fixtures.GeminiCli


class GeminiCliOldFiles(Contract, Sandbox):
    builder_class = fixtures.GeminiCliLegacy


class AntigravityDesktop(Contract, Sandbox):
    builder_class, surface_name = fixtures.Antigravity, "desktop"


class AntigravityIde(Contract, Sandbox):
    builder_class, surface_name = fixtures.Antigravity, "ide"


class AntigravityCli(Contract, Sandbox):
    builder_class, surface_name = fixtures.Antigravity, "cli"


class DeclarativeSpec(Contract, Sandbox):
    builder_class = fixtures.Declarative

    def point_at(self, path):
        folder = registry.spec_dir()
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(SPEC, folder / SPEC.name)
        super().point_at(path)


if __name__ == "__main__":
    unittest.main()
