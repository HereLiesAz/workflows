#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import json
import os
import time
import urllib.error
import urllib.parse

try:
    from . import sync_repository as sync
    from . import sync_repository_catalog as core
except ImportError:
    import sync_repository as sync
    import sync_repository_catalog as core

REPOSITORY_CATALOG_OVERRIDES = {
    "hereliesaz/morphont": {
        ".github/workflows/morphont-publish.yml": ".github/workflows/morphont-publish.yml",
    },
}

_base_compact_event_script = sync._compact_event_script


def _compact_event_script(source_path: str, source_text: str) -> str | None:
    compact = _base_compact_event_script(source_path, source_text)
    if compact is not None:
        return compact
    return r'''DISPATCH_EVENT_JSON="$(jq -c '
  def strip_noise:
    if type == "object" then
      with_entries(
        select(.key as $k | [
          "url", "html_url", "avatar_url", "followers_url", "following_url",
          "gists_url", "starred_url", "subscriptions_url", "organizations_url",
          "repos_url", "events_url", "received_events_url", "node_id", "_links"
        ] | index($k) | not)
      ) | map_values(strip_noise)
    elif type == "array" then map(strip_noise)
    else . end;
  strip_noise
' <<<"$EVENT_JSON")"
'''


sync._compact_event_script = _compact_event_script


class ConcurrentSyncWrite(core.ApiError):
    """The mutable controller file changed after the reconciliation read it."""


