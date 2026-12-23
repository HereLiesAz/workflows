// node --test worker/test/
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  applyReport, applyWebhookEvent, boundLedger, ciWorkflowForEvent, CI_STATUS_RUN_HISTORY, reportFromClaims, updateLedger,
} from "../src/ci-status.js";

const consumer = { repository: "HereLiesAz/one", events: ["push"], ci: [{ path: ".github/workflows/ci.yml", name: "CI" }] };
const repository = { id: 1, full_name: "HereLiesAz/one" };
const workflow = consumer.ci[0];

test("matches only registered CI workflows", () => {
  assert.deepEqual(ciWorkflowForEvent(consumer, "workflow_run", { workflow_run: { path: ".github/workflows/ci.yml" } }), workflow);
  assert.deepEqual(ciWorkflowForEvent(consumer, "workflow_job", { workflow_job: { workflow_name: "CI" } }), workflow);
  assert.equal(ciWorkflowForEvent(consumer, "workflow_run", { workflow_run: { path: ".github/workflows/release.yml" } }), null);
  assert.equal(ciWorkflowForEvent({ events: ["push"] }, "workflow_run", { workflow_run: { path: ".github/workflows/ci.yml" } }), null);
  assert.equal(ciWorkflowForEvent(consumer, "push", {}), null);
});

test("records run and job progress, job first", () => {
  let ledger = applyWebhookEvent(null, repository, workflow, "workflow_job", {
    workflow_job: { run_id: 9, name: "test", status: "in_progress", head_sha: "abc",
      steps: [{ name: "a", status: "completed" }, { name: "b", status: "in_progress" }] },
  }, "t1");
  let run = ledger.workflows[workflow.path].runs[0];
  assert.equal(run.status, "in_progress");
  assert.equal(run.jobs.test.current_step, "b");
  assert.equal(run.jobs.test.steps_completed, 1);
  ledger = applyWebhookEvent(ledger, repository, workflow, "workflow_run", {
    workflow_run: { id: 9, run_number: 3, status: "completed", conclusion: "success", head_sha: "abc", html_url: "u" },
  }, "t2");
  run = ledger.workflows[workflow.path].runs[0];
  assert.equal(ledger.workflows[workflow.path].runs.length, 1);
  assert.equal(run.conclusion, "success");
  assert.equal(run.jobs.test.status, "in_progress");
});

test("keeps bounded newest-first history", () => {
  let ledger = null;
  for (let id = 1; id <= CI_STATUS_RUN_HISTORY + 5; id += 1) {
    ledger = applyWebhookEvent(ledger, repository, workflow, "workflow_run", { workflow_run: { id, status: "queued" } });
  }
  const runs = ledger.workflows[workflow.path].runs;
  assert.equal(runs.length, CI_STATUS_RUN_HISTORY);
  assert.equal(runs[0].run_id, CI_STATUS_RUN_HISTORY + 5);
});

test("reports trust OIDC claims, not the body", () => {
  const claims = {
    repository_owner_id: "103241502", repository_id: "1", repository: "HereLiesAz/one", run_id: "9",
    workflow_ref: "HereLiesAz/one/.github/workflows/ci.yml@refs/heads/main", workflow: "CI", sha: "abc", ref: "refs/heads/main",
  };
  const report = reportFromClaims(claims, { job: "test", summary: "12 passed", data: { passed: 12 }, repository: "evil" }, "103241502");
  assert.equal(report.workflow.path, ".github/workflows/ci.yml");
  assert.equal(report.repository.full_name, "HereLiesAz/one");
  const ledger = applyReport(null, report, "t");
  assert.equal(ledger.workflows[".github/workflows/ci.yml"].runs[0].reports.test.summary, "12 passed");
  assert.equal(ledger.workflows[".github/workflows/ci.yml"].runs[0].branch, "main");
  assert.throws(() => reportFromClaims({ ...claims, repository_owner_id: "1" }, {}, "103241502"), /owner/);
  assert.throws(() => reportFromClaims({ ...claims, workflow_ref: "Other/x/.github/workflows/ci.yml@x" }, {}, "103241502"));
});

test("updateLedger retries a conflicting write and creates the branch", async () => {
  const calls = [];
  let puts = 0;
  const api = async (path, method, body) => {
    calls.push(`${method} ${path}`);
    if (method === "GET" && path.includes("/contents/")) throw new Error("GitHub API failed (404): missing");
    if (method === "GET" && path.includes("/git/ref/")) throw new Error("GitHub API failed (404): missing");
    if (method === "POST") return { sha: "s" };
    if (method === "PUT") {
      puts += 1;
      if (puts === 1) throw new Error("GitHub API failed (409): conflict");
      assert.equal(body.branch, "ci-status");
      return {};
    }
    throw new Error("unexpected");
  };
  const result = await updateLedger(api, "HereLiesAz/workflows", 1, (ledger) =>
    applyWebhookEvent(ledger, repository, workflow, "workflow_run", { workflow_run: { id: 1, status: "queued" } }));
  assert.equal(puts, 2);
  assert.ok(calls.includes("POST /repos/HereLiesAz/workflows/git/refs"));
  assert.equal(result.repository.full_name, "HereLiesAz/one");
});

