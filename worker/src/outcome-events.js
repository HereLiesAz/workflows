/** Signed lifecycle events and public status badges. No model invocation or external provider is involved. */
const CENTRAL = "HereLiesAz/workflows";
export const REPORTER = ".github/workflows/workflow-outcome-report.yml";
const STATES = new Map([
  ["success", "#397c37"], ["failure", "#b33b36"], ["cancelled", "#777777"],
  ["skipped", "#777777"], ["neutral", "#777777"], ["timed_out", "#b33b36"],
  ["action_required", "#a77716"], ["stale", "#777777"], ["startup_failure", "#b33b36"],
  ["unknown", "#777777"], ["unavailable", "#777777"],
]);
const positive = value => /^[1-9][0-9]{0,19}$/.test(String(value));
const repoName = value => /^HereLiesAz\/[A-Za-z0-9_.-]+$/i.test(String(value));
const same = (left, right) => String(left).toLowerCase() === String(right).toLowerCase();

function workflowPath(value) {
  const path = String(value || "").split("@", 1)[0];
  return /^\.github\/workflows\/[^/\\\x00-\x1f]+\.ya?ml$/.test(path) ? path : null;
}

async function readLedger(api, path) {
  try {
    const response = await api("/repos/" + CENTRAL + "/contents/" + path + "?ref=ci-status");
    if (response?.encoding !== "base64" || typeof response.content !== "string") {
      throw new Error("Invalid workflow outcome ledger response");
    }
    const bytes = Uint8Array.from(atob(response.content.replace(/\s/g, "")), c => c.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch (error) {
    if (/\(404\)/.test(String(error.message))) return null;
    throw error;
  }
}

/** The caller must have verified the webhook signature and immutable owner ID.
 *  Central runs require the API-returned run-ID binding written by the dispatcher.
 *  A direct central run without this binding must never be guessed from its title.
 */
export async function reportCompletedRun(event, api, consumers) {
  const repo = event?.repository;
  const run = event?.workflow_run;
  if (event?.action !== "completed" || run?.status !== "completed" ||
      !positive(run?.id) || !positive(run?.run_attempt) ||
      !repoName(repo?.full_name) || !positive(repo?.id) || repo.private !== false) return false;
  const path = workflowPath(run.path);
  if (!path) return false;
  let target = repo.full_name;
  let targetId = String(repo.id);
  if (same(repo.full_name, CENTRAL)) {
    if (path === REPORTER) return false; // Reporters must never report themselves.
    const binding = await readLedger(api, "outcomes/bindings/" + run.id + ".json");
    if (!binding || String(binding.central_run_id) !== String(run.id) ||
        workflowPath(binding.central_workflow) !== path ||
        !workflowPath(binding.workflow_path) || !positive(binding.repository_id) ||
        !repoName(binding.repository)) return false;
    target = binding.repository;
    targetId = String(binding.repository_id);
  }
  const registered = consumers[targetId];
  if (!registered || !same(registered.repository, target) || same(target, CENTRAL)) return false;
  await api("/repos/" + CENTRAL + "/actions/workflows/workflow-outcome-report.yml/dispatches", "POST", {
    ref: "main",
    inputs: {
      target_repository: registered.repository,
      target_repository_id: targetId,
      execution_repository: repo.full_name,
      run_id: String(run.id),
      run_attempt: String(run.run_attempt),
    },
  });
  return true;
}

function badge(state) {
  const message = STATES.has(state) ? state : "unknown";
  const width = 78 + Math.max(64, message.length * 7 + 16);
  const right = 78 + (width - 78) / 2;
  const xml = '<svg xmlns="http://www.w3.org/2000/svg" width="' + width +
    '" height="20" role="img" aria-label="outcome: ' + message + '">' +
    '<title>outcome: ' + message + '</title><rect width="' + width +
    '" height="20" rx="3" fill="#555"/><path fill="' + STATES.get(message) +
    '" d="M78 0h' + (width - 81) + 'a3 3 0 0 1 3 3v14a3 3 0 0 1 -3 3H78z"/>' +
    '<g fill="#fff" font-family="Verdana,sans-serif" font-size="11" text-anchor="middle">' +
    '<text x="39" y="14">outcome</text><text x="' + right + '" y="14">' + message + '</text></g></svg>';
  return new Response(xml, {headers: {
    "Content-Type": "image/svg+xml; charset=utf-8",
    "Cache-Control": "public, max-age=60",
    "X-Content-Type-Options": "nosniff",
  }});
}

/** Expose only a registered, currently public repository's small outcome record; never its logs. */
export async function outcomeBadge(url, id, api, consumers, hash, ownerId) {
  const path = workflowPath(url.searchParams.get("workflow"));
  const registered = consumers[id];
  if (!positive(id) || !path || !repoName(registered?.repository) || same(registered.repository, CENTRAL)) {
    return new Response("Not found", {status: 404});
  }
  const view = url.searchParams.get("view");
  let record;
  try {
    const repo = await api("/repos/" + registered.repository);
    if (String(repo?.id) !== id || repo?.private !== false ||
        String(repo?.owner?.id) !== String(ownerId) ||
        !same(repo?.full_name, registered.repository)) {
      return new Response("Not found", {status: 404});
    }
    const digest = await hash(path);
    record = await readLedger(api, "outcomes/latest/" + id + "/" + digest + ".json");
  } catch (error) {
    // Never make a failed lookup look like a successful workflow.
    if (view) return new Response("Outcome unavailable", {status: 503});
    return badge("unavailable");
  }
  let safe = null;
  if (record && String(record.repository_id) === id && same(record.repository, registered.repository) &&
      record.workflow_path === path && positive(record.run_id) && positive(record.attempt) &&
      STATES.has(record.conclusion) && (same(record.execution_repository, CENTRAL) ||
        same(record.execution_repository, registered.repository))) {
    const execution = same(record.execution_repository, CENTRAL) ? CENTRAL : registered.repository;
    safe = {
      repository: registered.repository, repository_id: id, workflow_path: path,
      conclusion: record.conclusion, execution_repository: execution,
      run_id: String(record.run_id), attempt: String(record.attempt),
      run_url: "https://github.com/" + execution + "/actions/runs/" + record.run_id + "/attempts/" + record.attempt,
    };
  }
  if (view === "run") return Response.redirect(safe?.run_url || "https://github.com/" + registered.repository + "/actions", 302);
  if (view === "json") return Response.json(safe || {conclusion: "unknown"}, {headers: {"Cache-Control": "no-store"}});
  if (view) return new Response("Not found", {status: 404});
  return badge(safe?.conclusion || "unknown");
}
