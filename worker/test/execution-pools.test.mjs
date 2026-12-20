import assert from "node:assert/strict";
import test from "node:test";
import {chooseExecutor,secondaryEligible,PRIMARY_POOL,SECONDARY_POOL,archiveDirectory,runKey,bindingMatchesPool,verifiedSecondary} from "../src/execution-pools.js";
const fork={id:1504479950,full_name:"Azcamehere/workflows",owner:{id:178749432,login:"Azcamehere"},private:false,default_branch:"main"};
const sha="a".repeat(40), workflowBlob="c".repeat(40), url="https://workflows.hereliesaz.workers.dev/executor-webhook";
const action={endpoint:"/repos/HereLiesAz/workflows/actions/workflows/codeql-scan.yml/dispatches",
  body:{ref:"main",inputs:{purpose_profile_json:'{"kind":"python"}'}},
  binding:{central_workflow:".github/workflows/codeql-scan.yml",workflow_path:".github/workflows/ci.yml",target_event_name:"push",cancellation_ref:"refs/heads/main"},guard:{".github/workflows/codeql-scan.yml":workflowBlob}};
const options={enabled:true,webhookUrl:url};
function api({forkSha=sha,primaryCount=4,secondaryCount=0,repo=fork,hook=true,state="active",blob=workflowBlob}={}){
  return async path=>{
    if(path==="/repos/Azcamehere/workflows")return repo;
    if(path.includes("/contents/.github/workflows/codeql-scan.yml?ref="))return {type:"file",sha:blob};
    if(path.endsWith("/git/ref/heads/main"))return {object:{sha:path.includes("Azcamehere")?forkSha:sha}};
    if(path.endsWith("/actions/workflows/codeql-scan.yml"))return {state,path:".github/workflows/codeql-scan.yml"};
    if(path.endsWith("/actions/workflows?per_page=100"))return {total_count:1,workflows:[{state:"active",path:".github/workflows/codeql-scan.yml"}]};
    if(path.endsWith("/hooks?per_page=100"))return hook?[{active:true,config:{url},events:["workflow_run","workflow_job"]}]:[];
    if(path.includes("/actions/runs?"))return {total_count:path.includes("Azcamehere")?secondaryCount:primaryCount};
    assert.fail(path);
  };
}
test("eligible CI dispatch chooses a verified idle secondary and persists destination account",async()=>{
  const chosen=await chooseExecutor(action,api(),options);
  assert.equal(chosen.endpoint,"/repos/Azcamehere/workflows/actions/workflows/codeql-scan.yml/dispatches");
  assert.equal(chosen.binding.execution_repository,"Azcamehere/workflows");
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
test("release, missing guard, manual and ordinary target CI never enter secondary",()=>{
  for(const changed of [
    {...action,guard:null},
    {...action,binding:{...action.binding,central_workflow:".github/workflows/android-play-release.yml"}},
    {...action,binding:{...action.binding,central_workflow:".github/workflows/ci-validation.yml"}},
    {...action,binding:{...action.binding,target_event_name:"workflow_dispatch"}},
  ])assert.equal(secondaryEligible(changed),false);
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
