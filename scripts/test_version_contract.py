#!/usr/bin/env python3
from __future__ import annotations

import version_contract
from types import SimpleNamespace
from unittest.mock import call, patch
from version_contract import (
    Version,
    classify_next,
    advance_continuous,
    recorded_for_trigger,
    published_version_floor,
    render_properties,
    state_payload,
    version_from_properties,
)


def expect(actual, expected):
    assert actual == expected, f"expected {expected!r}, got {actual!r}"


def main() -> int:
    expect(
        version_from_properties(
            "versionMajor=1\nversionMinor=2\nversionPatch=3\nversionBuild=4\n"
        ),
        Version(1, 2, 3, 4),
    )
    expect(
        version_from_properties("major=7\nminor=8\npatch=9\n"),
        Version(7, 8, 9, 0),
    )
    expect(
        version_from_properties("versionMajor=5\n"),
        Version(5, 0, 0, 0),
    )

    # A repository that records versionName gets it rewritten with the four fields, in one write.
    rendered = render_properties(
        "versionBuild=1\nversionMajor=1\nversionMinor=84\nversionPatch=1\nversionCode=140010240\nversionName=1.84.1.1\n",
        Version(1, 85, 0, 1),
    )
    assert "versionName=1.85.0.1" in rendered.splitlines(), rendered
    assert "versionMinor=85" in rendered.splitlines() and "versionCode=140010240" in rendered.splitlines(), rendered
    # ...and one that does not record a name is not given one.
    assert "versionName" not in render_properties("versionMajor=1\n", Version(1, 2, 3, 4))

    # One push dispatches Play and GitHub runs of one commit: the second reuses the first's version.
    recorded = state_payload("abc", Version(1, 2, 3, 4), "run-1", "delivery-1")
    expect(recorded_for_trigger(recorded, "abc", "delivery-1"), Version(1, 2, 3, 4))
    # A new event on the same commit (a rebuild) advances instead.
    expect(recorded_for_trigger(recorded, "abc", "delivery-2"), None)
    # A different commit, or no trigger id, never reuses.
    expect(recorded_for_trigger(recorded, "def", "delivery-1"), None)
    expect(recorded_for_trigger(recorded, "abc", ""), None)
    # State written before trigger ids existed never matches.
    expect(recorded_for_trigger(state_payload("abc", Version(1, 2, 3, 4), "run-1"), "abc", "delivery-1"), None)
    expect(recorded_for_trigger("not json", "abc", "delivery-1"), None)

    expect(advance_continuous(Version(0, 10, 20, 691), Version(0, 10, 0, 0)),
           (Version(0, 10, 21, 692), "patch"))
    expect(advance_continuous(Version(0, 10, 20, 691), Version(0, 11, 0, 0)),
           (Version(0, 11, 0, 692), "minor"))
    expect(advance_continuous(Version(0, 11, 0, 692), Version(0, 11, 0, 0)),
           (Version(0, 11, 1, 693), "patch"))
    expect(advance_continuous(Version(0, 11, 999, 99999), None),
           (Version(0, 11, 1000, 100000), "patch"))
    previous = Version(3, 4, 5, 9)

    version, bump = classify_next(
        previous,
        "same",
        "same",
        Version(3, 4, 5, 9),
        "recompile",
    )
    expect((version, bump), (Version(3, 4, 6, 10), "patch"))

    # An owner-managed major/minor edit is authoritative even when it lowers
    # the numeric line; preserve the edited patch and lifetime build floor.
    version, bump = classify_next(
        Version(1, 0, 12, 87572),
        "old",
        "new",
        Version(0, 3, 1, 5),
        "Owner resets product version line",
        explicit_line_change=True,
    )
    expect((version, bump), (Version(0, 3, 2, 87573), "major"))

    # Explicit line-change detection requires an ancestor and compares the source
    # properties at that prior processed revision, not release tags or the current state.
    with patch.object(
        version_contract.subprocess,
        "run",
        return_value=SimpleNamespace(returncode=0, stdout="", stderr=""),
    ), patch.object(
        version_contract,
        "git_show",
        return_value="versionMajor=1\nversionMinor=0\nversionPatch=12\nversionBuild=87572\n",
    ):
        expect(
            version_contract.source_version_line_changed(
                "prior-sha", "new-sha", Version(0, 3, 1, 5)
            ),
            True,
        )
    with patch.object(
        version_contract.subprocess,
        "run",
        return_value=SimpleNamespace(returncode=1, stdout="", stderr=""),
    ):
        expect(
            version_contract.source_version_line_changed(
                "unrelated-sha", "new-sha", Version(0, 3, 1, 5)
            ),
            False,
        )

    # The same lower source line without proof of an explicit edit remains stale
    # input and cannot roll the allocator backwards.
    version, bump = classify_next(
        Version(1, 0, 12, 87572),
        "old",
        "new",
        Version(0, 3, 1, 5),
        "stale source",
    )
    expect((version, bump), (Version(1, 0, 13, 87573), "patch"))

    version, bump = classify_next(
        previous,
        "old",
        "new",
        Version(4, 99, 99, 99),
        "Owner changes major",
    )
    expect((version, bump), (Version(4, 0, 0, 100), "major"))

    version, bump = classify_next(
        previous,
        "old",
        "new",
        Version(3, 5, 99, 99),
        "AI feature version edit",
    )
    expect((version, bump), (Version(3, 5, 0, 100), "minor"))

    version, bump = classify_next(
        previous,
        "old",
        "new",
        Version(3, 4, 5, 9),
        "feat: add new functionality",
    )
    expect((version, bump), (Version(3, 5, 0, 10), "minor"))

    version, bump = classify_next(
        previous,
        "old",
        "new",
        Version(3, 4, 5, 9),
        "Refactor existing behavior\n\nVersion-Impact: minor",
    )
    expect((version, bump), (Version(3, 5, 0, 10), "minor"))

    version, bump = classify_next(
        previous,
        "old",
        "new",
        Version(3, 4, 99, 99),
        "fix: change existing behavior",
    )
    expect((version, bump), (Version(3, 4, 100, 100), "patch"))  # hand-edited counters are floors

    version, bump = classify_next(previous, "old", "new", Version(3, 4, 2, 9), "fix: stale source")
    expect((version, bump), (Version(3, 4, 6, 10), "patch"))  # a lower source patch never lowers it

    version, bump = classify_next(previous, "old", "new", Version(3, 4, 99, 1), "feat: wins over patch edit")
    expect((version, bump), (Version(3, 5, 0, 10), "minor"))

    version, bump = classify_next(
        previous,
        "old",
        "new",
        Version(3, 4, 5, 9),
        "docs: ordinary non-feature source change",
    )
    expect((version, bump), (Version(3, 4, 6, 10), "patch"))

    # Legacy rolling releases can have no four-part tag. Recover the actual
    # product's highest build without interpreting native three-part versions.
    floor = published_version_floor(
        Version(0, 8, 20, 1),
        "0.9.4.700\nlatest-debug-v0.10\n",
        "MCPserved-0.10.0.417-github-debug.apk\nMCPserved-0.10.0.346-linux.deb\nMCPserved-1.8.0.msi\nOther-99.99.99.99999.zip",
        "HereLiesAz/MCPserved",
    )
    expect(floor, Version(0, 10, 0, 700))
    expect(classify_next(floor, "same", "same", Version(0, 10, 0, 0), "")[0], Version(0, 10, 1, 701))
    # Literal expectations across consecutive allocations, including beyond the old field widths.
    previous = Version(1, 8, 98, 9998)
    prior_sha = "same"
    for sha, source, message, expected in [
        ("same", None, "rebuild", Version(1, 8, 99, 9999)),
        ("same", None, "rebuild", Version(1, 8, 100, 10000)),
        ("new", Version(1, 9, 0, 0), "feature", Version(1, 9, 0, 10001)),
        ("new", None, "rebuild", Version(1, 9, 1, 10002)),
        ("major", Version(2, 0, 0, 0), "owner bump", Version(2, 0, 0, 10003)),
    ]:
        version, _ = classify_next(previous, prior_sha, sha, source, message)
        expect(version, expected)
        previous, prior_sha = version, sha
    assert "versionMinorLast=9" in render_properties("versionMinorLast=8\n", Version(1, 9, 0, 10001)).splitlines()

    print("version contract regression test passed")
    # Default-branch-only families (Android releases) read and write state on the default
    # branch alone; any other ref computes a version but persists nothing.
    version_contract.default_branch = lambda repository: "main"
    rsb = version_contract.resolve_state_branch
    expect(rsb("o/r", "main", "branch", True), ("main", True, True))
    expect(rsb("o/r", "feature", "branch", True), ("main", False, False))
    expect(rsb("o/r", "1.2.3", "tag", True), ("main", False, False))
    expect(rsb("o/r", "feature", "branch"), ("feature", True, False))
    expect(rsb("o/r", "1.2.3", "tag"), ("main", True, False))
    # GitHub caps a single matrix at 256 jobs, but the account has more
    # repositories. A fixed 265-repository fixture must be partitioned
    # losslessly into 27 batches, not truncated to 256 or fail discovery.
    import json
    import subprocess
    from pathlib import Path

    controller = (Path(__file__).resolve().parents[1] / ".github/workflows/version-contract-sync.yml").read_text()
    assert "matrix.batch" in controller and "needs.discover.outputs.batches" in controller
    assert 'failed+=("$repository")' in controller, "every failure must be reported without skipping later repos"
    marker = "batches=\"$(jq -c '"
    assert marker in controller, "version-contract discover must partition the complete repository list"
    jq_filter = controller.split(marker, 1)[1].split("' <<<", 1)[0]
    names = [f"HereLiesAz/sample-{i:03d}" for i in range(265)]
    batches = json.loads(subprocess.check_output(["jq", "-c", jq_filter], input=json.dumps(names), text=True))
    expect(len(batches), 27)
    expect(len(batches[0]), 10)
    expect(len(batches[25]), 10)
    expect(len(batches[26]), 5)
    expect(batches[0][0], "HereLiesAz/sample-000")
    expect(batches[25][-1], "HereLiesAz/sample-259")
    expect(batches[-1][-1], "HereLiesAz/sample-264")
    expect([name for batch in batches for name in batch], names)

    # A self-versioned repository keeps its own single writer: the sync writes nothing.
    import sync_repository

    class NoWrites:
        def __getattr__(self, name):
            raise AssertionError(f"self-versioned repository touched GitHub via {name}")

    expect(sync_repository._ensure_version_contract(NoWrites(), "HereLiesAz/azphalt", "main", False)["status"], "self-versioned")
    # Conveyance keeps `version=` (its Maven version); only its central release writes it.
    expect(sync_repository._ensure_version_contract(NoWrites(), "HereLiesAz/Conveyance", "main", False)["status"], "self-versioned")

    # GitHub API 502/503/504 responses are transient: retry with bounded exponential
    # backoff, then succeed without changing the version-contract decision.
    transient = SimpleNamespace(returncode=1, stdout="", stderr="gh: API unavailable (HTTP 503)")
    success = SimpleNamespace(returncode=0, stdout="main\n", stderr="")
    with patch.object(version_contract.subprocess, "run", side_effect=[transient, transient, success]) as command, \
         patch.object(version_contract.time, "sleep") as sleep:
        expect(version_contract.run("gh", "api", "repos/o/r", "--jq", ".default_branch"), "main")
        expect(command.call_count, 3)
        expect(sleep.call_args_list, [call(1), call(2)])

    # Exhaustion raises the original command failure after four attempts.
    exhausted = SimpleNamespace(returncode=1, stdout="", stderr="HTTP 503 Service Unavailable")
    with patch.object(version_contract.subprocess, "run", return_value=exhausted) as command, \
         patch.object(version_contract.time, "sleep") as sleep:
        try:
            version_contract.run("gh", "api", "repos/o/r")
            raise AssertionError("expected RuntimeError after exhausted transient retries")
        except RuntimeError as exc:
            assert "HTTP 503" in str(exc), exc
        expect(command.call_count, 4)
        expect(sleep.call_args_list, [call(1), call(2), call(4)])

    # Non-transient errors fail immediately; retrying auth/permission errors hides
    # the real problem and only wastes runner time.
    denied = SimpleNamespace(returncode=1, stdout="", stderr="HTTP 403 Resource not accessible")
    with patch.object(version_contract.subprocess, "run", return_value=denied) as command, \
         patch.object(version_contract.time, "sleep") as sleep:
        try:
            version_contract.run("gh", "api", "repos/o/r")
            raise AssertionError("expected immediate RuntimeError for HTTP 403")
        except RuntimeError as exc:
            assert "HTTP 403" in str(exc), exc
        expect(command.call_count, 1)
        expect(sleep.call_count, 0)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
