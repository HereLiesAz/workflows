// node --test worker/test/
import assert from "node:assert/strict";
import { test } from "node:test";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  isPagesProjectOf,
  pagesProjectFor,
  pagesProjectName,
  pagesSiteUrl,
  QUEUED_DESCRIPTION,
  receiveWebDeploy,
  WEB_DEPLOY_STATUS_CONTEXT,
  WEB_DEPLOY_WORKFLOW,
  WRITE_PROBE_REF,
  WRITE_PROBE_SHA,
} from "../src/web-deploy.js";

const SHA = "a".repeat(40);
const OWNER = { id: 103241502, login: "HereLiesAz" };
const REPO = { id: 123456789, name: "my-site", full_name: "HereLiesAz/my-site", owner: OWNER, private: true };

function post(body, token = "user-token") {
  return new Request("https://w/web-deploy", {
    method: "POST",
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), "Content-Type": "application/json" },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

/** GitHub as the App and as the caller, recording every call. */
function fakes({
  caller = { status: 200, body: { ...REPO, permissions: { push: true } } },
  probe = { status: 422, body: null },
  app = REPO,
  history = [],
} = {}) {
  const calls = [];
  const callerCalls = [];
  return {
    calls,
    callerCalls,
    deps: {
      appApi: async (path, method = "GET", body, allowEmpty) => {
        calls.push({ path, method, body, allowEmpty });
        if (path === `/repos/${REPO.full_name}`) return app;
        if (path.startsWith(`/repos/${REPO.full_name}/commits/`)) return { sha: SHA };
        if (path.endsWith("/dispatches")) return null;
        if (path.includes("/statuses/")) return {};
        if (path === "/graphql") {
          if (history instanceof Error) throw history;
          return { data: { repository: { object: { history: { nodes: history } } } } };
        }
        throw new Error(`unexpected App call ${path}`);
      },
      callerApi: async (token, path, method = "GET", body) => {
        callerCalls.push(method === "GET" ? { token, path } : { token, path, method, body });
        return method === "GET" ? caller : probe;
      },
    },
  };
}

test("pagesProjectName is a valid, distinct, bounded Pages project name", () => {
  assert.equal(pagesProjectName("my-site", 123456789), "ideaz-my-site-21i3v9");
  assert.notEqual(pagesProjectName("My.App", 1), pagesProjectName("my-app", 2));
  const long = pagesProjectName("x".repeat(200) + "-", 999999999999);
  assert.ok(long.length <= 58, long);
  assert.match(long, /^[a-z0-9]+(-[a-z0-9]+)*$/);
  assert.match(pagesProjectName("---", 5), /^ideaz-5$/);
  assert.throws(() => pagesProjectName("a", "1; rm"));
});

test("an existing Pages project is found by its repository-ID suffix, so a rename keeps the URL", () => {
  const old = pagesProjectName("old-name", REPO.id);
  assert.equal(old, "ideaz-old-name-21i3v9");
  assert.ok(isPagesProjectOf(old, REPO.id));
  assert.ok(isPagesProjectOf(pagesProjectName("", REPO.id), REPO.id));
  // Another repository's project, even one whose name contains this suffix, is not this one's.
  assert.ok(!isPagesProjectOf(pagesProjectName("x-21i3v9", 42), REPO.id));
  assert.ok(!isPagesProjectOf("other-21i3v9", REPO.id));
  assert.equal(pagesProjectFor("new-name", REPO.id, ["ideaz-a-16", old]), old);
  assert.equal(pagesProjectFor("new-name", REPO.id, []), pagesProjectName("new-name", REPO.id));
});

test("site_url names the project of the latest successful deploy after a rename", async () => {
  const renamed = { ...REPO, name: "new-name", full_name: "HereLiesAz/new-name" };
  const status = (state, url) => ({ oid: "b".repeat(40), status: { context: { state, targetUrl: url } } });
  const { deps, calls } = fakes({
    app: renamed,
    caller: { status: 200, body: { ...renamed, permissions: { push: true } } },
    history: [
      { oid: SHA, status: null },
      status("FAILURE", "https://github.com/HereLiesAz/workflows/actions/runs/1"),
      status("SUCCESS", "https://ideaz-somebody-else-16.pages.dev"),
      status("SUCCESS", "https://ideaz-old-name-21i3v9.pages.dev"),
    ],
  });
  deps.appApi = ((inner) => async (path, ...rest) =>
    inner(path.replace("new-name", "my-site"), ...rest))(deps.appApi);
  const response = await receiveWebDeploy(post({ repository: "HereLiesAz/new-name", sha: SHA }), deps);
  assert.equal(response.status, 202);
  assert.equal((await response.json()).site_url, "https://ideaz-old-name-21i3v9.pages.dev");
  const query = calls.find((c) => c.path === "/graphql");
  assert.equal(query.body.variables.name, "new-name");
  assert.equal(query.body.variables.context, WEB_DEPLOY_STATUS_CONTEXT);
});

test("a failed history lookup falls back to the derived project", async () => {
  const { deps } = fakes({ history: new Error("GitHub API failed (403)") });
  const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps);
  assert.equal(response.status, 202);
  assert.equal((await response.json()).site_url, pagesSiteUrl(pagesProjectName("my-site", REPO.id)));
});

