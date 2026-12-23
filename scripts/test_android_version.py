#!/usr/bin/env python3
"""Regression tests for the single Android versioning rule (.github/actions/android-version)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "android_version", Path(__file__).resolve().parents[1] / ".github/actions/android-version/version.py"
)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

props = v.parse_properties("versionMajor=0\nversionMinor=11\nversionPatch=7\nversionBuild=1\n")
assert v.next_pair(props, 0) == (1, "0.11.8.2"), "first release: code 1, patch and build +1"
assert v.next_pair(props, 110070001) == (110070002, "0.11.8.2"), "Play's highest wins, plus exactly one"

recorded = v.parse_properties("versionMajor=1\nversionMinor=2\nversionPatch=3\nversionCode=57\nversionName=1.2.3.9\n")
assert v.next_pair(recorded, 40) == (58, "1.2.4.10"), "recorded code wins over a lower Play code"
assert v.next_pair(recorded, 57) == (58, "1.2.4.10"), "equal codes still advance by one"

bumped = v.parse_properties("versionMajor=1\nversionMinor=3\nversionPatch=0\nversionCode=57\nversionName=1.2.3.9\n")
assert v.next_pair(bumped, 0) == (58, "1.3.0.10"), "minor advance resets patch; build advances"

text = "# header\nversionMajor=1\nversionBuild=9\nversionName=old\nother=x\n"
out = v.render_recorded(text, 58, "1.2.4.10")
assert out == "# header\nversionMajor=1\nversionBuild=10\nversionName=1.2.4.10\nother=x\nversionCode=58\n", out
assert v.render_recorded("", 1, "0.0.0.1") == "versionCode=1\nversionName=0.0.0.1\nversionBuild=1\n"
assert v.render_recorded("versionCode=90\nversionName=1.2.3.9\n", 58, "") == "versionCode=90\nversionName=1.2.3.9\n", \
    "a recorded versionCode is never lowered"
assert v.render_recorded("versionCode=57\nversionName=1.2.3.9\nversionBuild=9\n", 58) == \
    "versionCode=58\nversionName=1.2.3.9\nversionBuild=9\n", "code-only record leaves the name alone"

lowered = v.render_recorded("versionCode=20\nversionName=1.0.0.5\nversionBuild=5\n", 10, "1.0.0.3")
assert lowered == "versionCode=20\nversionName=1.0.0.5\nversionBuild=5\n", "an older record lowers no field"

# Public version counters are independent of Play's code and old field widths.
advanced = v.parse_properties("versionMajor=1\nversionMinor=8\nversionPatch=99\nversionBuild=10000\nversionName=1.8.99.10000\n")
assert v.next_pair(advanced, 500) == (501, "1.8.100.10001")
changed_minor = v.parse_properties("versionMajor=1\nversionMinor=9\nversionPatch=0\nversionBuild=0\nversionName=1.8.100.10001\n")
assert v.next_pair(changed_minor, 501) == (502, "1.9.0.10002")
rendered = v.render_recorded("versionMajor=1\nversionMinor=9\nversionPatch=0\nversionBuild=0\nversionMinorLast=8\n", 502, "1.9.0.10002")
assert v.next_pair(v.parse_properties(rendered), 502) == (503, "1.9.1.10003")
assert v.render_recorded("versionCode=20\nversionName=1.9.1.10003\nversionBuild=10003\n", 21, "1.9.0.10002") == (
    "versionCode=21\nversionName=1.9.1.10003\nversionBuild=10003\n"
)

# QuicLoc's existing file is app/version.properties, not the root contract.
# Gradle increments VERSION_C and VERSION_D once on each assemble/bundle.
legacy = v.parse_properties("VERSION_A=1\nVERSION_B=3\nVERSION_C=25\nVERSION_D=2035\n")
assert v.recorded_pair(legacy) == (2035, [1, 3, 25, 2035])
assert v.next_pair(legacy, 0) == (2036, "1.3.26.2036")
assert v.next_pair(legacy, 2081) == (2082, "1.3.26.2082")
assert v.render_recorded("# header\nVERSION_A=1\nVERSION_B=3\nVERSION_C=25\nVERSION_D=2035\n", 2082, "1.3.26.2082") == (
    "# header\nVERSION_A=1\nVERSION_B=3\nVERSION_C=26\nVERSION_D=2082\n"
)
assert v.render_recorded("VERSION_A=1\nVERSION_B=3\nVERSION_C=26\nVERSION_D=2082\n", 2082, "1.3.26.2082") == (
    "VERSION_A=1\nVERSION_B=3\nVERSION_C=26\nVERSION_D=2082\n"
), "a second publisher must not bump the same successful release"
assert v.render_recorded("VERSION_A=1\nVERSION_B=3\nVERSION_C=29\nVERSION_D=2100\n", 2082, "1.3.26.2082") == (
    "VERSION_A=1\nVERSION_B=3\nVERSION_C=29\nVERSION_D=2100\n"
), "recording an older release must never lower app/version.properties"

# Both Android workflows use the shared version allocator, but only the Play publisher
# may query Play. A GitHub APK must remain publishable when Play suspends an app or is unavailable.
root = Path(__file__).resolve().parents[1]
play_workflow = (root / ".github/workflows/android-play-release.yml").read_text(encoding="utf-8")
github_workflow = (root / ".github/workflows/android-github-release.yml").read_text(encoding="utf-8")
for name, text in (("android-play-release.yml", play_workflow), ("android-github-release.yml", github_workflow)):
    assert "HereLiesAz/workflows/.github/actions/android-version@" in text, f"{name} must use the android-version action"
    assert "outputs.android_version_code" not in text, f"{name} must not use the version-name encoding"
assert 'service-account-json: ${{ secrets.PLAY_SERVICE_ACCOUNT_JSON }}' in play_workflow, "Play release must reconcile against Play's lifetime versionCode floor"
assert 'service-account-json: ""' in github_workflow, "GitHub APK release must not depend on Play credentials or API availability"
assert "secrets.PLAY_SERVICE_ACCOUNT_JSON" not in github_workflow, "GitHub APK release must not access Play credentials"
# Any supplied Firebase config must match the profile package before Gradle runs.
inject_step = github_workflow.split("- name: Inject optional project configuration", 1)[1].split("- name:", 1)[0]
assert "if [ -n \"$GOOGLE_SERVICES\" ] && [ -n \"$expected_package\" ]; then" in inject_step
assert "GOOGLE_SERVICES must contain a Firebase client" in inject_step
# A Play edit replaced by another run mid-read is re-read, not fatal.
import sys
import types


class FakeHttpError(Exception):
    def __init__(self, status, content):
        super().__init__(content)
        self.resp = types.SimpleNamespace(status=status)
        self.content = content


class Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self, num_retries=0):
        return self.fn()


class FakeEdits:
    def __init__(self):
        self.inserts = 0

    def insert(self, packageName, body):
        self.inserts += 1
        return Call(lambda: {"id": f"e{self.inserts}"})

    def delete(self, packageName, editId):
        def run():
            if editId == "e1":
                raise FakeHttpError(400, b"This Edit has been deleted.")
        return Call(run)

    def bundles(self):
        return types.SimpleNamespace(list=lambda packageName, editId: Call(lambda: {"bundles": [{"versionCode": "41"}]}))

    def apks(self):
        def listing(packageName, editId):
            def run():
                if editId == "e1":
                    raise FakeHttpError(400, b"This Edit has been deleted.")
                return {"apks": [{"versionCode": "42"}]}
            return Call(run)
        return types.SimpleNamespace(list=listing)

    def tracks(self):
        return types.SimpleNamespace(list=lambda packageName, editId: Call(lambda: {"tracks": []}))


fake = FakeEdits()
for name, attrs in {
    "google": {},
    "google.oauth2": {},
    "google.oauth2.service_account": {"Credentials": types.SimpleNamespace(from_service_account_info=lambda info, scopes: None)},
    "googleapiclient": {},
    "googleapiclient.discovery": {"build": lambda *a, **k: types.SimpleNamespace(edits=lambda: fake)},
    "googleapiclient.errors": {"HttpError": FakeHttpError},
}.items():
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
sys.modules["google.oauth2"].service_account = sys.modules["google.oauth2.service_account"]
v.time.sleep = lambda seconds: None
assert v.play_highest_code("{}", "com.example") == 42, "a replaced edit is re-read on a fresh edit"
assert fake.inserts == 2

# GitHub API helper sends User-Agent, retries transient reads and rate-limited writes,
# logs error bodies, and never retries permission failures or 5xx writes.
import io
import json as _json
import urllib.error as _urlerr
import urllib.request as _urlreq

_orig_urlopen = _urlreq.urlopen
try:
    _seen_headers: list[dict[str, str]] = []
    _responses: list[object] = []

    def _fake_urlopen(req, timeout=60):
        _seen_headers.append({k.lower(): val for k, val in req.header_items()})
        item = _responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _http_err(code: int, body: bytes, headers: dict[str, str] | None = None):
        return _urlerr.HTTPError("https://api.github.com/repos/o/r", code, f"HTTP {code}", headers or {}, io.BytesIO(body))

    _urlreq.urlopen = _fake_urlopen

    _responses[:] = [
        _http_err(403, b'{"message":"You have exceeded a secondary rate limit"}', {"Retry-After": "1"}),
        _http_err(503, b'{"message":"Service Unavailable"}'),
        _FakeResp(_json.dumps({"sha": "abc"}).encode()),
    ]
    assert v.github("GET", "/repos/o/r/contents/version.properties?ref=main", "tok") == {"sha": "abc"}
    assert _seen_headers[0].get("user-agent") == "HereLiesAz-workflows-android-version"

    _responses[:] = [
        _http_err(403, b'{"message":"API rate limit exceeded"}', {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"}),
        _FakeResp(_json.dumps({"content": {"sha": "def"}}).encode()),
    ]
    assert v.github("PUT", "/repos/o/r/contents/version.properties", "tok", {"content": ""}) == {"content": {"sha": "def"}}

    for method, err in [
        ("GET", _http_err(403, b'{"message":"Resource not accessible by integration"}')),
        ("PUT", _http_err(503, b'{"message":"Service Unavailable"}')),
    ]:
        _responses[:] = [err, _FakeResp(b"{}")]
        try:
            v.github(method, "/repos/o/r/contents/version.properties", "tok")
        except _urlerr.HTTPError as raised:
            assert raised.code == err.code
            assert len(_responses) == 1, f"{method} {err.code} must not retry"
        else:
            raise AssertionError(f"{method} {err.code} should have raised")
finally:
    _urlreq.urlopen = _orig_urlopen

print("android version tests passed")
