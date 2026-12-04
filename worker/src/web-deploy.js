// Web deploy: builds one pushed commit of a repository and publishes only its build output.
//
// IDEaz (HereLiesAz/IDEaz) calls this after pushing a project to its own, private, repository.
// None of the other routes fit that caller: /register and /remote-run/start accept only this
// repository's Actions OIDC, /webhook needs a registered hook and the registry excludes private
// repositories, and the legacy /dispatch needs a workflow file in the target. So the project
// carries no workflow at all; the Worker dispatches the central web-deploy.yml, which builds the
// commit without secrets, publishes the output directory to Cloudflare Pages with the central
// credentials, and reports back as a commit status the app polls.
//
// The caller authenticates with its own GitHub token, which is used for two calls: a read of the
// repository as that token sees it, and a write probe that proves the token itself may write to it
// (see writeProbe below). The token is never stored or forwarded.

const OWNER_LOGIN = "HereLiesAz";
const OWNER_ID = "103241502";
const CENTRAL_REPOSITORY = "HereLiesAz/workflows";
const MAX_BODY_BYTES = 16 * 1024;
const MAX_PAGES_PROJECT_CHARS = 58;

export const WEB_DEPLOY_WORKFLOW = "web-deploy.yml";
export const WEB_DEPLOY_STATUS_CONTEXT = "ideaz/web-deploy";

/**
 * The Cloudflare Pages project for a repository: lowercase letters, digits and dashes, at most
 * 58 characters. The repository ID keeps two names that slug alike ("My.App", "my-app") apart,
 * and keeps the project stable across a rename.
 */
export function pagesProjectName(repositoryName, repositoryId) {
  const id = String(repositoryId);
  if (!/^\d+$/.test(id)) throw new Error("repository ID must be numeric");
  const suffix = `-${Number(id).toString(36)}`;
  const slug = String(repositoryName || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  const head = `ideaz-${slug}`.slice(0, MAX_PAGES_PROJECT_CHARS - suffix.length).replace(/-+$/g, "");
  return `${head}${suffix}`;
}

export function pagesSiteUrl(project) {
  return `https://${project}.pages.dev`;
}

// A write that cannot succeed. `permissions.push` in GET /repos/{owner}/{repo} reports the user's
// role on the repository, not what the token was granted: a fine-grained token with only
// Metadata/Contents read still reports push: true for a user who can push. So the token is made to
// attempt a write instead. GitHub checks the token's grant before it looks at the request, so a
// token without Contents: write is refused with 403 (or 404), and one with it reaches validation
// and gets 422, because the SHA names no object: a ref can never point at the all-zero SHA, so the
// probe cannot create anything. The ref is also outside refs/heads and refs/tags, so even if it
// could exist it would be no branch or tag and would trigger nothing.
export const WRITE_PROBE_REF = "refs/ideaz-web-deploy/write-probe";
export const WRITE_PROBE_SHA = "0".repeat(40);

/**
 * POST /web-deploy {repository: "HereLiesAz/name", sha: "<40 hex>"}
 * Authorization: Bearer <the caller's GitHub token>
 *
 * appApi(path, method, body, allowEmpty) calls GitHub as this Worker's App and throws on failure.
 * callerApi(token, path, method, body) calls GitHub with the caller's token and returns
 * {status, body}.
 */
export async function receiveWebDeploy(request, { appApi, callerApi }) {
  const bearer = request.headers.get("Authorization") || "";
  const match = bearer.match(/^Bearer\s+(\S+)$/i);
  if (!match) return json({ ok: false, error: "Missing GitHub token" }, 401);

  const raw = await request.text();
  if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) {
    return json({ ok: false, error: "Request payload is too large" }, 413);
  }
  let body;
  try {
    body = JSON.parse(raw);
  } catch {
    return json({ ok: false, error: "Request body is not valid JSON" }, 400);
  }
  const repository = String(body?.repository || "");
  const sha = String(body?.sha || "").toLowerCase();
  if (!/^[A-Za-z0-9-]{1,39}\/[A-Za-z0-9_.-]{1,100}$/.test(repository)) {
    return json({ ok: false, error: "repository is invalid" }, 400);
  }
  if (!/^[a-f0-9]{40}$/.test(sha)) return json({ ok: false, error: "sha is invalid" }, 400);

  // The caller's own view of the repository: proves the token may push to it.
  const seen = await callerApi(match[1], `/repos/${repository}`);
  if (seen.status === 401) return json({ ok: false, error: "GitHub rejected the token" }, 401);
  if (seen.status !== 200) return json({ ok: false, error: "The token cannot see this repository" }, 403);
  if (seen.body?.permissions?.push !== true) {
    return json({ ok: false, error: "The token cannot push to this repository" }, 403);
  }
  if (!isOwned(seen.body)) {
    return json({
      ok: false,
      error: `Central web deploy serves only repositories owned by ${OWNER_LOGIN}`,
    }, 403);
  }
  // The user's role allows a push; now prove this token may write. Only 422 (the token reached
  // validation) counts; anything else, including an unexpected success, fails closed.
  const probe = await callerApi(match[1], `/repos/${repository}/git/refs`, "POST", {
    ref: WRITE_PROBE_REF,
    sha: WRITE_PROBE_SHA,
  });
  if (probe.status === 401) return json({ ok: false, error: "GitHub rejected the token" }, 401);
  if (probe.status !== 422) {
    return json({ ok: false, error: "The token cannot write to this repository (it needs Contents: write)" }, 403);
  }

  // The App's view: same repository, and the App can reach it to build it.
  const repo = await appApi(`/repos/${repository}`);
  if (!isOwned(repo) || String(repo.id) !== String(seen.body.id)) {
    return json({ ok: false, error: "Repository identity mismatch" }, 409);
  }
  // A commit that was never pushed has nothing to build.
  await appApi(`/repos/${repository}/commits/${sha}`);

  const project = pagesProjectName(repo.name, repo.id);
  await appApi(
    `/repos/${CENTRAL_REPOSITORY}/actions/workflows/${WEB_DEPLOY_WORKFLOW}/dispatches`,
    "POST",
    {
      ref: "main",
      inputs: {
        // Opaque on purpose: this central repository is public, and dispatch inputs and the run
        // name are world-readable. The workflow resolves the name from the ID and derives the
        // Pages project itself (same pagesProjectName() algorithm).
        target_repository_id: String(repo.id),
        target_sha: sha,
      },
    },
    true,
  );

  return json({
    ok: true,
    repository: repo.full_name,
    sha,
    status_context: WEB_DEPLOY_STATUS_CONTEXT,
    site_url: pagesSiteUrl(project),
  }, 202);
}

function isOwned(repo) {
  return String(repo?.owner?.id) === OWNER_ID &&
    String(repo?.owner?.login || "").toLowerCase() === OWNER_LOGIN.toLowerCase();
}

function json(value, status) {
  return new Response(JSON.stringify(value, null, 2), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}
