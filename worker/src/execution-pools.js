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
const activeCount = async (api, pool) => {
  const base="/repos/"+pool.repository+"/actions/runs?";
  const responses=await Promise.all(["queued","in_progress","pending","waiting","requested"].map(status=>
    api(base+"status="+status+"&per_page=1")));
  if(responses.some(r=>!Number.isSafeInteger(r?.total_count)||r.total_count<0))throw Error("Invalid executor pressure");
  return responses.reduce((sum,r)=>sum+r.total_count,0);
};
/**
 * Read queue pressure at dispatch time (not a runner or polling loop). On any uncertainty
 * leave the original intent untouched. Final validation still runs immediately before POST.
 */
export async function chooseExecutor(action,api,{enabled=false,webhookUrl=null}={}) {
  if(isSecondary(action?.binding?.execution_repository)){
    const {execution_repository,executor_sha:bindingSha,...binding}=action.binding;
    const {executor_sha,...rest}=action;
    action={...rest,binding,endpoint:"/repos/"+PRIMARY_POOL.repository+"/actions/workflows/"+fileName(binding.central_workflow)+"/dispatches"};
  }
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
    const [a,b]=await Promise.all([activeCount(api,PRIMARY_POOL),activeCount(api,SECONDARY_POOL)]);
    if(b>=a)return action;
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
