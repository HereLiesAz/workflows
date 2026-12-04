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
export const QUEUED_DESCRIPTION = "Queued for a central build.";

/**
 * The Cloudflare Pages project name for a repository that has none yet: lowercase letters, digits
 * and dashes, at most 58 characters. The repository ID, in base 36, is always the last dash
 * segment: it keeps two names that slug alike ("My.App", "my-app") apart and identifies the
 * repository's project after a rename (see pagesProjectFor).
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

/** Whether a Pages project name was derived for this repository ID (under any repository name). */
export function isPagesProjectOf(project, repositoryId) {
  const suffix = Number(String(repositoryId)).toString(36);
  return typeof project === "string" && project.length <= MAX_PAGES_PROJECT_CHARS &&
    new RegExp(`^ideaz(-[a-z0-9]+)*-${suffix}$`).test(project);
}

/**
 * The repository's Pages project. The name embeds the repository name, which can change, so an
 * existing project is found by its stable last segment (the repository ID) instead of re-derived:
 * a rename keeps its site URL. `known` lists existing project names, most recently deployed first;
 * the first one of this repository wins. Only a repository with none gets a freshly derived name.
 * Mirrored in .github/workflows/web-deploy.yml, which lists the account's Pages projects.
 */
export function pagesProjectFor(repositoryName, repositoryId, known = []) {
  const derived = pagesProjectName(repositoryName, repositoryId);
  return known.find((project) => isPagesProjectOf(project, repositoryId)) || derived;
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

  const project = pagesProjectFor(repo.name, repo.id, await deployedProjects(appApi, repo, sha));

  // Pending from the moment the request is accepted, not from when its run starts: web-deploy.yml
  // keeps one pending run per repository, so a later request can replace this one before it ever
  // starts (and the Worker's duplicate cancellation can stop a run that has). The run that
  // supersedes it then finds this pending status in the new commit's history and closes it as
  // superseded, so every accepted SHA ends with a terminal status.
  try {
    await appApi(`/repos/${repo.full_name}/statuses/${sha}`, "POST", {
      state: "pending",
      context: WEB_DEPLOY_STATUS_CONTEXT,
      description: QUEUED_DESCRIPTION,
      target_url: `https://github.com/${CENTRAL_REPOSITORY}/actions/workflows/${WEB_DEPLOY_WORKFLOW}`,
    });
  } catch (error) {
    // The run sets its own pending status when it starts; only supersession reporting is lost.
    console.error("Web deploy: could not set the queued status", error);
  }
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

// The Worker holds no Cloudflare credential, so it learns the existing project from GitHub: the
// sites of the latest successful web deploys in this commit's history, newest first. The workflow
// decides for itself from the Cloudflare account; this only makes site_url match it. A failed
// lookup costs only that: the derived name is returned, and the final status carries the real site.
const HISTORY_QUERY = `query($owner: String!, $name: String!, $oid: GitObjectID!, $context: String!) {
  repository(owner: $owner, name: $name) {
    object(oid: $oid) {
      ... on Commit {
        history(first: 50) { nodes { oid status { context(name: $context) { state targetUrl } } } }
      }
    }
  }
}`;

async function recentDeployStatuses(appApi, repo, sha) {
  const result = await appApi("/graphql", "POST", {
    query: HISTORY_QUERY,
    variables: { owner: repo.owner.login, name: repo.name, oid: sha, context: WEB_DEPLOY_STATUS_CONTEXT },
  });
  if (result?.errors?.length) throw new Error("GitHub GraphQL query failed");
  return (result?.data?.repository?.object?.history?.nodes || []).map((node) => ({
    sha: String(node?.oid || "").toLowerCase(),
    state: String(node?.status?.context?.state || "").toLowerCase(),
    targetUrl: String(node?.status?.context?.targetUrl || ""),
  }));
}

async function deployedProjects(appApi, repo, sha) {
  try {
    return (await recentDeployStatuses(appApi, repo, sha))
      .filter((node) => node.state === "success")
      .map((node) => /^https:\/\/([a-z0-9-]+)\.pages\.dev\/?$/.exec(node.targetUrl)?.[1])
      .filter(Boolean);
  } catch (error) {
    console.error("Web deploy: could not read earlier deploys; using the derived Pages project", error);
    return [];
  }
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
