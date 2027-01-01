import assert from "node:assert/strict";
import test from "node:test";

import { MAX_SHARE_ISSUES_PER_DAY, receiveShareReport } from "../src/share-report.js";

const GOOD = { schema: 1, appVersion: "0.133.1", platform: "desktop", bugReports: ["@octocat </pre> broke"] };

const req = (body) => new Request("https://w/share-report/aive", { method: "POST", body: JSON.stringify(body) });

function github(recent = []) {
  const calls = [];
  return {
    calls,
    fn: async (path, method, body) => {
      calls.push({ path, method, body });
      return method === "GET" ? recent : {};
    },
  };
}

test("a report becomes one issue with the sender's text escaped inside a block", async () => {
  const gh = github();
  assert.equal((await receiveShareReport(req(GOOD), "aive", gh.fn)).status, 201);
  const filed = gh.calls.at(-1);
  assert.equal(filed.path, "/repos/HereLiesAz/aive/issues");
  assert.deepEqual(filed.body.labels, ["shared-report"]);
  assert.ok(filed.body.body.includes("<pre>@octocat &lt;/pre&gt; broke</pre>"));
});

test("anything outside the shape, or another repository, files nothing", async () => {
  const gh = github();
  assert.equal((await receiveShareReport(req({ ...GOOD, extra: 1 }), "aive", gh.fn)).status, 400);
  assert.equal((await receiveShareReport(req({ ...GOOD, bugReports: [] }), "aive", gh.fn)).status, 400);
  assert.equal((await receiveShareReport(req(GOOD), "illumera", gh.fn)).status, 404);
  assert.equal(gh.calls.length, 0);
});

test("the day's cap stops more issues", async () => {
  const now = Date.parse("2027-01-02T00:00:00Z");
  const recent = Array.from({ length: MAX_SHARE_ISSUES_PER_DAY }, () => ({ created_at: "2027-01-01T12:00:00Z" }));
  const gh = github(recent);
  assert.equal((await receiveShareReport(req(GOOD), "aive", gh.fn, now)).status, 429);
  assert.equal(gh.calls.length, 1);
});
