#!/usr/bin/env python3
"""Regression test: a huge push event is shrunk below GitHub's workflow_dispatch input cap."""
from __future__ import annotations

import json

from dispatch_request import MAX_DISPATCH_EVENT_JSON, MAX_DISPATCH_INPUTS_JSON, _event_json_for_dispatch, _fit_dispatch_inputs, _truncate_long_strings

small = {"ref": "refs/heads/main", "commits": [{"id": "a", "message": "m", "added": ["x"]}]}
assert json.loads(_event_json_for_dispatch(small)) == small

big = {
    "ref": "refs/heads/main",
    "head_commit": {"id": "h", "message": "merge"},
    "commits": [
        {"id": str(i), "message": "c" * 200, "added": [f"f{j}" for j in range(40)], "modified": ["m"] * 40,
         "removed": ["r"] * 40}
        for i in range(400)
    ],
}
text = _event_json_for_dispatch(big)
assert len(text) <= MAX_DISPATCH_EVENT_JSON, len(text)
out = json.loads(text)
assert out["head_commit"] == big["head_commit"] and out["ref"] == big["ref"]
# Every kept commit loses all three file lists, at least one commit survives, and only input
# commits (unchanged apart from the lists) come out.
assert out["commits"], "the commit list must not be dropped entirely"
assert all(not {"added", "modified", "removed"} & c.keys() for c in out["commits"])
by_id = {c["id"]: c for c in big["commits"]}
assert all(c == {k: v for k, v in by_id[c["id"]].items() if k not in {"added", "modified", "removed"}}
           for c in out["commits"])

# head_commit file lists and a bloated repository object shrink when commits alone are not enough.
fat = {
    "ref": "refs/heads/main",
    "commits": [],
    "head_commit": {"id": "h", "message": "m", "added": [f"file{i}.kt" for i in range(5000)]},
    "repository": {"id": 1, "full_name": "o/r", "description": "d" * 50_000, "owner": {"id": 2, "login": "o", "x": "y"}},
}
out = json.loads(_event_json_for_dispatch(fat))
assert "added" not in out["head_commit"] and out["repository"] == {"id": 1, "full_name": "o/r", "owner": {"id": 2, "login": "o"}}

# A pull_request event whose bulk is API links, nested repo objects and a long body still fits,
# and every field the workflows read survives.
def _repo(n):
    return {"id": n, "name": "r", "full_name": "o/r", "fork": False, "private": True, "default_branch": "main",
            "owner": {"id": 2, "login": "o", "avatar_url": "u" * 200},
            "description": "d" * 3000, **{f"k{i}_url": "https://api.github.com/" + "x" * 80 for i in range(60)}}

pr = {
    "action": "synchronize",
    "number": 7,
    "pull_request": {
        "number": 7,
        "title": "t",
        "body": "b" * 30_000,
        "html_url": "https://github.com/o/r/pull/7",
        "head": {"sha": "abc", "ref": "feat", "repo": _repo(1)},
        "base": {"sha": "def", "ref": "main", "repo": _repo(1)},
        "_links": {f"l{i}": {"href": "h" * 100} for i in range(50)},
        **{f"p{i}_url": "https://api.github.com/" + "y" * 100 for i in range(80)},
    },
}
assert len(json.dumps(pr, separators=(",", ":"))) > MAX_DISPATCH_EVENT_JSON
text = _event_json_for_dispatch(pr)
assert len(text) <= MAX_DISPATCH_EVENT_JSON, len(text)
out = json.loads(text)
assert out["action"] == "synchronize" and out["number"] == 7
p_ = out["pull_request"]
assert p_["head"]["sha"] == "abc" and p_["head"]["ref"] == "feat" and p_["base"]["ref"] == "main"
assert p_["head"]["repo"]["fork"] is False and p_["head"]["repo"]["full_name"] == "o/r"
assert p_["html_url"] == pr["pull_request"]["html_url"] and p_["number"] == 7 and p_["title"] == "t"
assert "_links" not in p_ and not any(k.endswith("_url") and k != "html_url" for k in p_)

# A body alone that is too long is truncated rather than failing the dispatch.
long_body = {"action": "opened", "issue": {"number": 1, "title": "t", "body": "z" * 90_000}}
out = json.loads(_event_json_for_dispatch(long_body))
assert out["issue"]["number"] == 1 and out["issue"]["title"] == "t" and 0 < len(out["issue"]["body"]) < 40_000

# Truncation is visible, keeps the leading @jules command, and never cuts identifiers.
cmd = "@jules /review " + "x" * 90_000
ev = {
    "action": "created",
    "comment": {"id": 9, "body": cmd, "html_url": "https://github.com/o/r/issues/1#c"},
    "issue": {"number": 1, "title": "keep this title", "body": "y" * 60_000},
    "pull_request": {"head": {"ref": "r" * 255, "sha": "a" * 40}, "title": "pr title", "body": "q" * 60_000},
}
text = _event_json_for_dispatch(ev)
assert len(text) <= MAX_DISPATCH_EVENT_JSON, len(text)
out = json.loads(text)
cb = out["comment"]["body"]
assert cb.startswith("@jules /review ") and "[truncated by dispatch:" in cb and "characters omitted]" in cb
assert len(cb) < len(cmd)
for body in (out["issue"]["body"], out["pull_request"]["body"]):
    assert "[truncated by dispatch:" in body
assert out["issue"]["title"] == "keep this title" and out["pull_request"]["title"] == "pr title"
assert out["pull_request"]["head"]["ref"] == "r" * 255 and out["pull_request"]["head"]["sha"] == "a" * 40
assert out["comment"]["id"] == 9 and out["comment"]["html_url"] == ev["comment"]["html_url"]
# A body just over the cap is never "cut" into something longer than the original.
assert _truncate_long_strings({"body": "z" * 4010}, 4000) == {"body": "z" * 4010}

# The whole inputs object fits GitHub's total cap, even when other inputs are large.
inputs = {
    "target_repository": "o/r",
    "target_vars_json": json.dumps({"V": "v" * 25_000}),
    "target_event_json": json.dumps(big, separators=(",", ":")),
}
fitted = _fit_dispatch_inputs(inputs, big)
assert len(json.dumps(fitted, separators=(",", ":"))) <= MAX_DISPATCH_INPUTS_JSON
assert json.loads(fitted["target_event_json"])["head_commit"] == big["head_commit"]
assert fitted["target_vars_json"] == inputs["target_vars_json"]
print("dispatch event size ok")
