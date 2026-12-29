/** The only trusted secondary executor. It is never an origin/registry owner. */
export const PRIMARY_POOL = Object.freeze({repository:"HereLiesAz/workflows", repositoryId:"1368738170", ownerId:"103241502", owner:"HereLiesAz"});
export const SECONDARY_POOL = Object.freeze({repository:"Azcamehere/workflows-overflow", repositoryId:"1504479950", ownerId:"178749432", owner:"Azcamehere"});
const EQUAL = (a,b) => String(a||"").toLowerCase() === String(b||"").toLowerCase();
export function poolForName(repository) {
  return [PRIMARY_POOL,SECONDARY_POOL].find(pool=>EQUAL(pool.repository,repository)) || null;
}
export function isSecondary(repository) { return poolForName(repository) === SECONDARY_POOL; }
export function verifiedSecondary(repo) {
  return isSecondary(repo?.full_name) && String(repo.id)===SECONDARY_POOL.repositoryId &&
    String(repo.owner?.id)===SECONDARY_POOL.ownerId && EQUAL(repo.owner?.login||SECONDARY_POOL.owner,SECONDARY_POOL.owner) &&
    repo.private===false;
}
/** Keep existing primary bindings and archives readable; scope foreign run IDs to their repository. */
export function runKey(executionRepository,runId) {
  return isSecondary(executionRepository) ? SECONDARY_POOL.repositoryId+"-"+runId : String(runId);
}
export function archiveDirectory(executionRepository,runId,attempt) {
  return "runs/"+(isSecondary(executionRepository)?SECONDARY_POOL.repositoryId+"/":"")+runId+"/"+attempt;
}
export function bindingMatchesPool(binding, repository) {
  // Historic primary bindings lack execution_repository. They can never identify a secondary run.
  return EQUAL(binding?.execution_repository || PRIMARY_POOL.repository,repository);
}
// Any registered central target workflow may run on the secondary pool. Controller
// operations authenticate to the Worker with primary-only OIDC, so they stay primary.
export const CONTROLLER_ONLY=new Set(["gateway","sync-all-repositories","sync-registry-changes","sync-repository",
  "validate-controller","ci-validation","remote-run-result","cancel-runs","ci-status-dashboard","clear-cache",
  "workflow-hygiene-audit","cloudflare-worker-deploy","version-contract-sync","kaggle-session-diagnostics"].map(name=>".github/workflows/"+name+".yml"));
const WORKFLOW_PATH=/^\.github\/workflows\/[^/\\\x00-\x1f]+\.ya?ml$/;
export const eligibleWorkflow=path=>typeof path==="string"&&WORKFLOW_PATH.test(path)&&!CONTROLLER_ONLY.has(path);
const fileName=path=>String(path).split("/").at(-1);
export function secondaryEligible(action) {
  const b=action?.binding, path=b?.central_workflow;
  return !!(b&&eligibleWorkflow(path)&&/^[0-9a-f]{40}$/.test(action.guard?.[path]||"")&&
    ["push","pull_request","pull_request_target"].includes(b.target_event_name)&&b.cancellation_ref);
}
export function bindingMatchesRun(binding,repository,run){
  if(!bindingMatchesPool(binding,repository))return false;
  if(!isSecondary(repository))return true;
  return eligibleWorkflow(binding.central_workflow)&&/^[0-9a-f]{40}$/.test(binding.executor_sha||"")&&
    run?.head_sha===binding.executor_sha&&run?.head_branch==="main"&&run?.event==="workflow_dispatch";
}
/**
 * Count query for one run status. GitHub drops a job queued for 24 hours, but can keep listing its
 * run as queued forever and refuse to cancel it. Such a run never starts, so waiting runs are
 * counted only while younger than that limit; running ones are always counted.
 */
const QUEUE_LIFETIME_MS=24*60*60*1000;
const runCountPath=(pool,status,now)=>"/repos/"+pool.repository+"/actions/runs?status="+status+"&per_page=1"+
  (status==="in_progress"?"":"&created="+encodeURIComponent(">="+new Date(now-QUEUE_LIFETIME_MS).toISOString().slice(0,19)+"Z"));
const activeCount = async (api, pool) => {
  const responses=await Promise.all(["queued","in_progress","pending","waiting","requested"].map(status=>
    api(runCountPath(pool,status,Date.now()))));
  if(responses.some(r=>!Number.isSafeInteger(r?.total_count)||r.total_count<0))throw Error("Invalid executor pressure");
  return responses.reduce((sum,r)=>sum+r.total_count,0);
};
/**
 * Read queue pressure at dispatch time (not a runner or polling loop). On any uncertainty
 * leave the original intent untouched. Final validation still runs immediately before POST.
 */
