import assert from "node:assert/strict";
import test from "node:test";

import {
  compareRemoteRuns,
  createRemoteRunToken,
  markRemoteRunReported,
  recordRemoteRunStart,
  remoteRunSupersededBy,
  sweepExpiredRemoteRuns,
  normalizeRemoteRunState,
  sanitizeStatusDescription,
  verifyRemoteRunToken,
} from "../src/remote-run.js";

test("remote-run token round-trips and expires", async () => {
  const claims = {
    iat: 1_000,
    exp: 2_000,
    target_repository: "HereLiesAz/onwordly",
    target_check_sha: "a".repeat(40),
    source_workflow_path: ".github/workflows/kaggle-experiment.yml",
    provider: "kaggle",
    run_ref: "azwashere/onwordly-experiment-deadbeef",
  };
  const token = await createRemoteRunToken("test-secret", claims);
  assert.deepEqual(await verifyRemoteRunToken("test-secret", token, 1_500), { v: 1, ...claims });
  await assert.rejects(() => verifyRemoteRunToken("test-secret", token, 2_001), /expired/);
  await assert.rejects(() => verifyRemoteRunToken("wrong-secret", token, 1_500), /Invalid/);
});

test("remote-run state and description normalization are bounded", () => {
  assert.equal(normalizeRemoteRunState("complete"), "success");
  assert.equal(normalizeRemoteRunState("FAILED"), "failure");
  assert.throws(() => normalizeRemoteRunState("running"), /success or failure/);
  assert.equal(sanitizeStatusDescription("  hello   world  ", "fallback"), "hello world");
  assert.equal(sanitizeStatusDescription("x".repeat(200), "fallback").length, 140);
});

import { consumeRemoteRunJti, markRemoteRunJtiUsed, newRemoteRunJti, remoteRunJtiIsFresh } from "../src/remote-run.js";

const CLAIMS = { iat: 1_000, exp: 2_000, provider: "kaggle", run_ref: "a/b", publish_release: false };

function b64url(text) {
  return Buffer.from(text, "utf8").toString("base64url");
}

test("a tampered payload with the original signature is rejected", async () => {
  const token = await createRemoteRunToken("s3cret", CLAIMS);
  const [, signature] = token.split(".");
  const forged = b64url(JSON.stringify({ ...CLAIMS, v: 1, publish_release: true, exp: 9_999_999_999 }));
  await assert.rejects(() => verifyRemoteRunToken("s3cret", `${forged}.${signature}`, 1_500), /Invalid remote-run token/);
});

test("malformed tokens fail closed", async () => {
  const token = await createRemoteRunToken("s3cret", CLAIMS);
  for (const bad of ["", "abc", "a.b.c", `${token}.extra`, ".", `${token.split(".")[0]}.`]) {
    await assert.rejects(() => verifyRemoteRunToken("s3cret", bad, 1_500), /Malformed|Invalid/, bad);
  }
  await assert.rejects(() => verifyRemoteRunToken("", token, 1_500), /secret is required/);
  await assert.rejects(() => verifyRemoteRunToken("s3cret", token, 900), /not valid yet/);
});

test("a payload re-signed under another version or without timestamps is rejected", async () => {
  // Only the Worker's secret can sign, so craft payloads through createRemoteRunToken itself.
  const noTimes = await createRemoteRunToken("s3cret", { provider: "kaggle" });
  await assert.rejects(() => verifyRemoteRunToken("s3cret", noTimes, 1_500), /invalid timestamps/);
});

test("jti is single-use when a store is bound, and a no-op without one", async () => {
  const jti = newRemoteRunJti();
  assert.match(jti, /^[A-Za-z0-9_-]{16,64}$/);
  assert.notEqual(jti, newRemoteRunJti());
  assert.equal(await consumeRemoteRunJti(undefined, { jti }), true);

  const data = new Map();
  const store = {
    get: async (k) => data.get(k) ?? null,
    put: async (k, v, opts) => { data.set(k, v); store.last = opts; },
  };
  const claims = { jti, exp: 2_000 };
  assert.equal(await consumeRemoteRunJti(store, claims, 1_500), true);
  assert.ok(store.last.expirationTtl >= 60);
  assert.equal(await consumeRemoteRunJti(store, claims, 1_501), false);
  assert.equal(await consumeRemoteRunJti(store, { exp: 2_000 }, 1_500), false, "a token without a jti is refused when single-use is on");
  assert.equal(await consumeRemoteRunJti(store, { jti: "short", exp: 2_000 }, 1_500), false);
});

test("a jti stays usable until it is marked, so a failed first attempt can be retried", async () => {
  const entries = new Map();
  const store = { get: async (k) => entries.get(k), put: async (k, v) => { entries.set(k, v); } };
  const claims = { jti: newRemoteRunJti(), exp: 2_000 };
  assert.equal(await remoteRunJtiIsFresh(store, claims), true);
  assert.equal(await remoteRunJtiIsFresh(store, claims), true, "checking does not consume it");
  await markRemoteRunJtiUsed(store, claims, 1_500);
  assert.equal(await remoteRunJtiIsFresh(store, claims), false);
  assert.equal(await remoteRunJtiIsFresh(store, { exp: 2_000 }), false, "no jti: refused when single-use is on");
  assert.equal(await remoteRunJtiIsFresh(undefined, claims), true);
});


