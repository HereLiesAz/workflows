#!/usr/bin/env python3
"""GitHub filter globs: `*` stays in a segment, `**` crosses `/`; a tag push ignores `paths`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dispatch_request import _event_trigger, _glob_match as m  # noqa: E402

cases = [
    ("build.kt", "**/*.kt", True),
    ("a/b/c.kt", "**/*.kt", True),
    ("a/b/c.kts", "**/*.kt", False),
    ("docs/a.md", "docs/*", True),
    ("docs/a/b.md", "docs/*", False),
    ("docs/a/b.md", "docs/**", True),
    ("app/src/x.kt", "app/**", True),
    ("release/1.2", "release/*", True),
    ("release/1/2", "release/*", False),
    ("v1.2.3", "v*", True),
    ("v1.2.3", "v[0-9]*", True),
    ("x1.2", "v*", False),
    ("aab", "a+b", True),
    ("b", "a+b", False),
    ("main", "main", True),
    ("README.md", "*.md", True),
    ("docs/README.md", "*.md", False),
    ("docs/README.md", "**.md", True),
]
for value, pattern, want in cases:
    assert m(value, pattern) is want, f"{pattern!r} vs {value!r}: wanted {want}"
doc = {"on": {"push": {"tags": ["v*"], "paths": ["src/**"]}}}
assert _event_trigger(doc, "push", {"ref": "refs/tags/v1.0"}, []) == "push", "a tag push ignores paths"
doc = {"on": {"push": {"branches": ["main"], "paths": ["src/**"]}}}
assert _event_trigger(doc, "push", {"ref": "refs/heads/main"}, ["README.md"]) is None
assert _event_trigger(doc, "push", {"ref": "refs/heads/main"}, ["src/a/b.kt"]) == "push"
print("dispatch glob regression test passed")
