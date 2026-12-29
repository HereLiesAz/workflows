import assert from "node:assert/strict";
import test from "node:test";
import {placeAction,HOLD,chooseExecutor,secondaryEligible,eligibleWorkflow,CONTROLLER_ONLY,verifyExecutor,PRIMARY_POOL,SECONDARY_POOL,archiveDirectory,runKey,bindingMatchesPool,verifiedSecondary} from "../src/execution-pools.js";
const fork={id:1504479950,full_name:"Azcamehere/workflows-overflow",owner:{id:178749432,login:"Azcamehere"},private:false,default_branch:"main"};
const sha="a".repeat(40), workflowBlob="c".repeat(40), url="https://workflows.hereliesaz.workers.dev/executor-webhook";
const action={endpoint:"/repos/HereLiesAz/workflows/actions/workflows/codeql-scan.yml/dispatches",
  body:{ref:"main",inputs:{purpose_profile_json:'{"kind":"python"}'}},
  binding:{central_workflow:".github/workflows/codeql-scan.yml",workflow_path:".github/workflows/ci.yml",target_event_name:"push",cancellation_ref:"refs/heads/main"},guard:{".github/workflows/codeql-scan.yml":workflowBlob}};
const options={enabled:true,webhookUrl:url};
function api({forkSha=sha,primaryCount=4,secondaryCount=0,repo=fork,hook=true,state="active",blob=workflowBlob}={}){
  return async path=>{
    if(path==="/repos/Azcamehere/workflows-overflow")return repo;
    if(path.includes("/contents/.github/workflows/codeql-scan.yml?ref="))return {type:"file",sha:blob};
    if(path.endsWith("/git/ref/heads/main"))return {object:{sha:path.includes("Azcamehere")?forkSha:sha}};
    if(path.endsWith("/actions/workflows/codeql-scan.yml"))return {state,path:".github/workflows/codeql-scan.yml"};
    if(path.endsWith("/hooks?per_page=100"))return hook?[{active:true,config:{url},events:["workflow_run","workflow_job"]}]:[];
    if(path.includes("/actions/runs?"))return {total_count:path.includes("Azcamehere")?secondaryCount:primaryCount};
    assert.fail(path);
  };
}
test("eligible CI dispatch chooses a verified idle secondary and persists destination account",async()=>{
  const chosen=await chooseExecutor(action,api(),options);
  assert.equal(chosen.endpoint,"/repos/Azcamehere/workflows-overflow/actions/workflows/codeql-scan.yml/dispatches");
  assert.equal(chosen.binding.execution_repository,"Azcamehere/workflows-overflow");
  assert.equal(chosen.executor_sha,sha);
  assert.equal(chosen.binding.executor_sha,sha);
  assert.equal(action.binding.execution_repository,undefined);
});
test("fork drift, missing hooks, disabled workflow, unauthorized owner or lack of pressure retain primary",async()=>{
  for(const opt of [{blob:"b".repeat(40)},{hook:false},{state:"disabled_fork"},
    {repo:{...fork,owner:{id:1}}},{secondaryCount:5},{primaryCount:0}]){
    assert.deepEqual(await chooseExecutor(action,api(opt),options),action);
  }
  assert.deepEqual(await chooseExecutor(action,async()=>{throw Error("no access");},options),action);
  assert.deepEqual(await chooseExecutor(action,async()=>assert.fail("not opted in"),{enabled:false}),action);
});
test("missing guard, controller operations, unknown paths and manual events never enter secondary",()=>{
  const forPath=path=>({...action,binding:{...action.binding,central_workflow:path},guard:{[path]:workflowBlob}});
  for(const changed of [
    {...action,guard:null},
    {...action,guard:{".github/workflows/other.yml":workflowBlob}},
    forPath(".github/workflows/gateway.yml"),
    forPath(".github/workflows/ci-validation.yml"),
    forPath(".github/workflows/validate-controller.yml"),
    forPath(".github/workflows/version-contract-sync.yml"),
    forPath(".github/workflows/kaggle-session-diagnostics.yml"),
    forPath(".github/workflows/../escape.yml"),
    forPath("scripts/evil.yml"),
    {...action,binding:{...action.binding,target_event_name:"workflow_dispatch"}},
  ])assert.equal(secondaryEligible(changed),false);
  for(const path of CONTROLLER_ONLY)assert.equal(eligibleWorkflow(path),false);
});
test("releases and deploys are eligible and dispatch their own workflow on the fork",async()=>{
  for(const name of ["android-play-release","android-github-release","web-deploy","aive-live-runtime-verification"]){
    const path=".github/workflows/"+name+".yml";
    const rel={...action,endpoint:"/repos/HereLiesAz/workflows/actions/workflows/"+name+".yml/dispatches",
      binding:{...action.binding,central_workflow:path},guard:{[path]:workflowBlob}};
    assert.equal(secondaryEligible(rel),true);
    const seen=[];
    const base=api();
    const chosen=await chooseExecutor(rel,async p=>{
      seen.push(p);
      if(p.endsWith("/actions/workflows/"+name+".yml"))return {state:"active",path};
      if(p.includes("/contents/"+path+"?ref="))return {type:"file",sha:workflowBlob};
      return base(p);
    },options);
    assert.equal(chosen.endpoint,"/repos/Azcamehere/workflows-overflow/actions/workflows/"+name+".yml/dispatches");
    assert.equal(chosen.binding.execution_repository,"Azcamehere/workflows-overflow");
    assert.ok(seen.every(p=>!p.includes("codeql")));
    assert.equal(await verifyExecutor(chosen,async p=>{
      if(p.endsWith("/actions/workflows/"+name+".yml"))return {state:"active",path};
      if(p.includes("/contents/"+path+"?ref="))return {type:"file",sha:workflowBlob};
      return base(p);
    }),true);
    // fallback restores the same workflow filename on the primary
    const back=await chooseExecutor(chosen,async()=>{throw Error("down");},options);
    assert.equal(back.endpoint,rel.endpoint);
    assert.equal(back.binding.execution_repository,undefined);
  }
});
test("an unrelated active fork workflow no longer blocks selection; a drifted blob still does",async()=>{
  assert.equal((await chooseExecutor(action,api(),options)).binding.execution_repository,"Azcamehere/workflows-overflow");
  assert.deepEqual(await chooseExecutor(action,api({blob:"d".repeat(40)}),options),action);
});
test("registry-only primary commits do not invalidate the identical reviewed workflow",async()=>{
  const forkSha="b".repeat(40);
  const selected=await chooseExecutor(action,api({forkSha}),options);
  assert.equal(selected.binding.executor_sha,forkSha);
});
test("retry of a previously selected secondary falls back safely before another POST",async()=>{
  const chosen=await chooseExecutor(action,api(),options);
  assert.deepEqual(await chooseExecutor(chosen,api({hook:false}),options),action);
});
test("run binding, archive and dedup keys are qualified across accounts; legacy primary remains readable",()=>{
  assert.equal(runKey(PRIMARY_POOL.repository,"7"),"7");
  assert.equal(runKey(SECONDARY_POOL.repository,"7"),"1504479950-7");
  assert.equal(archiveDirectory(SECONDARY_POOL.repository,"7","2"),"runs/1504479950/7/2");
  assert.equal(archiveDirectory(PRIMARY_POOL.repository,"7","2"),"runs/7/2");
  assert.equal(bindingMatchesPool({},PRIMARY_POOL.repository),true);
  assert.equal(bindingMatchesPool({},SECONDARY_POOL.repository),false);
  assert.equal(verifiedSecondary({...fork,id:9}),false);
});