function resetToPrimary(action){
  if(!isSecondary(action?.binding?.execution_repository))return action;
  const {execution_repository,executor_sha:bindingSha,...binding}=action.binding;
  const {executor_sha,...rest}=action;
  return {...rest,binding,endpoint:"/repos/"+PRIMARY_POOL.repository+"/actions/workflows/"+fileName(binding.central_workflow)+"/dispatches"};
}
export async function chooseExecutor(action,api,{enabled=false,webhookUrl=null,skipPressure=false}={}) {
  action=resetToPrimary(action);
  if(!enabled||!secondaryEligible(action))return action;
  try {
    const path=action.binding.central_workflow, filename=fileName(path);
    const root="/repos/"+SECONDARY_POOL.repository;
    const repo=await api(root);
    if(!verifiedSecondary(repo)||repo.default_branch!=="main")return action;
    const [fork,workflow,hooks]=await Promise.all([
      api(root+"/git/ref/heads/main"),
      api(root+"/actions/workflows/"+filename),
      api(root+"/hooks?per_page=100"),
    ]);
    const sha=fork?.object?.sha;
    if(!/^[0-9a-f]{40}$/.test(sha)||
       workflow?.state!=="active"||workflow.path!==path||
       !Array.isArray(hooks)||!hooks.some(h=>h.active===true&&h.config?.url===webhookUrl&&
          ["workflow_run","workflow_job"].every(event=>h.events?.includes(event)||h.events?.includes("*"))))return action;
    if(!skipPressure){
      const [a,b]=await Promise.all([activeCount(api,PRIMARY_POOL),activeCount(api,SECONDARY_POOL)]);
      if(b>=a)return action;
    }
    const selected={...action,endpoint:root+"/actions/workflows/"+filename+"/dispatches",
      binding:{...action.binding,execution_repository:SECONDARY_POOL.repository,executor_sha:sha},executor_sha:sha};
    return await verifyExecutor(selected,api)?selected:action;
  } catch {return action;}
}
/** Match the reviewed, self-contained workflow blob at the bound fork commit.
 * Registry-only primary commits need not invalidate the executor; the primary guard is checked separately. */
export async function verifyExecutor(action,api) {
  if(!isSecondary(action?.binding?.execution_repository))return true;
  const path=action.binding.central_workflow;
  if(!secondaryEligible(action)||!action.executor_sha||
     action.endpoint!=="/repos/"+SECONDARY_POOL.repository+"/actions/workflows/"+fileName(path)+"/dispatches"||
     action.body?.ref!=="main")return false;
  const [fork,repo,workflow,blob]=await Promise.all([
    api("/repos/"+SECONDARY_POOL.repository+"/git/ref/heads/main"),
    api("/repos/"+SECONDARY_POOL.repository),
    api("/repos/"+SECONDARY_POOL.repository+"/actions/workflows/"+fileName(path)),
    api("/repos/"+SECONDARY_POOL.repository+"/contents/"+path+"?ref="+action.executor_sha),
  ]);
  return verifiedSecondary(repo)&&repo.default_branch==="main"&&workflow?.state==="active"&&workflow.path===path&&
    fork?.object?.sha===action.executor_sha&&blob?.sha===action.guard[path]&&blob.type==="file";
}

/** Returned by placeAction when no pool has a free slot: the intent stays in the Worker's queue. */
export const HOLD=Symbol.for("workflows.hold");
const loadCache=new WeakMap(); // per api client, so tests and isolates never share counts
async function poolLoad(api,pool,now=Date.now){
  const cache=loadCache.get(api)||new Map();
  loadCache.set(api,cache);
  const hit=cache.get(pool.repository);
  if(hit&&now()-hit.at<10_000)return hit.load;
  const count=async status=>{
    const r=await api(runCountPath(pool,status,now()));
    if(!Number.isSafeInteger(r?.total_count)||r.total_count<0)throw Error("Invalid executor load");
    return r.total_count;
  };
  const [running,...waiting]=await Promise.all(["in_progress","queued","pending","waiting","requested"].map(count));
  const load={running,pending:waiting.reduce((a,b)=>a+b,0)};
  cache.set(pool.repository,{at:now(),load});
  return load;
}
/**
 * Release a bound target dispatch only to a pool that can start it now, so work waits in the
 * Worker (with its full inputs) instead of in GitHub's queue. A run starts at once only when
 * running + pending < slots: pending runs ahead of it take the open slots first. Returns the
 * action to POST (possibly redirected to the secondary), or HOLD. Any uncertainty fails open to
 * the unchanged action, and controller or fallback dispatches are never held.
 */
export async function placeAction(action,api,{enabled=false,webhookUrl=null,slots={},now=Date.now}={}) {
  if(!action?.binding||action.fallback)return action;
  try{
    const size={[PRIMARY_POOL.repository]:Number(slots.primary)||20,[SECONDARY_POOL.repository]:Number(slots.secondary)||20};
    const primary=resetToPrimary(action);
    const first=await poolLoad(api,PRIMARY_POOL,now), firstUsed=first.running+first.pending;
    const firstFree=size[PRIMARY_POOL.repository]-firstUsed;
    // Nothing queued ahead and a slot free: the run starts at once where it is. Moving it would not help.
    if(firstFree>0&&first.pending===0)return primary;
    if(!enabled)return firstFree>0?primary:HOLD;
    const secondary=await chooseExecutor(primary,api,{enabled,webhookUrl,skipPressure:true});
    if(!isSecondary(secondary?.binding?.execution_repository))return firstFree>0?primary:HOLD;
    const second=await poolLoad(api,SECONDARY_POOL,now), secondUsed=second.running+second.pending;
    const secondFree=size[SECONDARY_POOL.repository]-secondUsed;
    if(secondFree<=0)return firstFree>0?primary:HOLD;
    if(firstFree<=0)return secondary;
    // Both can start it; move only to the pool with the lighter load per slot.
    return secondUsed/size[SECONDARY_POOL.repository]<firstUsed/size[PRIMARY_POOL.repository]?secondary:primary;
  }catch{return action;}
}
