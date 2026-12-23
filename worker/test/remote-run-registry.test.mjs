import assert from "node:assert/strict";
import test from "node:test";

import { RemoteRunRegistryStore } from "../src/remote-run-registry.js";

class MemoryStorage {
  constructor() { this.data = new Map(); }
  async get(key) { return this.data.get(key); }
  async put(key, value) { this.data.set(key, structuredClone(value)); }
  async delete(key) { return this.data.delete(key); }
  async list({ prefix = "", startAfter, limit = 1000 } = {}) {
    const entries = [...this.data.entries()]
      .filter(([key]) => key.startsWith(prefix) && (!startAfter || key > startAfter))
      .sort(([a], [b]) => a.localeCompare(b))
      .slice(0, limit);
    return new Map(entries);
  }
}

const RUN = {
  jti: "callback-token-1234567890",
  exp: 2_000,
  central_run_id: "10",
  run_attempt: 1,
  target_repository: "HereLiesAz/example",
  target_sha: "a".repeat(40),
  target_check_sha: "b".repeat(40),
  source_workflow_path: ".github/workflows/ci.yml",
  provider: "kaggle",
  run_ref: "kernel-42",
  details_url: "",
};

test("concurrent callback claims are serialized and only one wins", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const claims = await Promise.all(Array.from({ length: 20 }, () => store.claimJti(RUN, 1_000, 600)));
  assert.equal(claims.filter(Boolean).length, 1);
  assert.equal(await store.claimJti(RUN, 1_000, 600), false);
});

test("a failed callback can release its lease, while a completed callback is single-use", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const firstClaim = await store.claimJti(RUN, 1_000, 600);
  assert.ok(firstClaim);
  assert.equal(await store.releaseJtiClaim(RUN, firstClaim), true);
  const secondClaim = await store.claimJti(RUN, 1_000, 600);
  assert.ok(secondClaim);
  assert.equal(await store.markJtiUsed(RUN, 1_000, secondClaim), true);
  assert.equal(await store.claimJti(RUN, 1_000, 600), false);
});

test("a stale callback lease cannot release a newer callback's reservation", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const first = await store.claimJti(RUN, 1_000, 60);
  const second = await store.claimJti(RUN, 1_061, 600);
  assert.ok(first);
  assert.ok(second);
  assert.notEqual(first, second);
  assert.equal(await store.releaseJtiClaim(RUN, first), false);
  assert.equal(await store.claimJti(RUN, 1_061, 600), false);
  assert.equal(await store.releaseJtiClaim(RUN, second), true);
});

test("a newer run waits while the previous callback is finalizing", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const key = "remote-run-latest:HereLiesAz/example:" + RUN.target_check_sha + ":" + RUN.source_workflow_path;
  await store.recordRemoteRunStart(key, RUN, { state: "pending", ...RUN }, 1_000);
  const claimId = await store.claimJti(RUN, 1_000, 600);
  const newer = { ...RUN, jti: "callback-token-0987654321", central_run_id: "11", run_attempt: 1 };
  const blocked = await store.recordRemoteRunStart(key, newer, { state: "pending", ...newer }, 1_001);
  assert.equal(blocked.callback_processing, true);
  assert.equal(JSON.parse(await store.get(key)).jti, RUN.jti);
  await store.releaseJtiClaim(RUN, claimId);
  assert.equal(await store.recordRemoteRunStart(key, newer, { state: "pending", ...newer }, 1_002), null);
  assert.equal(JSON.parse(await store.get(key)).jti, newer.jti);
});

test("latest-run start ordering is atomic and refuses an older run", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const key = "remote-run-latest:HereLiesAz/example:" + RUN.target_check_sha + ":" + RUN.source_workflow_path;
  const record = { state: "pending", ...RUN };
  assert.equal(await store.recordRemoteRunStart(key, RUN, record, 1_000), null);
  const newer = { ...RUN, jti: "callback-token-0987654321", central_run_id: "11", run_attempt: 1 };
  const newerRecord = { ...record, ...newer };
  assert.equal(await store.recordRemoteRunStart(key, newer, newerRecord, 1_000), null);
  const stale = await store.recordRemoteRunStart(key, RUN, record, 1_000);
  assert.equal(stale.jti, newer.jti);
  assert.equal(JSON.parse(await store.get(key)).jti, newer.jti);
});

test("reported state and token consumption are one serialized write", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const key = "remote-run-latest:HereLiesAz/example:" + RUN.target_check_sha + ":" + RUN.source_workflow_path;
  await store.recordRemoteRunStart(key, RUN, { state: "pending", ...RUN }, 1_000);
  const claimId = await store.claimJti(RUN, 1_000, 600);
  assert.ok(claimId);
  assert.equal(await store.markRemoteRunReported(key, RUN, 1_000, "wrong-lease"), false);
  assert.equal(await store.markRemoteRunReported(key, RUN, 1_000, claimId), true);
  assert.equal(JSON.parse(await store.get(key)).state, "reported");
  assert.equal(await store.get("remote-run-jti:" + RUN.jti), "1");
  assert.equal(await store.claimJti(RUN, 1_000, 600), false);
});

test("hourly cleanup removes expired JTI keys but keeps live reservations", async () => {
  const storage = new MemoryStorage();
  const store = new RemoteRunRegistryStore(storage);
  await storage.put("remote-run-jti:expired-token-123456", {
    value: "1", expiresAt: 1_000, metadata: { state: "used", exp: 1 },
  });
  await storage.put("remote-run-jti:live-token-123456789", {
    value: "processing", claimId: "live", claimUntil: 9_000,
    expiresAt: 9_000_000, metadata: { state: "processing", exp: 9_000 },
  });
  assert.equal(await store.sweepExpiredJtis(2_000), 1);
  assert.equal(await store.get("remote-run-jti:expired-token-123456"), null);
  assert.equal(await store.get("remote-run-jti:live-token-123456789"), "processing");
});

test("expiry sweep leaves an actively claimed callback pending", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const key = "remote-run-latest:HereLiesAz/example:" + RUN.target_check_sha + ":" + RUN.source_workflow_path;
  await store.recordRemoteRunStart(key, RUN, { state: "pending", ...RUN }, 1_000);
  const claimId = await store.claimJti(RUN, 1_000, 600);
  assert.ok(claimId);
  assert.equal(await store.isJtiProcessing(RUN, 1_000), true);
  assert.equal(await store.markExpiredIfCurrent(key, RUN, 1_500), false);
  await store.releaseJtiClaim(RUN, claimId);
  assert.equal(await store.isJtiProcessing(RUN, 1_700), false);
  assert.equal(await store.markExpiredIfCurrent(key, RUN, 1_700), true);
  assert.equal(JSON.parse(await store.get(key)).state, "expired");
});

test("expiry marking never overwrites a newer pending run", async () => {
  const store = new RemoteRunRegistryStore(new MemoryStorage());
  const key = "remote-run-latest:HereLiesAz/example:" + RUN.target_check_sha + ":" + RUN.source_workflow_path;
  await store.recordRemoteRunStart(key, RUN, { state: "pending", ...RUN }, 1_000);
  const newer = { ...RUN, jti: "callback-token-0987654321", central_run_id: "11" };
  await store.recordRemoteRunStart(key, newer, { state: "pending", ...newer }, 1_000);
  assert.equal(await store.markExpiredIfCurrent(key, RUN, 1_000), false);
  const record = JSON.parse(await store.get(key));
  assert.equal(record.jti, newer.jti);
  assert.equal(record.state, "pending");
});