test("dispatches the central workflow for a pushed commit and names the status to poll", async () => {
  const { deps, calls, callerCalls } = fakes();
  const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA.toUpperCase() }), deps);
  assert.equal(response.status, 202);
  const result = await response.json();
  const project = pagesProjectName("my-site", REPO.id);
  assert.deepEqual(result, {
    ok: true,
    repository: "HereLiesAz/my-site",
    sha: SHA,
    status_context: WEB_DEPLOY_STATUS_CONTEXT,
    site_url: pagesSiteUrl(project),
  });
  assert.deepEqual(callerCalls, [
    { token: "user-token", path: "/repos/HereLiesAz/my-site" },
    {
      token: "user-token",
      path: "/repos/HereLiesAz/my-site/git/refs",
      method: "POST",
      body: { ref: WRITE_PROBE_REF, sha: WRITE_PROBE_SHA },
    },
  ]);
  const dispatch = calls.find((c) => c.path.endsWith("/dispatches"));
  assert.equal(dispatch.path, `/repos/HereLiesAz/workflows/actions/workflows/${WEB_DEPLOY_WORKFLOW}/dispatches`);
  assert.deepEqual(dispatch.body, {
    ref: "main",
    inputs: {
      target_repository_id: "123456789",
      target_sha: SHA,
    },
  });
  // The public central repo must never see the private repo name in dispatch inputs.
  assert.ok(!JSON.stringify(dispatch.body).includes("my-site"));
  // The caller's token never reaches the App calls.
  assert.ok(!JSON.stringify(calls).includes("user-token"));
});

test("an accepted request is marked pending before its run is dispatched", async () => {
  const { deps, calls } = fakes();
  const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps);
  assert.equal(response.status, 202);
  const status = calls.findIndex((c) => c.path === `/repos/HereLiesAz/my-site/statuses/${SHA}`);
  const dispatch = calls.findIndex((c) => c.path.endsWith("/dispatches"));
  assert.ok(status >= 0 && status < dispatch, "pending is posted before the dispatch");
  assert.equal(calls[status].method, "POST");
  assert.deepEqual(calls[status].body, {
    state: "pending",
    context: WEB_DEPLOY_STATUS_CONTEXT,
    description: QUEUED_DESCRIPTION,
    target_url: `https://github.com/HereLiesAz/workflows/actions/workflows/${WEB_DEPLOY_WORKFLOW}`,
  });
});

test("a failed queued status does not stop the dispatch", async () => {
  const { deps, calls } = fakes();
  const inner = deps.appApi;
  deps.appApi = async (path, ...rest) => {
    if (path.includes("/statuses/")) throw new Error("GitHub API failed (403)");
    return inner(path, ...rest);
  };
  const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps);
  assert.equal(response.status, 202);
  assert.ok(calls.some((c) => c.path.endsWith("/dispatches")));
});

