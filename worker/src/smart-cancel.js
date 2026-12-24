import { isSecondary,bindingMatchesRun,eligibleWorkflow } from "./execution-pools.js";
/**
 * Cancel only older duplicates, using immediately issued GitHub force-cancel requests.
 * Missing timing, history, or reliable identity never authorizes killing running work.
 */
const PENDING = new Set(["queued", "pending", "waiting", "requested"]);
const CENTRAL = "hereliesaz/workflows";
const INTERNAL = new Set([
  ".github/workflows/cancel-runs.yml",
  ".github/workflows/ci-status-dashboard.yml",
  ".github/workflows/sync-all-repositories.yml",
  ".github/workflows/sync-registry-changes.yml",
  ".github/workflows/sync-repository.yml",
  ".github/workflows/validate-controller.yml",
  ".github/workflows/version-contract-sync.yml",
]);

// A change to one branch arrives as both `push` and `pull_request`; a newer run of either
// supersedes an older run of either, so they share one identity. The PR action (opened,
// synchronize) and base ref never split it. Fork heads stay separate through the head repository.
const CHANGE_EVENTS = new Set(["push", "pull_request", "pull_request_target"]);
const eventClass = event => CHANGE_EVENTS.has(event) ? "change" : event;

const PER_TARGET = new Set([
  ".github/workflows/sync-registry-changes.yml",
  ".github/workflows/sync-repository.yml",
]);

export function duplicateIdentity(repository, run, registered = []) {
  const id = Number(run?.workflow_id);
  if (!Number.isSafeInteger(id) || id <= 0 || !repository?.full_name ||
      !Number.isSafeInteger(Number(repository.id))) return null;
  if (String(repository.full_name).toLowerCase() !== CENTRAL) {
    // A run supersedes only an older run of the same workflow, for the same event, on the same
    // head ref (repository and branch). Without the ref, a pull request's run cancelled
    // every other branch's, and main's. No ref: no reliable identity, nothing is cancelled.
    const branch = String(run.head_branch || "");
    const event = String(run.event || "");
    const head = String(run.head_repository?.full_name || repository.full_name).toLowerCase();
    if (!branch || !event) return null;
    // A manual dispatch carries inputs (prod versus staging, a target, a tag) that the run object
    // does not expose, so two dispatches on one branch are not provably duplicates: cancelling the
    // older would lose a deploy to a different target. No reliable identity, nothing is cancelled.
    if (event === "workflow_dispatch") return null;
    return `${repository.id}:${id}:${eventClass(event)}:${head}:${branch}`;
  }
  const path = String(run.path || "");
  // The gateway carries distinct events. Dropping a queued event loses its dispatch.
  if (path.endsWith("/gateway.yml")) return null;
  // A sync's run-name names its target: syncs of different repositories are not duplicates.
  if (PER_TARGET.has(path)) {
    const title = String(run.display_title || "").trim();
    return title ? `${repository.id}:${id}:${title}` : null;
  }
  if (INTERNAL.has(path)) {
    // A pull request's validation answers for its own branch only: keyed by workflow alone, a
    // newer PR run on one branch cancelled every other branch's (and re-runs of them).
    if (String(run.event || "") !== "pull_request") return `${repository.id}:${id}`;
    const branch = String(run.head_branch || "");
    const head = String(run.head_repository?.full_name || repository.full_name).toLowerCase();
    return branch ? `${repository.id}:${id}:pull_request:${head}:${branch}` : null;
  }

  const title = String(run.display_title || "").trim();
  const web = /^Web Deploy · repository ([0-9]+)$/.exec(title);
  if (web) return `${web[1]}:${id}:web-deploy`;

  const parts = /^([A-Za-z0-9_.-]+) · (.+)$/.exec(title);
  if (!parts) return null;
  const match = registered.find((entry) =>
    String(entry?.repository || "").toLowerCase() ===
      `hereliesaz/${parts[1].toLowerCase()}`);
  if (!match) return null;
  const action = parts[2].replace(/ · [0-9a-f]{7,40}$/i, "").trim().toLowerCase();
  return action ? `${match.id}:${id}:${action}` : null;
}

