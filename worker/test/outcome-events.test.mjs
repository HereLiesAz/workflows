import test from "node:test";
import assert from "node:assert/strict";
import { observeCompletedRun, outcomeBadge, OBSERVER } from "../src/outcome-events.js";

const central = "HereLiesAz/workflows";
const origin = "HereLiesAz/demo";
const consumers = {123: {repository: origin}};
const workflow = ".github/workflows/ci.yml";
const local = {action: "completed", repository: {id: 123, full_name: origin, private: false},
  workflow_run: {id: 42, run_attempt: 2, path: workflow, status: "completed"}};
const encode = value => ({encoding: "base64", content: Buffer.from(JSON.stringify(value)).toString("base64")});

test("local completion dispatches exact original run attempt", async () => {
  const calls = [];
  assert.equal(await observeCompletedRun(local, async (...args) => { calls.push(args); }, consumers), true);
  assert.deepEqual(calls, [["/repos/HereLiesAz/workflows/actions/workflows/workflow-outcome-agent.yml/dispatches",
    "POST", {ref: "main", inputs: {target_repository: origin, target_repository_id: "123",
      execution_repository: origin, run_id: "42", run_attempt: "2"}}]]);
});

test("central completion uses immutable origin binding and rejects unbound or self-observing runs", async () => {
  const event = {...local, repository: {id: 456, full_name: central, private: false},
    workflow_run: {...local.workflow_run, path: ".github/workflows/central-ci.yml"}};
  const calls = [];
  const binding = {central_run_id: "42", central_workflow: ".github/workflows/central-ci.yml",
    workflow_path: workflow, repository: origin, repository_id: "123"};
  const api = async (...args) => {
    calls.push(args);
    return encode(binding);
  };
  assert.equal(await observeCompletedRun(event, api, consumers), true);
  assert.equal(calls[0][0], "/repos/HereLiesAz/workflows/contents/outcomes/bindings/42.json?ref=ci-status");
  assert.deepEqual(calls[1][2].inputs, {target_repository: origin, target_repository_id: "123",
    execution_repository: central, run_id: "42", run_attempt: "2"});
  assert.equal(await observeCompletedRun(event, async () => { throw Error("GitHub (404)"); }, consumers), false);
  assert.equal(await observeCompletedRun({...event, workflow_run: {...event.workflow_run, path: OBSERVER}},
    async () => assert.fail("observer must not observe itself"), consumers), false);
  assert.equal(await observeCompletedRun({...local, repository: {...local.repository, private: true}},
    async () => assert.fail("private repo"), consumers), false);
});

test("badge returns whitelisted metadata, exact attempt link and no private data", async () => {
  const publicRepo = {id: 123, full_name: origin, private: false, owner: {id: 999}};
  const record = {repository: origin, repository_id: "123", workflow_path: workflow,
    execution_repository: central, run_id: "42", attempt: "2", conclusion: "failure",
    log: "do not expose"};
  const api = async path => path === "/repos/" + origin ? publicRepo : encode(record);
  const url = new URL("https://example.test/outcome/123?workflow=" + encodeURIComponent(workflow));
  const hash = async () => "fixture-hash";
  const svg = await outcomeBadge(url, "123", api, consumers, hash, 999);
  assert.match(await svg.text(), /outcome: failure/);
  url.searchParams.set("view", "json");
  const json = await (await outcomeBadge(url, "123", api, consumers, hash, 999)).json();
  assert.equal(json.run_url, "https://github.com/HereLiesAz/workflows/actions/runs/42/attempts/2");
  assert.equal(Object.hasOwn(json, "log"), false);
  url.searchParams.set("view", "run");
  const redirect = await outcomeBadge(url, "123", api, consumers, hash, 999);
  assert.equal(redirect.headers.get("location"), json.run_url);
  const denied = await outcomeBadge(url, "123", async path => {
    assert.equal(path, "/repos/" + origin);
    return {...publicRepo, private: true};
  }, consumers, hash, 999);
  assert.equal(denied.status, 404);
});
