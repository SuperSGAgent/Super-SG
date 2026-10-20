import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import ts from "typescript";
const loaded = { exports: {} };
vm.runInNewContext(ts.transpileModule(readFileSync(new URL("./advisor-route-evidence.ts", import.meta.url), "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText, { module: loaded, exports: loaded.exports });
const { disclosedRouteEvidence } = loaded.exports;
function batch() {
 const ids = ["a", "b", "c", "d"];
 return { id:"batch",status:"completed", preference_revision:1, routes:ids.map(id=>({listing_id:id,cache_id:`cache-${id}`,expires_at:"2030-01-01T00:00:00Z"})),recommendation:{binding:{route_context_id:"batch",route_policy_version:"advisor-route-v1",preference_revision:1,expires_at:"2030-01-01T00:00:00Z",route_evidence_revisions:Object.fromEntries(ids.map(id=>[id,`cache-${id}`]))},search_result:{listings:ids.map(id=>({listing_id:id,title:id}))}}};
}
test("evidence disclosure is limited to current recommendation cards, never internal TopN",()=>{
 const value=batch();value.routes.push({listing_id:"secret-internal",cache_id:"hidden",expires_at:"2030-01-01T00:00:00Z"});
 assert.deepEqual(Array.from(disclosedRouteEvidence(value,0),x=>x.title),["a","b","c"]);
});
test("wrong cache identity and expired evidence cannot attach to a disclosed card",()=>{
 const value=batch();value.routes[0].cache_id="another-query";value.routes[1].expires_at="1970-01-01T00:00:00Z";
 assert.deepEqual(Array.from(disclosedRouteEvidence(value,1),x=>x.title),["c"]);
});
test("obsolete scenario, preference, policy or snapshot never displays current route evidence",()=>{
 for(const patch of [{context_current:false},{route_context_id:"old"},{preference_revision:0},{route_policy_version:"legacy"},{expires_at:"1970-01-01T00:00:00Z"}]) {
  const value=batch();Object.assign(value.recommendation.binding,patch);assert.equal(disclosedRouteEvidence(value,1).length,0);
 }
});
test("route results from another feedback version cannot reintroduce rejected candidates",()=>{
 const value=batch();value.feedback_revision=2;value.recommendation.binding.feedback_revision=1;
 assert.equal(disclosedRouteEvidence(value,1).length,0);
 value.recommendation.binding.feedback_revision=2;
 assert.equal(disclosedRouteEvidence(value,1).length,3);
});
