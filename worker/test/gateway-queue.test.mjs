import assert from "node:assert/strict";
import test from "node:test";
import { GatewayQueue } from "../src/gateway-queue.js";

class Storage {
  data=new Map();alarm=null;
  async get(key){return structuredClone(this.data.get(key));}
  async put(key,value){for(const [k,v] of typeof key==="string"?[[key,value]]:Object.entries(key))this.data.set(k,structuredClone(v));}
  async delete(key){this.data.delete(key);}
  async list({prefix,limit}){return new Map([...this.data].filter(([k])=>k.startsWith(prefix)).sort(([a],[b])=>a.localeCompare(b)).slice(0,limit));}
  async setAlarm(value){this.alarm=value;}
  async getAlarm(){return this.alarm;}
  async deleteAlarm(){this.alarm=null;}
}
function fixture(){
  const storage=new Storage(), writes=[],bindings=[];
  let now=1000, lose=false, bindFail=false;
  const config={now:()=>now, plan:async encoded=>encoded.split(",").map(name=>({endpoint:"/executor/"+name,body:{name},binding:{name}})),
    dispatch:async action=>{writes.push(action.body.name);if(lose){lose=false;throw Error("lost response");}return {workflow_run_id:100+writes.length};},
    bind:async(id,binding)=>{if(bindFail)throw Error("binding unavailable");bindings.push([id,binding.name]);}};
  return {storage,writes,bindings,queue:()=>new GatewayQueue(storage,config),lose:()=>{lose=true;},
    bindFail:flag=>{bindFail=flag;},advance:ms=>{now+=ms;}};
}
test("deduplicates the signed delivery and routes all independent actions in accepted FIFO order",async()=>{
  const f=fixture(), q=f.queue();
  await Promise.all([q.enqueue("A,B","a".repeat(64)),q.enqueue("A,B","a".repeat(64)),q.enqueue("C","c".repeat(64))]);
  assert.equal(f.storage.alarm,2000);
  const r=f.queue();
  for(let i=0;i<5;i++)await r.alarm();
  assert.deepEqual(f.writes,["A","B","C"]);
  assert.deepEqual(f.bindings,[["101","A"],["102","B"],["103","C"]]);
});
test("response loss leaves an inspectable ambiguous intent, never repeats the POST or drops later work",async()=>{
  const f=fixture(), q=f.queue();await q.enqueue("A,B","a".repeat(64));f.lose();
  await q.alarm();await f.queue().alarm();await f.queue().alarm();
  assert.deepEqual(f.writes,["A","B"]);
  const failures=await f.storage.list({prefix:"failed:",limit:100});
  assert.equal(failures.size,1);assert.equal([...failures.values()][0].reason,"unknown-dispatch-result");
});
test("binding retries do not dispatch twice or hold later events",async()=>{
  const f=fixture(), q=f.queue();await q.enqueue("A,B","a".repeat(64));await q.alarm();
  f.bindFail(true);await q.alarm();assert.deepEqual(f.writes,["A","B"]);
  f.bindFail(false);await q.alarm();f.advance(60000);await q.alarm();assert.deepEqual(f.bindings,[["102","B"],["101","A"]]);
});
test("durable started intent is not resent after the object restarts",async()=>{
  const f=fixture(),q=f.queue();await q.enqueue("A","a".repeat(64));
  const key=[...(await f.storage.list({prefix:"event:",limit:1})).keys()][0];
  await f.storage.put({active:{key,count:1,next:0,started:true},["action:"+key+":0"]:{endpoint:"/executor/A",body:{name:"A"},binding:{name:"A"}}});
  await f.queue().alarm();assert.deepEqual(f.writes,[]);
  assert.equal((await f.storage.list({prefix:"failed:",limit:10})).size,1);
});

test("permanent planning failure is quarantined, later work is not poisoned", async () => {
  const storage = new Storage(), writes = [];
  const q = new GatewayQueue(storage,{now:()=>1000,plan:async encoded=>{
    if(encoded==="bad")throw Error("bad contract");
    return [{endpoint:"/executor/good",body:{name:"good"},binding:null}];
  },dispatch:async action=>{writes.push(action.body.name);return {};},bind:async()=>{}});
  await q.enqueue("bad","a".repeat(64));await q.enqueue("good","b".repeat(64));
  for(let i=0;i<6;i++)await q.alarm();
  assert.deepEqual(writes,["good"]);
  assert.equal((await storage.list({prefix:"failed:",limit:10})).size,1);
});

test("fallback gateway completion gates later direct work without holding a runner",async()=>{
  const storage=new Storage(),writes=[];let status="queued";
  const q=new GatewayQueue(storage,{now:()=>1000,plan:async encoded=>[
    {endpoint:"/"+encoded,body:{name:encoded},binding:null,fallback:encoded==="legacy"}],
    dispatch:async action=>{writes.push(action.body.name);return {workflow_run_id:99};},
    bind:async()=>{},pollRun:async()=>({status,conclusion:status==="completed"?"success":null})});
  await q.enqueue("legacy","a".repeat(64));await q.enqueue("direct","b".repeat(64));
  await q.alarm();await q.alarm();assert.deepEqual(writes,["legacy"]);
  status="completed";await q.alarm();await q.alarm();assert.deepEqual(writes,["legacy","direct"]);
});

