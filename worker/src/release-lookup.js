// Latest-release lookups for GET /download/<repository>.
//
// The route calls GitHub's public, unauthenticated API (so it cannot reveal private assets), and
// that quota is 60 requests an hour per egress IP, shared with every other Worker on it. A lookup
// that succeeded is therefore kept for RELEASE_LOOKUP_TTL_SECONDS: in this isolate's memory, and in
// the Cloudflare Cache API so other isolates in the colo reuse it. The Cache API does nothing on a
// workers.dev hostname, which is where this Worker is served today, so the in-isolate memo is what
// holds there. Failed lookups are not kept: the next scan tries GitHub again. The response the
// route sends the client stays `Cache-Control: no-store`; only the GitHub answer is cached.

export const RELEASE_LOOKUP_TTL_SECONDS = 60;
const MEMO_LIMIT = 256;
const memo = new Map();

// Repository names are case-insensitive, so /download/lefauxpass and /download/LeFauxPass share an entry.
function cacheKey(repository) {
  return new Request(`https://release-lookup.invalid/${encodeURIComponent(repository.toLowerCase())}`);
}

// Only what the route reads, so a release with many assets stays small in memory and cache.
function slim(release) {
  return {
    draft: Boolean(release?.draft),
    prerelease: Boolean(release?.prerelease),
    assets: Array.isArray(release?.assets)
      ? release.assets.map(({ id, name, created_at, browser_download_url }) => ({ id, name, created_at, browser_download_url }))
      : [],
  };
}

function defaultCache() {
  try {
    return globalThis.caches?.default ?? null;
  } catch {
    return null;
  }
}

/** Forget every in-isolate entry (tests). */
export function forgetReleaseLookups() {
  memo.clear();
}

/**
 * The latest release of a public repository, or null when GitHub did not answer with one
 * (non-OK, network failure or timeout). Answers from the memo or the Cache API for
 * RELEASE_LOOKUP_TTL_SECONDS after a successful lookup.
 */
export async function latestPublicRelease(repository, { timeoutMs, cache = defaultCache(), now = Date.now } = {}) {
  const key = repository.toLowerCase();
  const memoized = memo.get(key);
  if (memoized && memoized.expires > now()) return memoized.release;
  memo.delete(key);

  const remember = (release) => {
    memo.set(key, { release, expires: now() + RELEASE_LOOKUP_TTL_SECONDS * 1000 });
    while (memo.size > MEMO_LIMIT) memo.delete(memo.keys().next().value);
    return release;
  };

  if (cache) {
    try {
      const hit = await cache.match(cacheKey(repository));
      if (hit) return remember(slim(await hit.json()));
    } catch {
      // A cache failure is a miss.
    }
  }

  let release;
  try {
    const response = await fetch(`https://api.github.com/repos/${repository}/releases/latest`, {
      cache: "no-store",
      headers: { Accept: "application/vnd.github+json", "User-Agent": "HereLiesAz-app-download" },
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!response.ok) return null;
    release = slim(await response.json());
  } catch {
    return null;
  }

  if (cache) {
    try {
      await cache.put(cacheKey(repository), new Response(JSON.stringify(release), {
        headers: { "Content-Type": "application/json", "Cache-Control": `max-age=${RELEASE_LOOKUP_TTL_SECONDS}` },
      }));
    } catch {
      // Best effort: the memo still holds it.
    }
  }
  return remember(release);
}