test("rejects a missing token, bad input and oversized bodies before calling GitHub", async () => {
  const { deps, calls, callerCalls } = fakes();
  assert.equal((await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }, ""), deps)).status, 401);
  assert.equal((await receiveWebDeploy(post("{nope"), deps)).status, 400);
  assert.equal((await receiveWebDeploy(post({ repository: "../etc", sha: SHA }), deps)).status, 400);
  assert.equal((await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: "main" }), deps)).status, 400);
  assert.equal((await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA, pad: "x".repeat(20000) }), deps)).status, 413);
  assert.deepEqual(calls, []);
  assert.deepEqual(callerCalls, []);
});

test("refuses a token that cannot push, cannot see the repository, or is invalid", async () => {
  for (const [caller, status] of [
    [{ status: 200, body: { ...REPO, permissions: { push: false, pull: true } } }, 403],
    [{ status: 404, body: null }, 403],
    [{ status: 401, body: null }, 401],
  ]) {
    const { deps, calls } = fakes({ caller });
    const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps);
    assert.equal(response.status, status);
    assert.deepEqual(calls, [], "nothing is dispatched");
  }
});

test("the write probe can never create a ref", () => {
  // The all-zero SHA names no object, and the ref is neither a branch nor a tag.
  assert.equal(WRITE_PROBE_SHA, "0".repeat(40));
  assert.match(WRITE_PROBE_REF, /^refs\//);
  assert.doesNotMatch(WRITE_PROBE_REF, /^refs\/(heads|tags)\//);
});

test("a token whose user can push but which cannot write itself is refused", async () => {
  // GET /repos reports the user's role (push: true) even for a read-only fine-grained token; only
  // the write probe's 422 proves the token's own grant. Everything else fails closed.
  for (const [probe, status] of [
    [{ status: 403, body: null }, 403],
    [{ status: 404, body: null }, 403],
    [{ status: 401, body: null }, 401],
    [{ status: 201, body: {} }, 403],
    [{ status: 409, body: null }, 403],
    [{ status: 500, body: null }, 403],
  ]) {
    const { deps, calls } = fakes({ probe });
    const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps);
    assert.equal(response.status, status, `probe ${probe.status}`);
    assert.deepEqual(calls, [], "nothing is dispatched");
  }
});

test("serves only repositories owned by the central owner", async () => {
  const other = { ...REPO, full_name: "someone/my-site", owner: { id: 1, login: "someone" } };
  const { deps, calls } = fakes({ caller: { status: 200, body: { ...other, permissions: { push: true } } } });
  const response = await receiveWebDeploy(post({ repository: "someone/my-site", sha: SHA }), deps);
  assert.equal(response.status, 403);
  assert.match((await response.json()).error, /owned by HereLiesAz/);
  assert.deepEqual(calls, []);
});

test("refuses when the App sees a different repository than the caller", async () => {
  const { deps, calls } = fakes({ app: { ...REPO, id: 42 } });
  const response = await receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps);
  assert.equal(response.status, 409);
  assert.ok(!calls.some((c) => c.method === "POST"));
});

test("an unpushed commit is not dispatched", async () => {
  const { deps, calls } = fakes();
  deps.appApi = async (path, method = "GET") => {
    calls.push({ path, method });
    if (path === `/repos/${REPO.full_name}`) return REPO;
    throw new Error("GitHub API failed (422)");
  };
  await assert.rejects(receiveWebDeploy(post({ repository: "HereLiesAz/my-site", sha: SHA }), deps), /422/);
  assert.ok(!calls.some((c) => c.method === "POST"));
});