test("ingress can complete while direct API is waiting",async()=>{
  const storage=new Storage();let unblock,entered;
  const blocked=new Promise(resolve=>{unblock=resolve;});
  const ready=new Promise(resolve=>{entered=resolve;});
  const q=new GatewayQueue(storage,{now:()=>1000,plan:async()=>[{endpoint:"/actual",body:{},binding:null}],
    dispatch:async()=>{entered();await blocked;return {};},bind:async()=>{}});
  await q.enqueue("A","a".repeat(64));const alarm=q.alarm();await ready;
  await q.enqueue("B","b".repeat(64));unblock();await alarm;
  assert.equal((await storage.list({prefix:"event:",limit:10})).size,1);
});

test("revalidation refuses a stale persisted intent without replaying earlier fanout",async()=>{
  const storage=new Storage(),writes=[];
  const q=new GatewayQueue(storage,{now:()=>1000,plan:async()=>["A","B"].map(name=>({body:{name},binding:null})),
    validate:async action=>action.body.name==="A",dispatch:async action=>{writes.push(action.body.name);return {};},bind:async()=>{}});
  await q.enqueue("event","a".repeat(64));await q.alarm();await q.alarm();
  assert.deepEqual(writes,["A"]);
  assert.equal([...(await storage.list({prefix:"failed:",limit:10})).values()][0].reason,"stale-dispatch-contract");
});

// ---- capacity hold: intents wait in the Worker, not in GitHub's queue
const HOLD = Symbol.for("workflows.hold");
function gated({ place, maxHold = null } = {}) {
  const storage = new Storage(), writes = [], holds = [];
  let now = 1000;
  const q = new GatewayQueue(storage, {
    now: () => now,
    plan: async encoded => encoded.split(",").map(name => ({ endpoint: "/executor/" + name, body: { name }, binding: { name } })),
    place, onHold: async () => { holds.push(now); },
    dispatch: async action => { writes.push(action.body.name); return { workflow_run_id: 100 + writes.length }; },
    bind: async () => {},
  });
  return { q, storage, writes, holds, advance: ms => { now += ms; } };
}
test("a held dispatch is not POSTed, registers as a waiter, and keeps later events behind it", async () => {
  let open = false;
  const f = gated({ place: async action => open ? action : HOLD });
  await f.q.enqueue("A", "a".repeat(64)); await f.q.enqueue("B", "b".repeat(64));
  f.advance(2000);
  for (let i = 0; i < 3; i++) await f.q.alarm();
  assert.deepEqual(f.writes, []);
  assert.equal(f.holds.length, 1);
  assert.equal((await f.storage.get("active")).heldSince > 0, true);
});
test("wake re-checks capacity at once and releases the held dispatch in order", async () => {
  let open = false;
  const f = gated({ place: async action => open ? action : HOLD });
  await f.q.enqueue("A", "a".repeat(64)); await f.q.enqueue("B", "b".repeat(64));
  f.advance(2000); await f.q.alarm(); await f.q.alarm();
  assert.deepEqual(f.writes, []);
  assert.equal(await f.q.wake(), true);
  open = true;
  for (let i = 0; i < 6; i++) await f.q.alarm();
  assert.deepEqual(f.writes, ["A", "B"]);
  assert.equal((await f.storage.get("active")), undefined);
});
test("wake does nothing when nothing is held", async () => {
  const f = gated({ place: async action => action });
  assert.equal(await f.q.wake(), false);
  await f.q.enqueue("A", "a".repeat(64)); f.advance(2000);
  for (let i = 0; i < 3; i++) await f.q.alarm();
  assert.deepEqual(f.writes, ["A"]);
  assert.deepEqual(f.holds, []);
  assert.equal(await f.q.wake(), false);
});
test("a dispatch held past the maximum is released through the ordinary path", async () => {
  const f = gated({ place: async () => HOLD });
  await f.q.enqueue("A", "a".repeat(64)); f.advance(2000);
  await f.q.alarm(); await f.q.alarm();
  assert.deepEqual(f.writes, []);
  f.advance(10 * 60_000 + 1);
  for (let i = 0; i < 4; i++) await f.q.alarm();
  assert.deepEqual(f.writes, ["A"]);
});
test("without a gate every dispatch goes out as before", async () => {
  const f = gated({});
  await f.q.enqueue("A", "a".repeat(64)); f.advance(2000);
  for (let i = 0; i < 3; i++) await f.q.alarm();
  assert.deepEqual(f.writes, ["A"]);
});
