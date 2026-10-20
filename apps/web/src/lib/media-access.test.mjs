import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';

function client(respond) {
  const calls = [], storage = new Map();
  let now = Date.now();
  const Clock = class extends Date { static now() { return now; } };
  const media = load('media-api', (name) => {
    assert.equal(name, '@/lib/auth-client');
    return { authorizedUserFetch: async (url, init) => send(false, url, init) };
  });
  function send(admin, url, init) { calls.push({ admin, url, ...init }); return respond(JSON.parse(init.body)); }
  function load(file, require) {
    const testModule = { exports: {} };
    const code = ts.transpileModule(readFileSync(new URL(`./${file}.ts`, import.meta.url),'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
    const cache = { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: (key) => storage.delete(key) };
    vm.runInNewContext(code, { module: testModule, exports: testModule.exports, require, process: { env: {} }, Map, Date: Clock, setTimeout, AbortSignal, fetch: (url, init) => send(true, url, init), window: { localStorage: cache, sessionStorage: cache } });
    return testModule.exports;
  }
  const tasks = load('task-cache', () => media);
  return { api: media, tasks, calls, storage, advance: (ms) => { now += ms; } };
}
function response(body, seconds=300) { return Response.json({items:body.references.map((ref)=>({...ref,url:'https://storage.test/object?token=short',expires_at:new Date(Date.now()+seconds*1000).toISOString(),availability:'available'}))}); }
const ref = { id:'fixture', kind:'core' };

test('media client batches and deduplicates references within 100-item requests',async()=>{
  const {api,calls}=client(response);api.resetMediaSession('owner');
  const requests=Array.from({length:101},(_,i)=>api.requestMediaGrant({...ref,id:String(i)},'owner'));
  requests.push(api.requestMediaGrant({...ref,id:'0'},'owner'));
  assert.equal((await Promise.all(requests)).filter(Boolean).length,102);
  assert.equal(calls.length,2);
  assert.equal(JSON.parse(calls[0].body).references.length,100);
  assert.equal(JSON.parse(calls[1].body).references.length,1);
});
test('cache expiry and manual refresh obtain new grants',async()=>{
  const {api,calls,advance}=client(response);api.resetMediaSession('owner');
  await api.requestMediaGrant(ref,'owner');await api.requestMediaGrant(ref,'owner');assert.equal(calls.length,1);
  advance(300000);await api.requestMediaGrant(ref,'owner');assert.equal(calls.length,2);
  await api.requestMediaGrant(ref,'owner',false,true);assert.equal(calls.length,3);
});
test('review and renter caches stay separate but both use current-session transport',async()=>{
  const {api,calls}=client(response);api.resetMediaSession('user');
  await api.requestMediaGrant(ref,'user');await api.requestMediaGrant(ref,'user',true);
  assert.equal(calls.length,2); // review cannot reuse the renter cache
  assert.deepEqual(calls.map(c=>c.admin),[false,false]); // no shared build-token bypass
});
test('logout and account switch discard inflight and cached capabilities',async()=>{
  let release;
  const {api,calls}=client((body)=>new Promise(resolve=>{release=()=>resolve(response(body));}));
  api.resetMediaSession('A');const waiting=api.requestMediaGrant(ref,'A');
  await new Promise(resolve=>setTimeout(resolve,5));api.resetMediaSession('B');release();
  assert.equal(await waiting,null);assert.equal(await api.requestMediaGrant(ref,'A'),null);assert.equal(calls.length,1);
});
test('queued grants are cancelled when signing out before transport',async()=>{
  const {api,calls}=client(response);api.resetMediaSession('A');const waiting=api.requestMediaGrant(ref,'A');api.resetMediaSession(null);
  assert.equal(await waiting,null);await new Promise(resolve=>setTimeout(resolve,5));assert.equal(calls.length,0);
});
for (const failure of ['unavailable','transport','expired','malformed']) test(`media ${failure} fails without public fallback or automatic request loop`,async()=>{
  const {api,calls}=client((body)=>{
    if(failure==='transport')throw new Error('offline');
    if(failure==='expired')return response(body,-1);
    if(failure==='malformed')return Response.json({items:null});
    return Response.json({items:[{...ref,url:null,expires_at:null,availability:'unavailable'}]});
  });api.resetMediaSession('A');assert.equal(await api.requestMediaGrant(ref,'A'),null);
  await new Promise(resolve=>setTimeout(resolve,10));assert.equal(calls.length,1);
});
test('task persistence scrubs legacy previews and nested recommendation URLs, keeping identities and facts',()=>{
  const {tasks,storage}=client(response);tasks.synchronizeWorkspaceOwner('owner');
  const state={media:[{id:'one',preview:'https://old?token=secret'}],snapshot:{listings:[{score:91,media:[{mediaId:'two',url:'https://old?token=secret'}]}]}};
  tasks.saveTaskCache('list_property',state);
  assert.doesNotMatch([...storage.values()].join(' '),/token=secret/);
  const restored=tasks.loadTaskCache('list_property');assert.equal(restored.state.media[0].id,'one');assert.equal(restored.state.snapshot.listings[0].score,91);
  assert.match(state.media[0].preview,/token=secret/);
});
test('workspace ownership changes invalidate grants before rendering',async()=>{
  const {api,tasks,calls}=client(response);tasks.synchronizeWorkspaceOwner('A');await api.requestMediaGrant(ref,'A');
  tasks.synchronizeWorkspaceOwner('B');assert.equal(await api.requestMediaGrant(ref,'A'),null);await api.requestMediaGrant(ref,'B');
  assert.equal(calls.length,2);tasks.clearUserWorkspaceCaches();assert.equal(await api.requestMediaGrant(ref,'B'),null);
});