test("web-deploy.yml takes only opaque inputs and no free-form Pages project", async () => {
  const { readFile } = await import("node:fs/promises");
  const text = await readFile(new URL("../../.github/workflows/web-deploy.yml", import.meta.url), "utf8");
  assert.match(text, /^run-name: Web Deploy · repository \$\{\{ inputs\.target_repository_id \}\}$/m);
  assert.ok(!/\$\{\{\s*inputs\.target_repository\b(?!_id)/.test(text), "repository name must not be an input");
  assert.ok(!/\$\{\{\s*inputs\.target_sha/.test(text), "sha must not be interpolated into run-name or env");
  assert.ok(!/pages_project/.test(text), "pages project must be derived, not an input");
  assert.ok(!/wrangler@4(?![.\d])/.test(text), "wrangler must be pinned to an exact version");
  for (const banned of ["_worker.js", "_routes.json", "functions"]) assert.ok(text.includes(banned));
  // An existing project of the repository is looked up by its ID suffix (isPagesProjectOf), so a
  // rename does not create a new site.
  assert.ok(text.includes("/pages/projects?page="), "the deploy lists the account's Pages projects");
  assert.ok(text.includes('"^ideaz(-[a-z0-9]+)*-" + suffix + "$"'), "same match as isPagesProjectOf");
});

function workflowStep(text, name) {
  const lines = text.split("\n");
  const start = lines.findIndex((line) => line.trim() === `- name: ${name}`);
  assert.ok(start >= 0, `step ${name}`);
  const run = lines.findIndex((line, i) => i > start && line.trim() === "run: |");
  const indent = lines[run + 1].match(/^ */)[0].length;
  const body = [];
  for (let i = run + 1; i < lines.length; i++) {
    if (lines[i].trim() && lines[i].match(/^ */)[0].length < indent) break;
    body.push(lines[i].slice(indent));
  }
  return body.join("\n");
}

test("a starting run closes still-pending requests in its history as superseded", () => {
  const text = readFileSync(new URL("../../.github/workflows/web-deploy.yml", import.meta.url), "utf8");
  const script = workflowStep(text, "Close superseded requests");
  const dir = mkdtempSync(join(tmpdir(), "web-deploy-"));
  const current = "c".repeat(40);
  const queued = "b".repeat(40);
  const done = "d".repeat(40);
  const nodes = [
    { oid: current, status: { context: { state: "PENDING" } } },
    { oid: queued, status: { context: { state: "PENDING" } } },
    { oid: done, status: { context: { state: "SUCCESS" } } },
    { oid: "e".repeat(40), status: null },
  ];
  writeFileSync(join(dir, "graphql.json"), JSON.stringify({ data: { repository: { object: { history: { nodes } } } } }));
  // A fake gh: answers the history query, records every status it is asked to post.
  writeFileSync(join(dir, "gh"), `#!/usr/bin/env bash
if [[ "$2" == graphql ]]; then cat "${dir}/graphql.json"; exit 0; fi
{ echo "$*"; cat; echo; } >> "${dir}/posts"
`);
  chmodSync(join(dir, "gh"), 0o755);
  writeFileSync(join(dir, "posts"), "");
  execFileSync("bash", ["-c", script], {
    env: {
      PATH: `${dir}:${process.env.PATH}`,
      TARGET_REPOSITORY: "HereLiesAz/my-site",
      TARGET_SHA: current,
      STATUS_CONTEXT: WEB_DEPLOY_STATUS_CONTEXT,
      DETAILS_URL: "https://github.com/HereLiesAz/workflows/actions/runs/9",
    },
  });
  const posts = readFileSync(join(dir, "posts"), "utf8").trim();
  const [command, ...payload] = posts.split("\n");
  assert.equal(command, `api --method POST repos/HereLiesAz/my-site/statuses/${queued} --input -`, posts);
  assert.deepEqual(JSON.parse(payload.join("\n")), {
    state: "error",
    context: WEB_DEPLOY_STATUS_CONTEXT,
    description: `Superseded by ${current}`,
    target_url: "https://github.com/HereLiesAz/workflows/actions/runs/9",
  });
});