function memoryKv() {
  const data = new Map();
  return {
    data,
    async get(key) { return data.get(key)?.value ?? null; },
    async put(key, value, options = {}) { data.set(key, { value, metadata: options.metadata, ttl: options.expirationTtl }); },
    async list({ prefix = "", cursor } = {}) {
      // Two keys per page, to exercise the cursor.
      const names = [...data.keys()].filter((k) => k.startsWith(prefix)).sort();
      const offset = Number(cursor || 0);
      const keys = names.slice(offset, offset + 2).map((name) => ({ name, metadata: data.get(name).metadata }));
      const done = offset + 2 >= names.length;
      return { keys, list_complete: done, cursor: done ? undefined : String(offset + 2) };
    },
  };
}

const RUN = {
  target_repository: "HereLiesAz/onwordly",
  target_sha: "b".repeat(40),
  target_check_sha: "b".repeat(40),
  source_workflow_path: ".github/workflows/kaggle-experiment.yml",
  provider: "kaggle",
  run_ref: "azwashere/x",
};

test("runs order by central run id (numerically), then attempt", () => {
  assert.ok(compareRemoteRuns({ central_run_id: "9" }, { central_run_id: "10" }) < 0);
  assert.ok(compareRemoteRuns({ central_run_id: "10", run_attempt: 2 }, { central_run_id: "10", run_attempt: 1 }) > 0);
  assert.equal(compareRemoteRuns({ central_run_id: "10" }, { central_run_id: "10", run_attempt: 1 }), 0);
});

test("the latest start supersedes earlier tokens for the same status only", async () => {
  const kv = memoryKv();
  const old = { ...RUN, jti: "old", central_run_id: "5", run_attempt: 1, exp: 2_000 };
  const fresh = { ...old, jti: "new", run_attempt: 2 };
  assert.equal(await recordRemoteRunStart(kv, old, 1_000), null);
  assert.equal(await remoteRunSupersededBy(kv, old), null);
  assert.equal(await recordRemoteRunStart(kv, fresh, 1_000), null);
  assert.equal((await remoteRunSupersededBy(kv, old)).jti, "new");
  assert.equal(await remoteRunSupersededBy(kv, fresh), null);
  // An older start arriving late changes nothing and reports the newer run.
  assert.equal((await recordRemoteRunStart(kv, { ...old, jti: "late" }, 1_000)).jti, "new");
  assert.equal(await remoteRunSupersededBy(kv, fresh), null);
  // Another workflow on the same commit is a different status.
  assert.equal(await remoteRunSupersededBy(kv, { ...old, source_workflow_path: ".github/workflows/b.yml" }), null);
  // Without a binding nothing is recorded or refused.
  assert.equal(await recordRemoteRunStart(undefined, old), null);
  assert.equal(await remoteRunSupersededBy(undefined, old), null);
  // The record outlives the token, so a late callback still finds it.
  assert.ok([...kv.data.values()][0].ttl > 1_000);
});

test("the sweep finalizes expired pending runs once and keeps failed finalizations pending", async () => {
  const kv = memoryKv();
  const runs = ["a", "b", "c", "d", "e"].map((name, i) => ({
    ...RUN, source_workflow_path: `.github/workflows/${name}.yml`, jti: name, central_run_id: String(i + 1), exp: 1_000,
  }));
  for (const run of runs) await recordRemoteRunStart(kv, run, 500);
  await markRemoteRunReported(kv, runs[1], 600); // reported: left alone
  await recordRemoteRunStart(kv, { ...runs[2], jti: "c2", run_attempt: 2, exp: 9_000 }, 600); // superseded by a live attempt
  await markRemoteRunReported(kv, { ...runs[3], jti: "someone-else" }, 600); // not the recorded token: no effect

  // Inside the grace period after expiry nothing is touched.
  assert.deepEqual(await sweepExpiredRemoteRuns(kv, async () => assert.fail("too early"), 1_100), []);

  const seen = [];
  const finalized = await sweepExpiredRemoteRuns(kv, async (record) => {
    seen.push(record.jti);
    if (record.jti === "e") throw new Error("GitHub down");
  }, 5_000);
  assert.deepEqual(seen.sort(), ["a", "d", "e"]);
  assert.deepEqual(finalized.map((r) => r.jti).sort(), ["a", "d"]);
  const again = [];
  await sweepExpiredRemoteRuns(kv, async (record) => { again.push(record.jti); }, 5_000);
  assert.deepEqual(again, ["e"], "only the one whose finalization failed is retried");
});

test("the sweep does not overwrite a newer pending run recorded while it finalized the old one", async () => {
  const kv = memoryKv();
  const old = { ...RUN, jti: "old", central_run_id: "1", exp: 1_000 };
  await recordRemoteRunStart(kv, old, 500);
  const newer = { ...RUN, jti: "new", central_run_id: "2", exp: 9_000 };
  const finalized = await sweepExpiredRemoteRuns(kv, async () => {
    // A rerun starts while the failure for the old run is being dispatched.
    await recordRemoteRunStart(kv, newer, 5_000);
  }, 5_000);
  assert.deepEqual(finalized.map((r) => r.jti), ["old"]);
  const record = JSON.parse([...kv.data.values()][0].value);
  assert.equal(record.jti, "new");
  assert.equal(record.state, "pending", "the newer run stays pending");
});

test("the sweep does not turn a record reported during finalization into expired", async () => {
  const kv = memoryKv();
  const run = { ...RUN, jti: "late", central_run_id: "1", exp: 1_000 };
  await recordRemoteRunStart(kv, run, 500);
  await sweepExpiredRemoteRuns(kv, async () => { await markRemoteRunReported(kv, run, 5_000); }, 5_000);
  assert.equal(JSON.parse([...kv.data.values()][0].value).state, "reported");
});