class IdempotentGitHub(core.GitHub):
    def __init__(self, token: str):
        super().__init__(token)
        self.central_sync_branch = os.environ.get("CENTRAL_SYNC_BRANCH", "").strip()
        self._sync_preconditions: dict[tuple[str, str | None], str | None] = {}
        self._central_pending: dict[tuple[str, str], dict[str, object]] = {}
        self._central_original_contents: dict[tuple[str, str], str] = {}

    def _central_ref(self, full_name: str, ref: str | None) -> str | None:
        if (
            self.central_sync_branch
            and full_name.casefold() == core.CENTRAL_REPOSITORY.casefold()
            and (ref is None or ref == "main")
        ):
            return self.central_sync_branch
        return ref

    def contents(self, full_name: str, path: str, ref: str | None = None):
        return super().contents(full_name, path, ref=self._central_ref(full_name, ref))

    def get_file(self, full_name: str, path: str, ref: str | None = None):
        effective_ref = self._central_ref(full_name, ref) or "main"
        pending = self._central_pending.get((path, effective_ref)) if full_name.casefold() == core.CENTRAL_REPOSITORY.casefold() else None
        if pending is not None:
            if pending.get("delete"):
                raise core.ApiError(f"GET /repos/{full_name}/contents/{path} -> 404: staged deletion")
            return str(pending["content"]), str(pending.get("expected_sha") or "")
        # These are read-modify-write documents. Record the actual input revision
        # (including a missing file), not a new SHA looked up after constructing a payload.
        tracked = (full_name.casefold() == core.CENTRAL_REPOSITORY.casefold()
                   and (path == "worker/src/event-consumers.js"
                        or (path.startswith("registry/") and path.endswith("/manifest.json"))))
        key = (path, effective_ref)
        try:
            result = super().get_file(full_name, path, ref=ref)
        except core.ApiError as exc:
            if tracked and "-> 404:" in str(exc):
                self._sync_preconditions[key] = None
            raise
        if full_name.casefold() == core.CENTRAL_REPOSITORY.casefold():
            self._central_original_contents[key] = result[0]
        if tracked:
            self._sync_preconditions[key] = result[1]
        return result

    def json(self, method: str, path: str, body=None):
        contents_prefix = f"/repos/{core.CENTRAL_REPOSITORY}/contents/"
        if method.upper() == "DELETE" and path.startswith(contents_prefix) and isinstance(body, dict):
            file_path = urllib.parse.unquote(path[len(contents_prefix):])
            branch = self._central_ref(core.CENTRAL_REPOSITORY, body.get("branch")) or "main"
            key = (file_path, branch)
            expected_sha = body.get("sha") or None
            if key in self._sync_preconditions and self._sync_preconditions[key] != expected_sha:
                raise ConcurrentSyncWrite(
                    f"DELETE /repos/{core.CENTRAL_REPOSITORY}/contents/{file_path} -> 409: changed after reconciliation read"
                )
            pending = self._central_pending.get(key)
            if pending is not None and pending.get("expected_sha") is None:
                # A file created only in this batch can be dropped without publishing it.
                del self._central_pending[key]
            else:
                original_content = (
                    pending.get("original_content") if pending is not None
                    else self._central_original_contents.get(key)
                )
                self._central_pending[key] = {
                    "content": None,
                    "message": body.get("message", "Remove obsolete catalog file"),
                    "expected_sha": expected_sha,
                    "original_content": original_content,
                    "delete": True,
                }
            return None
        if (
            self.central_sync_branch
            and method.upper() == "DELETE"
            and path.startswith(contents_prefix)
            and isinstance(body, dict)
            and body.get("branch") == "main"
        ):
            body = dict(body)
            body["branch"] = self.central_sync_branch
        return super().json(method, path, body)

    def put_file(self, full_name: str, path: str, content: str, message: str, branch: str | None = None) -> None:
        branch = self._central_ref(full_name, branch)
        quoted = urllib.parse.quote(path, safe="/")
        is_central = full_name.casefold() == core.CENTRAL_REPOSITORY.casefold()
        key = (path, branch or "main")
        if is_central and key in self._central_pending:
            pending = self._central_pending[key]
            if content == pending.get("original_content"):
                del self._central_pending[key]
            else:
                pending["content"] = content
                pending["message"] = message
                pending["delete"] = False
            return
        existing_sha = None
        existing_content = None
        try:
            item = self.contents(full_name, path, ref=branch)
            if isinstance(item, dict):
                existing_sha = item.get("sha")
                encoded = item.get("content")
                if item.get("encoding") == "base64" and isinstance(encoded, str):
                    try:
                        existing_content = base64.b64decode(encoded).decode()
                    except Exception:
                        existing_content = None
                    if existing_content == content:
                        return
        except core.ApiError as exc:
            if "-> 404:" not in str(exc):
                raise

        if (is_central and key in self._sync_preconditions
                and self._sync_preconditions[key] != existing_sha):
            raise ConcurrentSyncWrite(f"PUT /repos/{full_name}/contents/{quoted} -> 409: changed after reconciliation read")

        if is_central:
            self._central_pending[key] = {
                "content": content,
                "message": message,
                "expected_sha": existing_sha,
                "original_content": existing_content,
                "delete": False,
            }
            return

        body: dict[str, object] = {
            "message": message,
            "content": base64.b64encode(content.encode()).decode(),
        }
        if existing_sha:
            body["sha"] = existing_sha
        if branch:
            body["branch"] = branch
        endpoint = f"/repos/{full_name}/contents/{quoted}"
        for attempt in range(4):
            try:
                self.json("PUT", endpoint, body)
                return
            except core.ApiError as error:
                cause = error.__cause__
                if not isinstance(cause, urllib.error.HTTPError) or cause.code not in {409, 422, 500, 502, 503, 504}:
                    raise
                time.sleep(2 ** attempt)
                try:
                    current = self.contents(full_name, path, ref=branch)
                except core.ApiError as read_error:
                    if "-> 404:" not in str(read_error):
                        raise
                    current = None
                if isinstance(current, dict):
                    encoded = current.get("content")
                    if current.get("encoding") == "base64" and isinstance(encoded, str):
                        if "".join(encoded.split()) == body["content"]:
                            return
                    current_sha = current.get("sha")
                else:
                    current_sha = None
                # A 422 can be a simultaneous creation, but an unrelated validation
                # error with an unchanged blob must not be retried.
                if cause.code == 422 and current_sha == existing_sha:
                    raise
                # Preserve the original write precondition and never overwrite a concurrent edit.
                if current_sha != existing_sha:
                    if cause.code in {409, 422} and full_name.casefold() == core.CENTRAL_REPOSITORY.casefold():
                        raise ConcurrentSyncWrite(f"PUT /repos/{full_name}/contents/{quoted} -> 409: concurrent update") from error
                    raise
                if attempt == 3:
                    raise

    def flush_central_batch(self) -> None:
        """Publish all staged central catalog/registry files in one atomic commit."""
        if not self._central_pending:
            return
        pending = self._central_pending
        branches = {branch for _, branch in pending}
        if len(branches) != 1:
            self._central_pending = {}
            raise RuntimeError(f"Central sync batch spans multiple refs: {sorted(branches)}")
        branch = next(iter(branches))
        quoted_branch = urllib.parse.quote(branch, safe="")
        base_path = f"/repos/{core.CENTRAL_REPOSITORY}"
        try:
            ref = self.json("GET", f"{base_path}/git/ref/heads/{quoted_branch}")
            base_sha = str(ref["object"]["sha"])
            base_commit = self.json("GET", f"{base_path}/git/commits/{base_sha}")
            base_tree = str(base_commit["tree"]["sha"])

            tree_entries = []
            for (path, _expected_branch), item in sorted(pending.items()):
                # Recheck each file's original blob precondition immediately before
                # constructing the tree. A concurrent writer must cause a replan.
                try:
                    current = self.contents(core.CENTRAL_REPOSITORY, path, ref=branch)
                    current_sha = current.get("sha") if isinstance(current, dict) else None
                except core.ApiError as exc:
                    if "-> 404:" not in str(exc):
                        raise
                    current_sha = None
                if current_sha != item["expected_sha"]:
                    raise ConcurrentSyncWrite(
                        f"Central catalog batch conflict for {path}: expected "
                        f"{item['expected_sha'] or 'missing'}, found {current_sha or 'missing'}"
                    )
                if item.get("delete"):
                    tree_entries.append({
                        "path": path,
                        "mode": "100644",
                        "type": "blob",
                        "sha": None,
                    })
                    continue
                blob = self.json("POST", f"{base_path}/git/blobs", {
                    "content": item["content"],
                    "encoding": "utf-8",
                })
                tree_entries.append({
                    "path": path,
                    "mode": "100644",
                    "type": "blob",
                    "sha": blob["sha"],
                })

            tree = self.json("POST", f"{base_path}/git/trees", {
                "base_tree": base_tree,
                "tree": tree_entries,
            })
            commit = self.json("POST", f"{base_path}/git/commits", {
                "message": f"Sync workflow catalog for {branch}",
                "tree": tree["sha"],
                "parents": [base_sha],
            })
            try:
                self.json("PATCH", f"{base_path}/git/refs/heads/{quoted_branch}", {
                    "sha": commit["sha"],
                    "force": False,
                })
            except core.ApiError as exc:
                cause = exc.__cause__
                if isinstance(cause, urllib.error.HTTPError) and cause.code in {409, 422}:
                    raise ConcurrentSyncWrite(
                        f"Central catalog ref {branch} advanced while the batch was being committed"
                    ) from exc
                raise
        finally:
            # A failed batch is replanned from fresh reads by retry_repository_sync.
            self._central_pending = {}

    def upsert_variable(self, full_name: str, name: str, value: str) -> None:
        quoted = urllib.parse.quote(name, safe="")
        try:
            current = self.json("GET", f"/repos/{full_name}/actions/variables/{quoted}")
            if isinstance(current, dict) and str(current.get("value", "")) == value:
                return
            self.json("PATCH", f"/repos/{full_name}/actions/variables/{quoted}", {"name": name, "value": value})
        except core.ApiError as exc:
            if "-> 404:" not in str(exc):
                raise
            self.json("POST", f"/repos/{full_name}/actions/variables", {"name": name, "value": value})


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchronize one repository while skipping no-op writes.")
    parser.add_argument("--repository", required=True, help="owner/repository")
    parser.add_argument("--repository-id", type=int, help="Known registry ID for retiring inaccessible repositories")
    parser.add_argument("--worker-url", default=os.environ.get("WORKER_URL", ""))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--readmes-only", action="store_true", help="Repair only workflow report, agent guidance and landing-page README files")
    parser.add_argument("--json-output")
    args = parser.parse_args()

    for path, central_workflow in REPOSITORY_CATALOG_OVERRIDES.get(args.repository.casefold(), {}).items():
        core.CATALOG_PATH_OVERRIDES[path] = central_workflow

    # README-only repair reads the authoritative registry, not a sync shard branch.
    gh = (core.GitHub if args.readmes_only else IdempotentGitHub)(os.environ.get("GH_TOKEN", ""))
    operation = sync.repair_workflow_readmes if args.readmes_only else sync.sync_repository
    # Concurrent Contents API commits can invalidate a registry-write precondition.
    # Replan from the current registry and target instead of overwriting a newer blob.
    for attempt in range(4):
        try:
            if args.readmes_only:
                result = operation(gh, args.repository, args.worker_url, args.dry_run)
            else:
                # Every retry starts from a fresh remote snapshot. Publish the staged
                # central batch only after the entire target reconciliation succeeds.
                gh._central_pending = {}
                gh._central_original_contents = {}
                result = operation(
                    gh,
                    args.repository,
                    args.worker_url,
                    args.dry_run,
                    repository_id=args.repository_id,
                    publish_central=None if args.dry_run else gh.flush_central_batch,
                )
            break
        except core.ApiError as exc:
            cause = exc.__cause__
            endpoint = f"PUT https://api.github.com/repos/{core.CENTRAL_REPOSITORY}/contents/"
            api_conflict = (isinstance(cause, urllib.error.HTTPError) and cause.code == 409
                            and str(exc).startswith(endpoint))
            if not (api_conflict or isinstance(exc, ConcurrentSyncWrite)) or attempt == 3:
                raise
            time.sleep(2 ** attempt)
    output = json.dumps(result, indent=2, sort_keys=True)
    print(output)
    if args.json_output:
        with open(args.json_output, "w", encoding="utf-8") as handle:
            handle.write(output + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