/**
 * For central executions, use the immutable origin binding, never a shared
 * executor's decorative title. Multiple workflows of one repo can share the
 * same executor and display name (e.g. connector/relay deployment).
 */
export async function boundCentralIdentity(repository, run, registered, readBinding) {
  const path = String(run?.path || "").split("@", 1)[0];
  if (INTERNAL.has(path) || path === ".github/workflows/web-deploy.yml") {
    if(isSecondary(repository.full_name))return null;
    return duplicateIdentity(repository, { ...run, path }, registered);
  }
  if (path === ".github/workflows/gateway.yml" || path === ".github/workflows/remote-run-result.yml") return null;
  if (!Number.isSafeInteger(Number(run?.id)) || Number(run.id) <= 0) return null;
  const binding = await readBinding(String(run.id));
  if (!binding || !bindingMatchesRun(binding,repository.full_name,run) || String(binding.central_run_id) !== String(run.id) || binding.central_workflow !== path ||
      !registered.some(entry => String(entry.id) === String(binding.repository_id) &&
        String(entry.repository).toLowerCase() === String(binding.repository).toLowerCase())) return null;
  // A run's manual inputs, unique issue/release events, or unknown legacy event
  // cannot be proven superseded by another run on the same ref.
  if (!["push", "pull_request", "pull_request_target"].includes(binding.target_event_name) ||
      !binding.cancellation_ref || !binding.workflow_path) return null;
  // push and pull_request share a branch ref, so both collapse into one "change" identity;
  // action and base ref only distinguish events that are not branch changes.
  // Global action-level arbitration: the source workflow path is the action identity.
  // Repository, commit, branch, event, and executor pool deliberately do not partition it.
  // Every repository using the central system competes for one slot per action.
  return JSON.stringify(["global-action", binding.workflow_path]);
}

export function historicalAverageMs(runs) {
  const durations = [];
  for (const run of runs) {
    if (run.status !== "completed" || run.conclusion !== "success") continue;
    const start = Date.parse(run.run_started_at || "");
    const end = Date.parse(run.updated_at || "");
    const ms = end - start;
    if (!Number.isFinite(ms) || ms <= 0 || ms > 24 * 3600_000) continue;
    durations.push(ms);
    if (durations.length === 5) break;
  }
  if (durations.length < 3) return null;
  return durations.reduce((sum, ms) => sum + ms, 0) / durations.length;
}