test("a stale or redelivered event cannot roll a finished run or job back", () => {
  const run = (status, conclusion, updated_at, run_attempt = 1) => ({ workflow_run: { id: 5, status, conclusion, updated_at, run_attempt } });
  let ledger = applyWebhookEvent(null, repository, workflow, "workflow_run", run("completed", "success", "2026-01-01T00:02:00Z"), "t1");
  ledger = applyWebhookEvent(ledger, repository, workflow, "workflow_run", run("in_progress", null, "2026-01-01T00:01:00Z"), "t2");
  let record = ledger.workflows[workflow.path].runs[0];
  assert.equal(record.status, "completed");
  assert.equal(record.conclusion, "success");
  // A genuine re-run (higher attempt) still replaces the finished record.
  ledger = applyWebhookEvent(ledger, repository, workflow, "workflow_run", run("in_progress", null, "2026-01-01T00:05:00Z", 2), "t3");
  record = ledger.workflows[workflow.path].runs[0];
  assert.equal(record.status, "in_progress");
  const job = (status, conclusion) => ({ workflow_job: { run_id: 5, name: "test", status, conclusion, run_attempt: 2 } });
  ledger = applyWebhookEvent(ledger, repository, workflow, "workflow_job", job("completed", "success"), "t4");
  ledger = applyWebhookEvent(ledger, repository, workflow, "workflow_job", job("in_progress", null), "t5");
  assert.equal(ledger.workflows[workflow.path].runs[0].jobs.test.status, "completed");
  assert.equal(ledger.workflows[workflow.path].runs[0].jobs.test.conclusion, "success");
});

test("an unreadable or oversized ledger restarts instead of failing every update", async () => {
  for (const content of ["", Buffer.from("{not json").toString("base64")]) {
    let written;
    const api = async (path, method, body) => {
      if (method === "GET") return { sha: "old", content };
      written = body;
      return {};
    };
    const result = await updateLedger(api, "HereLiesAz/workflows", 1, (ledger) =>
      applyWebhookEvent(ledger, repository, workflow, "workflow_run", { workflow_run: { id: 1, status: "queued" } }));
    assert.equal(written.sha, "old");
    assert.equal(result.workflows[workflow.path].runs.length, 1);
  }
});

test("one run cannot grow the ledger without bound", () => {
  const claims = {
    repository_owner_id: "1", repository_id: "1", repository: "HereLiesAz/one", run_id: "9",
    workflow_ref: "HereLiesAz/one/.github/workflows/ci.yml@refs/heads/main", workflow: "CI", sha: "abc", ref: "refs/heads/main",
  };
  let ledger = null;
  for (let i = 0; i < 100; i += 1) {
    const report = reportFromClaims(claims, { job: `job-${i}`, data: { blob: "x".repeat(5000) } }, "1");
    ledger = applyReport(ledger, report, `2026-01-01T00:00:${String(i % 60).padStart(2, "0")}Z`);
  }
  const reports = ledger.workflows[".github/workflows/ci.yml"].runs[0].reports;
  assert.ok(Object.keys(reports).length <= 20);
  assert.ok(JSON.stringify(boundLedger(ledger)).length < 800_000);
});

test("persists failed step metadata and the exact job log link", () => {
  const ledger = applyWebhookEvent(null, repository, workflow, "workflow_job", {
    workflow_job: { run_id: 10, name: "test", status: "completed", conclusion: "failure", html_url: "https://github.com/HereLiesAz/one/actions/runs/10/job/11",
      steps: [
        { name: "Install dependencies", status: "completed", conclusion: "success", number: 1 },
        { name: "pnpm test", status: "completed", conclusion: "failure", number: 2, completed_at: "2026-12-22T10:00:00Z" },
        { name: "Upload artifacts", status: "completed", conclusion: "skipped", number: 3 },
      ] },
  }, "t");
  const job = ledger.workflows[workflow.path].runs[0].jobs.test;
  assert.deepEqual(job.failed_steps, [{
    name: "pnpm test", conclusion: "failure", number: 2, completed_at: "2026-12-22T10:00:00Z",
  }]);
  assert.equal(job.html_url, "https://github.com/HereLiesAz/one/actions/runs/10/job/11");
});
