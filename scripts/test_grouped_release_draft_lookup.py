#!/usr/bin/env python3
"""release_json must see a draft release: `releases/tags/{tag}` only returns published ones."""
from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / ".github/actions/minor-grouped-release/publish.py"
tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
wanted = {"draft_release_json", "release_json"}
declarations = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
assert {node.name for node in declarations} == wanted
code = compile(ast.Module(body=declarations, type_ignores=[]), str(SOURCE), "exec")


def lookup(tag: str, releases: list[dict], published: dict | None = None, tag_status: str = "HTTP 404"):
    calls: list[list[str]] = []

    class FakeProcess:
        PIPE = subprocess.PIPE

        @staticmethod
        def run(args, **kwargs):
            calls.append(args)
            endpoint = args[2]
            if "releases/tags/" in endpoint:
                if published is not None:
                    return subprocess.CompletedProcess(args, 0, json.dumps(published), "")
                return subprocess.CompletedProcess(args, 1, "", tag_status)
            page = int(endpoint.rsplit("page=", 1)[1])
            chunk = releases[(page - 1) * 100:page * 100]
            return subprocess.CompletedProcess(args, 0, json.dumps(chunk), "")

    def fake_fail(message):
        raise SystemExit(message)

    namespace = {"repo": "HereLiesAz/demo", "subprocess": FakeProcess, "json": json, "fail": fake_fail}
    exec(code, namespace)
    return namespace["release_json"](tag), calls


draft = {"tag_name": "1.2", "draft": True, "id": 7}
other = {"tag_name": "1.1", "draft": False, "id": 3}

found, _ = lookup("1.2", [other, draft])
assert found == draft, "a draft left by an interrupted release must be found"

found, calls = lookup("1.2", [other], published={"tag_name": "1.2", "draft": False})
assert found["draft"] is False and len(calls) == 1, "a published release needs no listing"

found, _ = lookup("1.9", [other, draft])
assert found is None, "no release and no draft is still None"

# A published (non-draft) entry in the list is never mistaken for a draft.
found, _ = lookup("1.1", [other])
assert found is None

# Drafts beyond the first page are still found.
filler = [{"tag_name": f"0.{i}", "draft": False} for i in range(100)]
found, _ = lookup("1.2", filler + [draft])
assert found == draft

try:
    lookup("1.2", [], tag_status="HTTP 500")
except SystemExit as error:
    assert "Could not look up" in str(error)
else:
    raise AssertionError("a server error must not read as 'no release'")

print("grouped release: draft releases are found by the tag lookup.")
