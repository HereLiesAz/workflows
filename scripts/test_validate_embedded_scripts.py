#!/usr/bin/env python3
"""Run validate-controller.yml's embedded Bash/Python check against fixture workflows."""
from __future__ import annotations

import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/validate-controller.yml"
OPEN = "          python - <<'PY'\n          from pathlib import Path\n"


def checker() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index(OPEN) + len("          python - <<'PY'\n")
    return textwrap.dedent(text[start:text.index("          PY\n", start)])


def check(workflow: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        (root / ".github/workflows").mkdir(parents=True)
        (root / ".github/workflows/fixture.yml").write_text(textwrap.dedent(workflow), encoding="utf-8")
        return subprocess.run(["python3", "-c", checker()], cwd=root, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)


HEADER = "on: push\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"


class ValidateEmbeddedTest(unittest.TestCase):
    def test_a_valid_workflow_passes(self):
        result = check(HEADER + "      - run: |\n          echo ok\n")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_python_heredoc_with_a_redirection_is_compiled(self):
        body = HEADER + "      - run: |\n          python - <<'PY' >> \"$GITHUB_OUTPUT\"\n          def broken(:\n          PY\n"
        result = check(body)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SyntaxError", result.stderr)

    def test_python_heredoc_without_a_redirection_is_still_compiled(self):
        result = check(HEADER + "      - run: |\n          python - <<'PY'\n          def broken(:\n          PY\n")
        self.assertNotEqual(result.returncode, 0)

    def test_steps_without_an_explicit_shell_get_a_bash_syntax_check(self):
        result = check(HEADER + "      - run: |\n          if true; then\n            echo missing fi\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid Bash", result.stderr)

    def test_windows_steps_without_a_shell_are_not_parsed_as_bash(self):
        result = check("on: push\njobs:\n  j:\n    runs-on: windows-latest\n    steps:\n"
                       "      - run: |\n          if (true) { Write-Host hi }\n")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
