#!/usr/bin/env python3
"""jules-dispatch starts a PR-creating session from issue text: the issue path must be author-gated like comments."""
from pathlib import Path

text = (Path(__file__).resolve().parents[1] / ".github/workflows/jules-dispatch.yml").read_text(encoding="utf-8")
branch = text.split('elif event_name == "issues":', 1)[1].split("elif event_name in", 1)[0]
assert 'author_association' in branch and "in allowed" in branch, "the issues path must check author_association"
assert '"type") == "User"' in branch, "the issues path must refuse bot authors"
print("jules dispatch gate test passed")
