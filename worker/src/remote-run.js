const PURPOSE = "HereLiesAz/workflows:remote-run-callback:v1";

export async function createRemoteRunToken(secret, claims) {
  if (!secret) throw new Error("Remote-run signing secret is required");
  const payload = {
    ...claims,
    v: 1,
  };
  const encoded = base64UrlEncodeUtf8(JSON.stringify(payload));
  const signature = await sign(secret, encoded);
  return `${encoded}.${base64UrlEncodeBytes(signature)}`;
}

export async function verifyRemoteRunToken(secret, token, now = Math.floor(Date.now() / 1000)) {
  if (!secret) throw new Error("Remote-run signing secret is required");
  const [encoded, signatureText, extra] = String(token || "").split(".");
  if (!encoded || !signatureText || extra !== undefined) throw new Error("Malformed remote-run token");

  const valid = await verify(secret, encoded, base64UrlDecode(signatureText));
  if (!valid) throw new Error("Invalid remote-run token");

  let payload;
  try {
    payload = JSON.parse(new TextDecoder().decode(base64UrlDecode(encoded)));
  } catch {
    throw new Error("Malformed remote-run payload");
  }

  if (payload.v !== 1) throw new Error("Unsupported remote-run token version");
  if (!Number.isFinite(payload.iat) || !Number.isFinite(payload.exp)) throw new Error("Remote-run token has invalid timestamps");
  if (payload.iat > now + 60) throw new Error("Remote-run token is not valid yet");
  if (payload.exp < now) throw new Error("Remote-run token has expired");
  return payload;
}

/**
 * Single-use enforcement. `store` is an optional Workers KV namespace (binding REMOTE_RUN_JTI).
 * The Worker has no storage binding today, so without one this is a no-op and the short TTL is the
 * only bound; with one, the first callback consumes the token's jti and later ones are refused.
 * KV is eventually consistent, so this narrows replay rather than making it atomic.
 * Returns true when the token may be used.
 */
function jtiKey(claims) {
  const jti = String(claims?.jti || "");
  return /^[A-Za-z0-9_-]{16,64}$/.test(jti) ? `remote-run-jti:${jti}` : null;
}

/** True when the token may still be used: single-use is off, or its jti was not recorded yet. */
export async function remoteRunJtiIsFresh(store, claims) {
  if (!store) return true;
  const key = jtiKey(claims);
  return key !== null && !(await store.get(key));
}

/** Atomically reserve a callback token while its finalizer is dispatched. */
export async function claimRemoteRunJti(store, claims, now = Math.floor(Date.now() / 1000), leaseSeconds = 600) {
  if (!store) return true;
  if (typeof store.claimJti === "function") return store.claimJti(claims, now, leaseSeconds);
  return remoteRunJtiIsFresh(store, claims);
}

/** Release a reservation only when validation or finalizer dispatch failed before acceptance. */
export async function releaseRemoteRunJtiClaim(store, claims) {
  if (typeof store?.releaseJtiClaim === "function") return store.releaseJtiClaim(claims);
}

/** Records the jti as used. Call it only once the callback was accepted and the finalizer dispatched. */
export async function markRemoteRunJtiUsed(store, claims, now = Math.floor(Date.now() / 1000)) {
  const key = store ? jtiKey(claims) : null;
  if (!key) return;
  if (typeof store.markJtiUsed === "function") return store.markJtiUsed(claims, now);
  const ttl = Math.max(60, Math.trunc(Number(claims.exp) - now) + 60);
  await store.put(key, "1", { expirationTtl: ttl });
}

/**
 * Check-and-record in one call, for callers that have nothing to do in between.
 * Returns true when the token may be used.
 */
export async function consumeRemoteRunJti(store, claims, now = Math.floor(Date.now() / 1000)) {
  if (!(await remoteRunJtiIsFresh(store, claims))) return false;
  await markRemoteRunJtiUsed(store, claims, now);
  return true;
}