// ---- capacity gate (placeAction): hold in the Worker unless a pool can start the run now
function load({primary=[0,0],secondary=[0,0],...rest}={}){
  const calls=[],inner=api(rest);
  const f=async path=>{
    const m=/\/repos\/(.+?)\/actions\/runs\?status=(\w+)/.exec(path);
    if(m){calls.push(path);const [running,pending]=m[1].startsWith("Azcamehere")?secondary:primary;
      return {total_count:m[2]==="in_progress"?running:m[2]==="queued"?pending:0};}
    return inner(path);
  };
  f.calls=calls;return f;
}
const gate={enabled:true,webhookUrl:url,slots:{primary:20,secondary:20},now:()=>0};
test("gate: nothing pending and a free slot stays on the primary and never inspects the fork",async()=>{
  const f=load({primary:[5,0]});
  const placed=await placeAction(action,f,gate);
  assert.equal(placed.binding.execution_repository,undefined);
  assert.ok(f.calls.every(p=>p.includes("HereLiesAz")));
});
test("gate: a primary backlog with an idle fork moves the run to the fork",async()=>{
  const placed=await placeAction(action,load({primary:[20,30],secondary:[0,0]}),gate);
  assert.equal(placed.binding.execution_repository,"Azcamehere/workflows-overflow");
});
test("gate: pending ahead of a free slot only moves when the fork is lighter",async()=>{
  assert.equal((await placeAction(action,load({primary:[5,5],secondary:[0,0]}),gate)).binding.execution_repository,"Azcamehere/workflows-overflow");
  assert.equal((await placeAction(action,load({primary:[5,5],secondary:[12,0]}),gate)).binding.execution_repository,undefined);
});
test("gate: both pools full holds; a full fork does not help so the primary keeps a free slot",async()=>{
  assert.equal(await placeAction(action,load({primary:[20,5],secondary:[20,0]}),gate),HOLD);
  assert.equal((await placeAction(action,load({primary:[5,5],secondary:[20,0]}),gate)).binding.execution_repository,undefined);
});
test("gate: disabled secondary or unverified fork holds only when the primary is full",async()=>{
  assert.equal(await placeAction(action,load({primary:[20,5]}),{...gate,enabled:false}),HOLD);
  assert.equal((await placeAction(action,load({primary:[5,5]}),{...gate,enabled:false})).binding.execution_repository,undefined);
  assert.equal(await placeAction(action,load({primary:[20,5],blob:"b".repeat(40)}),gate),HOLD);
});
test("gate: controller, fallback and unbound dispatches pass through; errors fail open",async()=>{
  const passthrough=async()=>assert.fail("must not inspect load");
  const unbound={...action,binding:null};
  assert.equal(await placeAction(unbound,passthrough,gate),unbound);
  const fallback={...action,fallback:true};
  assert.equal(await placeAction(fallback,passthrough,gate),fallback);
  assert.equal(await placeAction(action,async()=>{throw Error("down");},gate),action);
});
test("gate: runs GitHub left queued past its 24 hour limit do not fill the pool",async()=>{
  const now=Date.parse("2026-12-29T12:00:00Z"),calls=[];
  // Ten dead runs: listed as queued unless the query asks only for recent ones.
  const f=async path=>{
    if(!path.includes("/actions/runs?"))assert.fail(path);
    calls.push(path);
    return {total_count:path.includes("status=queued")&&!path.includes("created=")?10:0};
  };
  const placed=await placeAction(action,f,{...gate,slots:{primary:10,secondary:20},now:()=>now});
  assert.notEqual(placed,HOLD);
  assert.equal(placed.binding.execution_repository,undefined);
  const cutoff="&created="+encodeURIComponent(">=2026-12-28T12:00:00Z");
  for(const path of calls)assert.equal(path.endsWith(cutoff),!path.includes("status=in_progress"),path);
});
test("executor choice ignores dead queued runs on the primary",async()=>{
  const inner=api({primaryCount:0,secondaryCount:0});
  const f=async path=>path.includes("HereLiesAz/workflows/actions/runs?status=queued")&&!path.includes("created=")
    ?{total_count:10}:inner(path);
  assert.equal((await chooseExecutor(action,f,options)).binding.execution_repository,undefined);
});
