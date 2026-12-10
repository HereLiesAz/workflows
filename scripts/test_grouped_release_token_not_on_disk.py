#!/usr/bin/env python3
"""The grouped-release publisher must authenticate git without writing the token to .git/config."""
from __future__ import annotations

import ast
import base64
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / ".github/actions/minor-grouped-release/publish.py"
TOKEN = "ghs_fake_token_value"


def load_auth_env():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "git_auth_env")
    scope = {"os": os, "base64": base64}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), scope)
    return scope["git_auth_env"]


class TokenNotOnDiskTest(unittest.TestCase):
    def test_no_remote_url_carries_the_token(self):
        text = SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("x-access-token:{os.environ['GH_TOKEN']}@", text)
        self.assertNotIn('"set-url"', text.split("def tag_target")[0].replace(
            'git("remote", "set-url", "origin", f"https://github.com/{repo}.git")', ""))

    def test_every_network_git_call_is_authenticated_per_command(self):
        text = SOURCE.read_text(encoding="utf-8")
        self.assertIn('"fetch", "--force", "--tags", "origin", env=git_auth_env()', text)
        self.assertEqual(text.count('["git", "push", "origin", ref],\n        env=git_auth_env(),'), 2)

    def test_inherited_checkout_header_is_reset_without_modifying_config(self):
        os.environ["GH_TOKEN"] = TOKEN
        with tempfile.TemporaryDirectory() as raw:
            subprocess.run(["git", "init", "-q", raw], check=True)
            key = "http.https://github.com/.extraheader"
            subprocess.run(["git", "-C", raw, "config", "--add", key,
                            "AUTHORIZATION: basic old_checkout_header"], check=True)
            config = Path(raw) / ".git/config"
            original = config.read_bytes()
            values = subprocess.run(["git", "-C", raw, "config", "--get-all", key],
                                    env=load_auth_env()(), text=True,
                                    stdout=subprocess.PIPE, check=True).stdout.splitlines()
            # Git's documented empty-value reset clears the previous header list.
            reset = values.index("")
            self.assertIn("AUTHORIZATION: basic old_checkout_header", values[:reset])
            self.assertEqual(values[reset + 1:], [
                "AUTHORIZATION: basic " + base64.b64encode(
                    f"x-access-token:{TOKEN}".encode()).decode()
            ])
            self.assertEqual(config.read_bytes(), original)

    def test_header_reaches_git_but_never_the_repository_config(self):
        os.environ["GH_TOKEN"] = TOKEN
        env = load_auth_env()()
        with tempfile.TemporaryDirectory() as raw:
            subprocess.run(["git", "init", "-q", raw], check=True)
            subprocess.run(["git", "-C", raw, "remote", "add", "origin", "https://github.com/o/r.git"], check=True)
            seen = subprocess.run(["git", "-C", raw, "config", "--get", "http.https://github.com/.extraheader"],
                                  env=env, text=True, stdout=subprocess.PIPE, check=True).stdout
            expected = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
            self.assertIn(expected, seen)
            on_disk = (Path(raw) / ".git/config").read_text()
            self.assertNotIn(TOKEN, on_disk)
            self.assertNotIn(expected, on_disk)


if __name__ == "__main__":
    unittest.main()