/**
 * Latest-run records, in the same optional REMOTE_RUN_JTI namespace. One key per target
 * repository + check SHA + workflow (the commit status the run finalizes), holding the newest
 * central run (run id, then attempt) that was issued a callback token for it, that token's jti and
 * expiry, and whether it is still pending. A callback whose token is not the recorded one is from a
 * superseded run and is refused; the hourly sweep fails records still pending after their token
 * expired. Without the binding none of this happens. KV is eventually consistent, so two starts or
 * a start and a callback within about a minute of each other can still race.
 */
export const REMOTE_RUN_RECORD_PREFIX = "remote-run-latest:";
// A record outlives its token so a late callback from an older run still finds the newer record,
// and the sweep still sees an expired pending one.
const REMOTE_RUN_RECORD_GRACE_SECONDS = 2 * 86400;
// The sweep leaves a pending record alone until this long after its token expired, so a callback
// accepted in the token's last seconds can finish dispatching and mark it reported first.
export const REMOTE_RUN_SWEEP_GRACE_SECONDS = 600;
export const REMOTE_RUN_EXPIRED_DESCRIPTION = "No result before the run's token expired.";

export function remoteRunRecordKey(claims) {
  const repository = String(claims?.target_repository || "");
  const checkSha = String(claims?.target_check_sha || "");
  const workflow = String(claims?.source_workflow_path || "");
  if (!repository || !checkSha || !workflow) return null;
  return `${REMOTE_RUN_RECORD_PREFIX}${repository}:${checkSha}:${workflow}`;
}

/** Orders two runs by central run id, then attempt: negative when a is older than b. */
export function compareRemoteRuns(a, b) {
  const idA = runIdOf(a);
  const idB = runIdOf(b);
  if (idA !== idB) return idA < idB ? -1 : 1;
  return attemptOf(a) - attemptOf(b);
}

function runIdOf(value) {
  const text = String(value?.central_run_id ?? "");
  return /^\d+$/.test(text) ? BigInt(text) : 0n;
}

function attemptOf(value) {
  const attempt = Number(value?.run_attempt ?? 1);
  return Number.isSafeInteger(attempt) && attempt > 0 ? attempt : 1;
}

async function readRecord(store, key) {
  const text = await store.get(key);
  if (!text) return null;
  try {
    const record = JSON.parse(text);
    return record && typeof record === "object" ? record : null;
  } catch {
    return null;
  }
}

async function writeRecord(store, key, record, now) {
  const ttl = Math.max(60, Math.trunc(Number(record.exp) - now) + REMOTE_RUN_RECORD_GRACE_SECONDS);
  await store.put(key, JSON.stringify(record), {
    expirationTtl: ttl,
    metadata: { state: record.state, exp: record.exp },
  });
}

/**
 * Records `claims` (a token about to be issued) as the latest run for its status. Returns the
 * recorded newer run instead, writing nothing, when a later run (or a later attempt) already started.
 */
export async function recordRemoteRunStart(store, claims, now = Math.floor(Date.now() / 1000)) {
  if (!store) return null;
  const key = remoteRunRecordKey(claims);
  if (!key) return null;
  const record = {
    state: "pending",
    jti: claims.jti,
    exp: claims.exp,
    central_run_id: String(claims.central_run_id ?? ""),
    run_attempt: attemptOf(claims),
    target_repository: claims.target_repository,
    target_sha: claims.target_sha,
    target_check_sha: claims.target_check_sha,
    source_workflow_path: claims.source_workflow_path,
    provider: claims.provider,
    run_ref: claims.run_ref,
    details_url: claims.details_url,
  };
  if (typeof store.recordRemoteRunStart === "function") {
    return store.recordRemoteRunStart(key, claims, record, now);
  }
  const existing = await readRecord(store, key);
  if (existing && compareRemoteRuns(existing, claims) > 0) return existing;
  await writeRecord(store, key, record, now);
  return null;
}

/**
 * The newer run that replaced the one `claims` belongs to, or null when the token is still the
 * latest for its status (or nothing was recorded, as for a token issued before records existed).
 */
export async function remoteRunSupersededBy(store, claims) {
  if (!store) return null;
  const key = remoteRunRecordKey(claims);
  if (!key) return null;
  const record = await readRecord(store, key);
  if (!record || record.jti === claims.jti) return null;
  return compareRemoteRuns(record, claims) >= 0 ? record : null;
}

