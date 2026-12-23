const REMOTE_RUN_RECORD_PREFIX = "remote-run-latest:";
const REMOTE_RUN_RECORD_GRACE_SECONDS = 2 * 86400;

function jtiKey(claims) {
  const jti = String(claims?.jti || "");
  return /^[A-Za-z0-9_-]{16,64}$/.test(jti) ? `remote-run-jti:${jti}` : null;
}

function compareRuns(a, b) {
  const idA = /^\d+$/.test(String(a?.central_run_id ?? "")) ? BigInt(a.central_run_id) : 0n;
  const idB = /^\d+$/.test(String(b?.central_run_id ?? "")) ? BigInt(b.central_run_id) : 0n;
  if (idA !== idB) return idA < idB ? -1 : 1;
  const attemptA = Number.isSafeInteger(Number(a?.run_attempt)) && Number(a.run_attempt) > 0 ? Number(a.run_attempt) : 1;
  const attemptB = Number.isSafeInteger(Number(b?.run_attempt)) && Number(b.run_attempt) > 0 ? Number(b.run_attempt) : 1;
  return attemptA - attemptB;
}

function parseRecord(value) {
  if (typeof value !== "string" || !value) return null;
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

/**
 * Serialized Durable Object storage for remote-run callback state. The public Worker
 * talks to this through a single named Durable Object, so check-and-write operations
 * are atomic with respect to concurrent callbacks and new run starts.
 */
export class RemoteRunRegistryStore {
  constructor(storage, clock = () => Date.now()) {
    this.storage = storage;
    this.clock = clock;
    this.tail = Promise.resolve();
  }

  serial(work) {
    const next = this.tail.then(work, work);
    this.tail = next.catch(() => {});
    return next;
  }

  async readEntry(key, nowMs = this.clock()) {
    const entry = await this.storage.get(key);
    if (!entry) return null;
    if (Number.isFinite(entry.expiresAt) && entry.expiresAt <= nowMs) {
      await this.storage.delete(key);
      return null;
    }
    return entry;
  }

  async writeEntry(key, value, options = {}, nowSeconds = Math.floor(this.clock() / 1000)) {
    const ttl = Number(options.expirationTtl);
    const expiresAt = Number.isFinite(ttl) && ttl > 0
      ? (nowSeconds + Math.max(1, Math.trunc(ttl))) * 1000
      : null;
    await this.storage.put(key, {
      value: String(value),
      expiresAt,
      metadata: options.metadata ?? null,
    });
  }

  get(key) {
    return this.serial(async () => (await this.readEntry(key))?.value ?? null);
  }

  put(key, value, options = {}) {
    return this.serial(() => this.writeEntry(key, value, options));
  }

  delete(key) {
    return this.serial(() => this.storage.delete(key));
  }

  list({ prefix = "", cursor, limit = 1000 } = {}) {
    return this.serial(async () => {
      const pageLimit = Math.min(1000, Math.max(1, Math.trunc(Number(limit) || 1000)));
      const rows = await this.storage.list({
        prefix,
        ...(cursor ? { startAfter: cursor } : {}),
        limit: pageLimit,
      });
      const keys = [];
      let lastSeen;
      for (const [name, entry] of rows) {
        lastSeen = name;
        if (Number.isFinite(entry?.expiresAt) && entry.expiresAt <= this.clock()) {
          await this.storage.delete(name);
          continue;
        }
        keys.push({ name, metadata: entry?.metadata ?? null });
      }
      const listComplete = rows.size < pageLimit;
      return {
        keys,
        list_complete: listComplete,
        ...(listComplete || !lastSeen ? {} : { cursor: lastSeen }),
      };
    });
  }

  claimJti(claims, now = Math.floor(this.clock() / 1000), leaseSeconds = 600) {
    return this.serial(async () => {
      const key = jtiKey(claims);
      const exp = Number(claims?.exp);
      if (!key || !Number.isFinite(exp) || exp < now) return false;
      const current = await this.readEntry(key, now * 1000);
      if (current?.value === "1") return false;
      if (current?.value === "processing" && Number(current.claimUntil) > now) return false;
      const claimId = crypto.randomUUID();
      await this.storage.put(key, {
        value: "processing",
        claimId,
        claimUntil: now + Math.max(60, Math.trunc(leaseSeconds)),
        expiresAt: (exp + 60) * 1000,
        metadata: { state: "processing", exp },
      });
      return claimId;
    });
  }

  isJtiProcessing(claims, now = Math.floor(this.clock() / 1000)) {
    return this.serial(async () => {
      const key = jtiKey(claims);
      if (!key) return false;
      const current = await this.readEntry(key, now * 1000);
      return current?.value === "processing" && Number(current.claimUntil) > now;
    });
  }

  releaseJtiClaim(claims, claimId) {
    return this.serial(async () => {
      const key = jtiKey(claims);
      if (!key || !claimId) return false;
      const current = await this.readEntry(key);
      if (current?.value !== "processing" || current.claimId !== claimId) return false;
      await this.storage.delete(key);
      return true;
    });
  }

  markJtiUsed(claims, now = Math.floor(this.clock() / 1000), claimId) {
    return this.serial(async () => {
      const key = jtiKey(claims);
      const exp = Number(claims?.exp);
      if (!key || !Number.isFinite(exp)) return false;
      const current = await this.readEntry(key, now * 1000);
      if (claimId && current?.value === "processing" && current.claimId !== claimId) return false;
      if (claimId && current?.value !== "processing" && current?.value !== "1") return false;
      await this.storage.put(key, {
        value: "1",
        expiresAt: Math.max(now + 60, exp + 60) * 1000,
        metadata: { state: "used", exp },
      });
      return true;
    });
  }

  recordRemoteRunStart(key, claims, record, now = Math.floor(this.clock() / 1000)) {
    return this.serial(async () => {
      const existingEntry = await this.readEntry(key, now * 1000);
      const existing = parseRecord(existingEntry?.value);
      if (existing && compareRuns(existing, claims) > 0) return existing;
      if (existing && existing.jti !== claims.jti) {
        const previousJtiKey = jtiKey(existing);
        const previousJti = previousJtiKey ? await this.readEntry(previousJtiKey, now * 1000) : null;
        if (previousJti?.value === "processing" && Number(previousJti.claimUntil) > now) {
          return { ...existing, callback_processing: true };
        }
      }
      const ttl = Math.max(60, Math.trunc(Number(record.exp) - now) + REMOTE_RUN_RECORD_GRACE_SECONDS);
      await this.storage.put(key, {
        value: JSON.stringify(record),
        expiresAt: (now + ttl) * 1000,
        metadata: { state: record.state, exp: record.exp },
      });
      return null;
    });
  }

  markRemoteRunReported(key, claims, now = Math.floor(this.clock() / 1000), claimId) {
    return this.serial(async () => {
      const entry = await this.readEntry(key, now * 1000);
      const record = parseRecord(entry?.value);
      if (!record || record.jti !== claims.jti) return false;
      const usedKey = jtiKey(claims);
      const currentJti = usedKey ? await this.readEntry(usedKey, now * 1000) : null;
      if (claimId && (currentJti?.value !== "processing" || currentJti.claimId !== claimId)) return false;
      const updated = { ...record, state: "reported" };
      const ttl = Math.max(60, Math.trunc(Number(updated.exp) - now) + REMOTE_RUN_RECORD_GRACE_SECONDS);
      await this.storage.put(key, {
        value: JSON.stringify(updated),
        expiresAt: (now + ttl) * 1000,
        metadata: { state: updated.state, exp: updated.exp },
      });
      if (usedKey) {
        await this.storage.put(usedKey, {
          value: "1",
          expiresAt: Math.max(now + 60, Number(claims.exp) + 60) * 1000,
          metadata: { state: "used", exp: claims.exp },
        });
      }
      return true;
    });
  }

  sweepExpiredJtis(nowMs = this.clock()) {
    return this.serial(async () => {
      let cursor;
      let removed = 0;
      do {
        const page = await this.storage.list({
          prefix: "remote-run-jti:",
          ...(cursor ? { startAfter: cursor } : {}),
          limit: 1000,
        });
        let lastSeen;
        for (const [name, entry] of page) {
          lastSeen = name;
          if (Number.isFinite(entry?.expiresAt) && entry.expiresAt <= nowMs) {
            await this.storage.delete(name);
            removed += 1;
          }
        }
        cursor = page.size < 1000 ? undefined : lastSeen;
      } while (cursor);
      return removed;
    });
  }

  markExpiredIfCurrent(key, finalizedRecord, now = Math.floor(this.clock() / 1000)) {
    return this.serial(async () => {
      const entry = await this.readEntry(key, now * 1000);
      const current = parseRecord(entry?.value);
      if (!current || current.jti !== finalizedRecord.jti || current.state !== "pending") return false;
      const currentJtiKey = jtiKey(current);
      const currentJti = currentJtiKey ? await this.readEntry(currentJtiKey, now * 1000) : null;
      if (currentJti?.value === "processing" && Number(currentJti.claimUntil) > now) return false;
      const updated = { ...current, state: "expired" };
      const ttl = Math.max(60, Math.trunc(Number(updated.exp) - now) + REMOTE_RUN_RECORD_GRACE_SECONDS);
      await this.storage.put(key, {
        value: JSON.stringify(updated),
        expiresAt: (now + ttl) * 1000,
        metadata: { state: updated.state, exp: updated.exp },
      });
      return true;
    });
  }
}