/** api(path, method?, body?, allowEmpty?) is the verified GitHub App API. */
export async function cancelOlderDuplicates(repository, current, api, registered, now = Date.now(),
    identityFor = run => duplicateIdentity(repository, run, registered), refresh = false, additionalRepositories=[]) {
  const currentId = Number(current?.id);
  const identity = await identityFor(current,repository);
  if (!identity || !Number.isSafeInteger(currentId) || currentId <= 0) {
    return { cancelled: [], skipped: "unidentified" };
  }
  const sameRepo=(a,b)=>String(a.full_name).toLowerCase()===String(b.full_name).toLowerCase();
  const baseOf=repo=>`/repos/${repo.full_name}/actions`;
  const seen=new Map();
  // Repository-scoped workflow IDs cannot be compared across pools; use the
  // exact canonical workflow filename for the other account.
  const path=String(current.path||"").split("@",1)[0];
  const filename=path.split("/").at(-1);
  const add=(repo,runs)=>{
    for(const run of runs||[])seen.set(repo.full_name+":"+run.id,{run,repo});
  };
  for(const repo of [repository,...additionalRepositories]){
    const workflow=sameRepo(repo,repository)?current.workflow_id:encodeURIComponent(filename);
    const runs=baseOf(repo)+"/workflows/"+workflow+"/runs";
    try{
      const history=await api(runs+"?per_page=100");
      if(!Array.isArray(history?.workflow_runs))throw Error("History unavailable");
      add(repo,history.workflow_runs);
    }catch(error){
      if(sameRepo(repo,repository))return {cancelled:[],skipped:"history-unavailable"};
      continue;
    }
    for(const status of ["queued","in_progress","pending","waiting","requested"]){
      try{
        for(let number=1;number<=10;number++){
          const page=await api(`${runs}?status=${status}&per_page=100${number===1?"":"&page="+number}`);
          add(repo,page?.workflow_runs);
          if((page?.workflow_runs||[]).length<100)break;
        }
      }catch{ /* a missing page narrows candidates, never widens them */ }
    }
  }
  const strictlyOlder=({run,repo})=>{
    if(!Number.isSafeInteger(Number(run.id)))return false;
    if(sameRepo(repo,repository))return Number(run.id)<currentId;
    const before=Date.parse(run.created_at),after=Date.parse(current.created_at);
    return Number.isFinite(before)&&Number.isFinite(after)&&before<after;
  };
  const chronological=(a,b)=>{
    const delta=Date.parse(b.run.created_at)-Date.parse(a.run.created_at);
    return Number.isFinite(delta)&&delta!==0?delta:sameRepo(a.repo,b.repo)?Number(b.run.id)-Number(a.run.id):0;
  };
  const older=[];
  const newest=[...seen.values()].sort(chronological);
  const live=newest.filter(({run})=>PENDING.has(run.status)||run.status==="in_progress");
  const successful=newest.filter(({run})=>run.status==="completed"&&run.conclusion==="success");
  let samples = 0;
  for (const item of [...live, ...successful]) {
    const {run,repo}=item;
    if (!strictlyOlder(item) ||
        (!PENDING.has(run.status) && run.status !== "in_progress" &&
         !(run.status === "completed" && run.conclusion === "success"))) continue;
    try {
      if (run.status === "completed" && samples >= 5) continue;
      if (await identityFor(run,repo) === identity) {
        older.push(item);
        if (run.status === "completed") {
          const ms = Date.parse(run.updated_at || "") - Date.parse(run.run_started_at || "");
          if (Number.isFinite(ms) && ms > 0 && ms <= 24 * 3600_000) samples++;
        }
      }
    } catch {
      // A missing or rate-limited individual binding cannot authorize cancellation,
      // but should not prevent evaluating the other known candidates.
    }
  }
  older.sort(chronological);
  const average = historicalAverageMs(older.map(item=>item.run));
  const cancelled = [];
  const failures = [];
  const reasonFor = run => {
    if (PENDING.has(run.status)) return "pending";
    const instant = typeof now === "function" ? now() : now;
    if (run.status === "in_progress" && average !== null && Number.isFinite(instant)) {
      const started = Date.parse(run.run_started_at || "");
      const elapsed = instant - started;
      if (Number.isFinite(started) && elapsed >= 0 && elapsed * 2 < average) return "under-halfway";
    }
    return null;
  };
  for (const {run,repo} of older) {
    const base=baseOf(repo);
    let reason = reasonFor(run);
    if (!reason) continue;
    if (refresh) {
      try {
        const fresh = await api(`${base}/runs/${run.id}`);
        if (Number(fresh?.id) !== Number(run.id)||!strictlyOlder({run:fresh,repo})||await identityFor(fresh,repo)!==identity) continue;
        reason = reasonFor(fresh);
      } catch { continue; }
      if (!reason) continue;
    }
    try {
      // Do not try the slow /cancel path first, and never sleep before this call.
      await api(`${base}/runs/${run.id}/force-cancel`, "POST", undefined, true);
      cancelled.push({ id: Number(run.id), reason });
    } catch (error) {
      // A cancellation failure must never prevent processing the incoming event.
      failures.push({ id: Number(run.id), reason: String(error?.message || error) });
    }
  }
  return { cancelled, failures, average_ms: average };
}