/** Marks the token's record reported, so the sweep leaves it alone. Only for the recorded token. */
export async function markRemoteRunReported(store, claims, now = Math.floor(Date.now() / 1000)) {
  if (!store) return;
  const key = remoteRunRecordKey(claims);
  if (!key) return;
  if (typeof store.markRemoteRunReported === "function") {
    return store.markRemoteRunReported(key, claims, now);
  }
  const record = await readRecord(store, key);
  if (!record || record.jti !== claims.jti) return;
  await writeRecord(store, key, { ...record, state: "reported" }, now);
}

/**
 * Finds runs still pending after their token expired and hands each to `finalize(record)`; once
 * that resolves the record is marked expired. A finalize that throws leaves the record pending for
 * the next sweep. Returns the records finalized.
 */
export async function sweepExpiredRemoteRuns(store, finalize, now = Math.floor(Date.now() / 1000)) {
  if (!store) return [];
  const finalized = [];
  let cursor;
  do {
    const page = await store.list({ prefix: REMOTE_RUN_RECORD_PREFIX, cursor });
    for (const { name, metadata } of page.keys || []) {
      // Metadata saves a read for the common case; the record itself is checked again below.
      if (metadata && (metadata.state !== "pending" || !(Number(metadata.exp) + REMOTE_RUN_SWEEP_GRACE_SECONDS < now))) continue;
      const record = await readRecord(store, name);
      if (!record || record.state !== "pending") continue;
      if (!(Number(record.exp) + REMOTE_RUN_SWEEP_GRACE_SECONDS < now)) continue;
      try {
        await finalize(record);
      } catch (error) {
        console.error(`remote-run sweep: could not finalize ${name}`, error);
        continue;
      }
      // The finalizer awaited the network: a rerun may have recorded a newer pending run under this
      // key meanwhile (or the callback reported this one late). Writing the stale copy back would
      // erase that, so only expire the record that is still the one that was finalized.
      if (typeof store.markExpiredIfCurrent === "function") {
        await store.markExpiredIfCurrent(name, record, now);
      } else {
        const current = await readRecord(store, name);
        if (current && current.jti === record.jti && current.state === "pending") {
          await writeRecord(store, name, { ...current, state: "expired" }, now);
        }
      }
      finalized.push(record);
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return finalized;
}

export function newRemoteRunJti() {
  const bytes = crypto.getRandomValues(new Uint8Array(18));
  return base64UrlEncodeBytes(bytes);
}

export function normalizeRemoteRunState(value) {
  const state = String(value || "").toLowerCase();
  if (state === "success" || state === "completed" || state === "complete") return "success";
  if (["failure", "failed", "error", "cancelled", "canceled"].includes(state)) return "failure";
  throw new Error("Remote-run state must be success or failure");
}

export function sanitizeStatusDescription(value, fallback) {
  const text = String(value || fallback || "").replace(/\s+/g, " ").trim();
  return text.slice(0, 140) || String(fallback || "Remote run finished.").slice(0, 140);
}

async function sign(secret, payload) {
  const key = await importKey(secret, ["sign"]);
  const signature = await crypto.subtle.sign(
    "HMAC",
    key,
    new TextEncoder().encode(`${PURPOSE}:${payload}`),
  );
  return new Uint8Array(signature);
}

async function verify(secret, payload, signature) {
  const key = await importKey(secret, ["verify"]);
  return crypto.subtle.verify(
    "HMAC",
    key,
    signature,
    new TextEncoder().encode(`${PURPOSE}:${payload}`),
  );
}

async function importKey(secret, usages) {
  return crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(String(secret)),
    { name: "HMAC", hash: "SHA-256" },
    false,
    usages,
  );
}

function base64UrlEncodeUtf8(value) {
  return base64UrlEncodeBytes(new TextEncoder().encode(value));
}

function base64UrlEncodeBytes(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function base64UrlDecode(value) {
  const normalized = String(value).replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - (normalized.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}
