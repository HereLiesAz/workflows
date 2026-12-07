#!/usr/bin/env python3
"""A failing repository must not stop the scheduled routing of the others; a timed-out write is never replayed."""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatch_schedule  # noqa: E402
import sync_repository_catalog as core  # noqa: E402

# 1. Schedule: the first repository's lookup raises; later ones are still processed; the run fails.
with mock.patch.object(dispatch_schedule, "GitHub") as gh_class:
    gh = gh_class.return_value
    seen: list[str] = []

    def repo(name):
        seen.append(name)
        if len(seen) == 1:
            raise RuntimeError("404 repository moved")
        return {"archived": True}

    gh.repo.side_effect = repo
    out = io.StringIO()
    # Every registered workflow is due on this tick, so every repository is looked up.
    with mock.patch.object(dispatch_schedule, "schedule_crons", return_value=["0 0 * * *"]), \
            mock.patch.object(sys, "argv", ["dispatch_schedule", "--schedule", "0 0 * * *"]), redirect_stdout(out):
        rc = dispatch_schedule.main()
assert rc == 1, "a failed repository fails the run"
assert len(seen) > 1, "later repositories were still visited"
report = json.loads(out.getvalue())
assert any(item.get("status") == "failed" for item in report["results"])

# 1b. A tick that no registered workflow is scheduled for spends no GitHub API calls at all.
with mock.patch.object(dispatch_schedule, "GitHub") as gh_class:
    gh = gh_class.return_value
    out = io.StringIO()
    with mock.patch.object(dispatch_schedule, "schedule_crons", return_value=[]), \
            mock.patch.object(sys, "argv", ["dispatch_schedule", "--schedule", "0 0 * * *"]), redirect_stdout(out):
        rc = dispatch_schedule.main()
    assert rc == 0, out.getvalue()
    assert gh.repo.call_count == 0 and gh.json.call_count == 0, "no API calls when nothing is due"

# 2. API client: a network timeout is retried for GET (4 attempts), never for a write.
calls = {"n": 0}


def boom(*_a, **_k):
    calls["n"] += 1
    raise urllib.error.URLError("timed out")


client = core.GitHub("token")
with mock.patch("urllib.request.urlopen", boom), mock.patch("time.sleep"):
    for method, want in (("GET", 4), ("POST", 1)):
        calls["n"] = 0
        try:
            client.request(method, "/repos/o/r/dispatches", {} if method == "POST" else None)
        except core.ApiError:
            pass
        assert calls["n"] == want, f"{method} tried {calls['n']} times, wanted {want}"
print("schedule isolation regression test passed")
