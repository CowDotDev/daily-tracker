"""The bundled agent sources (plan §10.2). Formats: docs/formats.md.

None of these is a public API. Each adapter keeps what it knows about one format
to itself, and says so (`FormatError`) when the logs stop looking like it.
"""

from __future__ import annotations

from .antigravity import Antigravity
from .claude_code import ClaudeCode
from .codex import Codex
from .copilot import Copilot
from .gemini_cli import GeminiCli
from .opencode import OpenCode

BUNDLED = (ClaudeCode, Codex, Copilot, OpenCode, GeminiCli, Antigravity)
