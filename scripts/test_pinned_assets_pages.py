#!/usr/bin/env python3
"""Regression tests for the caller-local pinned-asset-vendor.yml and pages-actions-deploy.yml.

Structure: where each credential is, that no job holding a write or Pages credential runs the
target's commands, that nothing force-pushes. Behaviour: the embedded checks are run for real
against scratch repositories, so a refused path, an oversized blob, a symlink, a hostile archive
entry or an oversized site keeps being refused. Admission: every reviewed caller kept under
docs/callers/ hashes to its admitted blob and pins a commit whose copy of each workflow is
current.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from sync_repository import REPOSITORY_REVIEWED_WORKFLOW_BLOBS  # noqa: E402

yaml = YAML(typ="safe")
VENDOR = ".github/workflows/pinned-asset-vendor.yml"
PAGES = ".github/workflows/pages-actions-deploy.yml"


def load(rel: str) -> dict:
    return yaml.load((ROOT / rel).read_text(encoding="utf-8"))


def step(job: dict, name: str) -> dict:
    for candidate in job["steps"]:
        if candidate.get("name") == name:
            return candidate
    raise AssertionError(f"no step named {name!r}")


def run_step(script: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    summary = cwd.parent / "summary"
    output = cwd.parent / "output"
    full_env = {**os.environ, "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(output),
                "RUNNER_TEMP": str(cwd.parent), **env}
    return subprocess.run(["bash", "-c", script], cwd=cwd, env=full_env, text=True, capture_output=True)


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def scratch_repo(base: Path) -> Path:
    repo = base / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "README.md").write_text("x\n")
    (repo / ".gitignore").write_text("ignored/\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    return repo


vendor_doc, pages_doc = load(VENDOR), load(PAGES)
text = {VENDOR: (ROOT / VENDOR).read_text(encoding="utf-8"), PAGES: (ROOT / PAGES).read_text(encoding="utf-8")}

# 1. Both are reusable, caller-local and refuse any target that is not the calling repository.
for rel, doc in ((VENDOR, vendor_doc), (PAGES, pages_doc)):
    on = doc["on"]
    assert "workflow_call" in on and on["workflow_call"]["inputs"]["target_repository"]["required"] is True, rel
    assert doc["permissions"] == {"contents": "read"}, rel
    preflight = step(doc["jobs"]["policy_secret_preflight"], doc["jobs"]["policy_secret_preflight"]["steps"][0]["name"])
    assert '"${TARGET,,}" == "${GITHUB_REPOSITORY,,}"' in preflight["run"], rel
    assert '"$GITHUB_REF" == "refs/heads/$DEFAULT_BRANCH"' in preflight["run"], rel
    assert "103241502" in preflight["run"] and "CALLER_PRIVATE" in preflight["run"], rel
    assert "--force" not in text[rel] and "push -f" not in text[rel] and "+HEAD" not in text[rel], rel
    for job in doc["jobs"].values():
        assert "secrets" not in job, rel
        for candidate in job.get("steps") or []:
            if str(candidate.get("uses", "")).startswith("actions/checkout@"):
                assert candidate["with"]["persist-credentials"] is False, rel
    assert not re.search(r"secrets\.", text[rel]), f"{rel} must not use a secret"

# 2. The vendor command runs only in the read-only job; the writing job runs no target code.
jobs = vendor_doc["jobs"]
assert jobs["fetch"]["permissions"] == {"contents": "read"}
assert jobs["commit"]["permissions"] == {"contents": "write"}
assert jobs["commit"]["needs"] == "fetch" and jobs["fetch"]["needs"] == "policy_secret_preflight"
commit_text = str(jobs["commit"])
for command in ("vendor_command", "setup-python", "setup-node", "VENDOR_COMMAND"):
    assert command not in commit_text, f"commit job must not run target code ({command})"
assert "vendor_command" in str(jobs["fetch"])
push = step(jobs["commit"], "Commit and push without force")["run"]
assert 'git push --quiet origin "HEAD:${GITHUB_REF}"' in push
outputs = vendor_doc["on"]["workflow_call"]["outputs"]
assert outputs["sha"]["value"] == "${{ jobs.commit.outputs.sha }}"
# An already-vendored manifest is reported and never refreshed.
vendor_run = step(jobs["fetch"], "Vendor missing assets")["run"]
assert vendor_run.index("git ls-files --error-unmatch") < vendor_run.index('-c "$VENDOR_COMMAND"')

# 3. The build job runs the repository's commands read-only; deploy runs none and holds only Pages.
jobs = pages_doc["jobs"]
assert jobs["build"]["permissions"] == {"contents": "read"}
assert jobs["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}
assert jobs["deploy"]["environment"]["name"] == "github-pages"
deploy_text = str(jobs["deploy"])
for command in ("install_command", "test_command", "build_command", "COMMAND"):
    assert command not in deploy_text, f"deploy job must not run target code ({command})"
uses = [s.get("uses", "") for s in jobs["deploy"]["steps"]]
assert any(u.startswith("actions/configure-pages@") for u in uses) and any(u.startswith("actions/deploy-pages@") for u in uses)
upload = [s for s in jobs["build"]["steps"] if str(s.get("uses", "")).startswith("actions/upload-pages-artifact@")]
assert len(upload) == 1 and upload[0]["with"]["path"] == "${{ inputs.output_directory }}"
names = [s.get("name") for s in jobs["build"]["steps"]]
assert names.index("Test") < names.index("Build") < names.index("Check the site and its size")

with tempfile.TemporaryDirectory() as temp:
    base = Path(temp)

    # 4. The fetch job's check refuses what must not be committed.
    check = step(vendor_doc["jobs"]["fetch"], "Check the new files and pack them")["run"]
    env = {"VENDOR_PATH": "vendor/model", "MAX_BLOB_BYTES": "100", "MAX_TOTAL_BYTES": "150"}

    def fetch_case(name: str, prepare) -> subprocess.CompletedProcess:
        case = base / name
        case.mkdir()
        repo = scratch_repo(case)
        prepare(repo)
        return run_step(check, repo, env)

    def good(repo: Path) -> None:
        (repo / "vendor/model").mkdir(parents=True)
        (repo / "vendor/model/manifest.json").write_text("{}")
        (repo / "vendor/model/0000.part").write_bytes(b"a" * 60)

    result = fetch_case("good", good)
    assert result.returncode == 0, result.stderr
    with tarfile.open(base / "good" / "vendor.tar") as archive:
        assert sorted(archive.getnames()) == ["vendor/model/0000.part", "vendor/model/manifest.json"]

    def outside(repo: Path) -> None:
        good(repo)
        (repo / "stray.txt").write_text("x")
    assert "outside vendor/model" in fetch_case("outside", outside).stderr

    def tracked(repo: Path) -> None:
        good(repo)
        (repo / "README.md").write_text("changed\n")
    assert "changed tracked files" in fetch_case("tracked", tracked).stdout

    def oversized(repo: Path) -> None:
        good(repo)
        (repo / "vendor/model/0001.part").write_bytes(b"a" * 101)
    assert "largest Git blob" in fetch_case("oversized", oversized).stderr

    def too_much(repo: Path) -> None:
        good(repo)
        (repo / "vendor/model/0001.part").write_bytes(b"a" * 95)
    assert "at most 150" in fetch_case("total", too_much).stderr

    def symlink(repo: Path) -> None:
        good(repo)
        os.symlink("/etc/passwd", repo / "vendor/model/link")
    assert "Not a regular file" in fetch_case("symlink", symlink).stderr

    def nothing(repo: Path) -> None:
        pass
    assert "wrote no new files" in fetch_case("nothing", nothing).stderr

    # 5. The commit job re-checks the archive before unpacking it next to a write token.
    unpack = step(vendor_doc["jobs"]["commit"], "Unpack and re-check the asset tree")["run"]

    def commit_case(name: str, entries: dict[str, bytes], symlink_entry: str | None = None) -> subprocess.CompletedProcess:
        case = base / f"commit-{name}"
        (case / "pinned-assets").mkdir(parents=True)
        repo = scratch_repo(case)
        with tarfile.open(case / "pinned-assets" / "vendor.tar", "w") as archive:
            for member_name, data in entries.items():
                info = tarfile.TarInfo(member_name)
                info.size = len(data)
                import io
                archive.addfile(info, io.BytesIO(data))
            if symlink_entry:
                info = tarfile.TarInfo(symlink_entry)
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)
        return run_step(unpack, repo, {**env, "VENDOR_MANIFEST": "vendor/model/manifest.json"})

    ok = {"vendor/model/manifest.json": b"{}", "vendor/model/0000.part": b"a" * 10}
    result = commit_case("ok", ok)
    assert result.returncode == 0, result.stderr
    assert (base / "commit-ok/repo/vendor/model/0000.part").read_bytes() == b"a" * 10
    assert "Refused archive entry" in commit_case("escape", {**ok, "vendor/model/../../evil": b"x"}).stderr
    assert "Refused archive entry" in commit_case("outside", {**ok, "README.md": b"x"}).stderr
    assert "Refused archive entry" in commit_case("link", ok, "vendor/model/link").stderr
    assert "no vendor manifest" in commit_case("manifest", {"vendor/model/0000.part": b"a"}).stderr
    assert "largest Git blob" in commit_case("big", {**ok, "vendor/model/0001.part": b"a" * 101}).stderr

    # 6. The site check refuses an oversized or malformed output and reports the real size.
    site_check = step(pages_doc["jobs"]["build"], "Check the site and its size")["run"]

    def site_case(name: str, files: dict[str, bytes], limit: str = "100", link: bool = False) -> subprocess.CompletedProcess:
        case = base / f"site-{name}"
        repo = case / "repo"
        (repo / "dist").mkdir(parents=True)
        for rel, data in files.items():
            (repo / "dist" / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / "dist" / rel).write_bytes(data)
        if link:
            os.symlink("/etc/passwd", repo / "dist" / "leak")
        return run_step(site_check, repo, {"SITE_DIR": "dist", "MAX_BYTES": limit})

    result = site_case("ok", {"index.html": b"a" * 40, "models/m/0.bin": b"b" * 50, ".nojekyll": b""})
    assert result.returncode == 0, result.stderr
    assert (base / "site-ok/output").read_text() == "site_bytes=90\n"
    assert "the limit is 100" in site_case("big", {"index.html": b"a" * 101}).stderr
    assert "no index.html" in site_case("index", {"app.js": b"a"}).stderr
    assert "Symlink in the site" in site_case("link", {"index.html": b"a"}, link=True).stderr
    unsafe = run_step(site_check, base / "site-ok" / "repo", {"SITE_DIR": "../etc", "MAX_BYTES": "100"})
    assert "plain relative path" in unsafe.stderr

    # The preflight refuses a limit above GitHub Pages' 1 GB.
    preflight = pages_doc["jobs"]["policy_secret_preflight"]["steps"][0]["run"]
    assert "MAX_BYTES <= 1000000000" in preflight

# 7. Every reviewed caller kept here is the admitted blob and pins current implementations.
callers = sorted((ROOT / "docs" / "callers").glob("*.yml"))
assert callers, "docs/callers holds the reviewed callers"
admitted = {blob for paths in REPOSITORY_REVIEWED_WORKFLOW_BLOBS.values() for blob in paths.values()}
reusable = re.compile(r"HereLiesAz/workflows/(\.github/workflows/[a-z0-9-]+\.yml)@([0-9a-f]{40})")
for caller in callers:
    blob = subprocess.run(["git", "hash-object", str(caller)], capture_output=True, text=True, check=True).stdout.strip()
    assert blob in admitted, f"{caller.name} ({blob}) is not admitted in REPOSITORY_REVIEWED_WORKFLOW_BLOBS"
    doc = yaml.load(caller.read_text(encoding="utf-8"))
    assert doc["permissions"] == {}, f"{caller.name}: grant permissions per job only"
    assert doc["concurrency"]["cancel-in-progress"] is False, caller.name
    pins = reusable.findall(caller.read_text(encoding="utf-8"))
    assert pins, f"{caller.name} calls no central workflow by SHA"
    for path, sha in pins:
        have = subprocess.run(["git", "rev-parse", f"{sha}:{path}"], cwd=ROOT, capture_output=True, text=True)
        want = subprocess.run(["git", "rev-parse", f"HEAD:{path}"], cwd=ROOT, capture_output=True, text=True)
        assert have.returncode == 0, f"{caller.name}: cannot resolve {path}@{sha[:12]} (fetch full history)"
        assert have.stdout == want.stdout, f"{caller.name}: {path}@{sha[:12]} is stale; re-pin and re-admit"
    jobs = doc["jobs"]
    if "vendor" in jobs and "pages" in jobs:
        assert jobs["vendor"]["permissions"] == {"contents": "write"}
        assert jobs["pages"]["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}
        assert jobs["pages"]["needs"] == "vendor"
        assert jobs["pages"]["with"]["target_ref"] == "${{ needs.vendor.outputs.sha }}"
        assert 0 < int(jobs["pages"]["with"]["max_bytes"]) <= 1_000_000_000

print("pinned assets and Pages tests passed")
