import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';
function load(){
  const m={exports:{}};
  const code=ts.transpileModule(readFileSync(new URL('./search-api.ts',import.meta.url),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  vm.runInNewContext(code,{module:m,exports:m.exports,require:()=>({authorizedUserFetch:()=>assert.fail('snapshot projection must not fetch')})});
  return m.exports;
}
test('unrelated fees or pet enquiries do not start the commute panel workflow',()=>{
 const api=load();
 assert.equal(api.hasCommuteRequirement({constraints:[{kind:'rentalMode'},{kind:'pets'}]}),false);
 assert.equal(api.hasCommuteRequirement({constraints:[{kind:'mrt'}]}),false);
 assert.equal(api.hasCommuteRequirement({constraints:[{kind:'school'}]}),true);
 assert.equal(api.hasCommuteRequirement({constraints:[{kind:'commute'}]}),true);
});
const row=(id,group,price)=>({listing_id:id,observation_id:id+'-obs',is_active:true,is_latest_observation:true,title:id,source_name:'disposable',monthly_rent_sgd:price,bedrooms:null,media:[],field_statuses:{},screening:{overall_hard_outcome:'UNKNOWN',decisions:[]},eligibility:'needs_confirmation',deterministic_score:99,match_reasons:[],missing_fields:[],advisor_group:group});
function snapshot(action,rows){
 const card=r=>({listing:r,satisfied:['有依据的原因'],tradeoffs:['有依据的取舍'],unknowns:['可执行的下一步']});
 return {advisor:{policy_version:'advisor-policy-v12',action,summary:'建议'},binding:{task_id:'task',preference_revision:2,score_version:'advisor-ordinal-v1',ranking_policy_version:'advisor-ranking-v3',expires_at:'2099-01-01T00:00:00Z'},search_result:{listings:rows},confirmed_matches:action==='recommend'?rows.filter(r=>r.advisor_group==='primary').map(card):[],alternatives:action==='recommend'?rows.filter(r=>r.advisor_group==='alternative').map(card):[],preview:action==='preview'?rows.map(card):[],needs_confirmation:[]};
}
test('model-led agent snapshots retain the existing preview evidence gate',()=>{
 const api=load(); const payload=snapshot('preview',[row('pending','pending',1500)]);
 payload.advisor.policy_version='conversation-agent-v1';
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.equal(api.isHistoricalSearchSession(session),false);
 assert.equal(session.listings[0].advisorGroup,'pending');
 assert.equal(session.listings[0].recommendationScore,undefined);
 payload.binding.context_current=false;
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
});
test('previews never acquire a main recommendation badge or invented monthly rent',()=>{
 const api=load(); const payload=snapshot('preview',[row('unknown','primary',null)]); const before=JSON.stringify(payload);
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.equal(session.listings[0].advisorGroup,'pending');
 assert.equal(session.listings[0].rentVerified,false);
 assert.equal(session.listings[0].recommendationScore,undefined);
 assert.deepEqual(Array.from(session.listings[0].recommendationReasons),['资料对照：有依据的原因','取舍：有依据的取舍','待核实：可执行的下一步']);
 assert.equal(JSON.stringify(payload),before);
});
test('alternatives preserve backend order and identity independently of price',()=>{
 const api=load(); const payload=snapshot('recommend',[row('primary','primary',1500),row('alternative','alternative',500)]);
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.deepEqual(Array.from(session.listings,r=>r.id),['primary','alternative']);
 assert.equal(api.isHistoricalSearchSession(session),false);
 assert.equal(api.recommendationCandidates(payload).length,2);
});
test('above-target lead preserves backend order without becoming a confirmed match',()=>{
 const api=load(); const payload=snapshot('recommend',[row('upgrade','alternative',1500),row('reference','primary',1300)]);
 const before=JSON.stringify(payload);
 const cards=api.recommendationCandidates(payload);
 assert.deepEqual(Array.from(cards,c=>c.listing.listing_id),['upgrade','reference']);
 assert.equal(cards[0].listing.advisor_group,'alternative');
 assert.equal(JSON.stringify(payload),before);
});
test('ask snapshot has no invented cards and older v3 snapshots stay historical',()=>{
 const api=load(); const payload=snapshot('ask',[]);
 assert.equal(api.searchSessionFromRecommendation(payload,[],'general').listings.length,0);
 payload.binding.score_version='m05-score-v3';
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
});

 test('v1 advisor snapshot remains historical even when score v4 is unchanged',()=>{
 const api=load(); const payload=snapshot('recommend',[]); payload.advisor.policy_version='advisor-policy-v1';
 const before=JSON.stringify(payload);
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
 assert.equal(JSON.stringify(payload),before);
 });

test('expired current-policy snapshots are historical without fetching or mutating',()=>{
 const api=load(); const payload=snapshot('recommend',[]); payload.binding.expires_at='2020-01-01T00:00:00Z';
 const before=JSON.stringify(payload);assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);assert.equal(JSON.stringify(payload),before);
});

test('unknown-only cards remain provisional with no verified badge or fabricated score',()=>{
 const api=load(); const pending=row('pending','pending',null); const payload=snapshot('no_suitable_candidates',[pending]);
 payload.needs_confirmation=[{listing:pending,satisfied:[],tradeoffs:[],unknowns:['独立卫生间待核实'],why_suitable:'关键证据仍待确认',next_verification:'核对独立卫生间'}];
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.equal(session.listings[0].advisorGroup,'pending');assert.equal(session.listings[0].recommendationScore,undefined);
 assert.equal(payload.confirmed_matches.length,0);assert.equal(api.recommendationCandidates(payload).length,1);
 assert.ok(session.listings[0].recommendationReasons.some(reason=>reason.includes('待核实：独立卫生间')));
});

test('a stale route context cannot remain current even with a future snapshot expiry',()=>{
 const api=load();const payload=snapshot('recommend',[]);payload.binding.context_current=false;
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
});
test('an old unbound reference route cannot masquerade as current verified route evidence',()=>{
 const api=load();const payload=snapshot('recommend',[]);payload.binding.route_evidence_revisions={listing:'route'};
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
 payload.binding.route_context_id='batch';payload.binding.route_policy_version='advisor-route-v1';
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),false);
});

test('v6 advisor snapshots are historical after explicit-preview consent policy upgrade',()=>{
 const api=load();const payload=snapshot('recommend',[]);payload.advisor.policy_version='advisor-policy-v6';
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
});

test('adviser route receipts require server-current flag, candidate binding and future expiry',()=>{
 const api=load();const payload=snapshot('preview',[row('home','pending',1300)]);
 payload.advisor.policy_version='conversation-agent-v1';
 payload.binding.route_policy_version='conversation-route-observation-v1';
 payload.binding.route_evidence_revisions={home:'receipt'};
 payload.preview[0].route_evidence_id='receipt';
 assert.equal(api.hasCurrentObservedRoutes(payload),false);
 payload.binding.context_current=true;
 assert.equal(api.hasCurrentObservedRoutes(payload),true);
 assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),false);
 payload.binding.route_evidence_revisions.home='wrong-receipt';
 assert.equal(api.hasCurrentObservedRoutes(payload),false);
 payload.binding.route_evidence_revisions.home='receipt';payload.binding.expires_at='2020-01-01T00:00:00Z';
 assert.equal(api.hasCurrentObservedRoutes(payload),false);
});

test('live backend ranking version renders current provisional cards, not a rematch loop',()=>{
 const api=load();const payload=snapshot('preview',[row('home','pending',1200)]);
 const backend=readFileSync(new URL('../../../api/src/api/domain/advisor_ranking.py',import.meta.url),'utf8');
 const version=backend.match(/RANKING_VERSION = "([^"]+)"/)[1];
 payload.advisor.policy_version='conversation-agent-v1';payload.binding.ranking_policy_version=version;
 const before=JSON.stringify(payload);
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.equal(api.isHistoricalSearchSession(session),false);
 assert.equal(session.listings[0].advisorGroup,'pending');
 assert.equal(JSON.stringify(payload),before);
});

test('obsolete or unsupported ranking snapshots remain historical under current presentation',()=>{
 const api=load();
 for(const version of ['advisor-ranking-v1','advisor-ranking-v99','',undefined]){
  const payload=snapshot('preview',[row('home','pending',1200)]);payload.binding.ranking_policy_version=version;
  const before=JSON.stringify(payload);
  assert.equal(api.isHistoricalSearchSession(api.searchSessionFromRecommendation(payload,[],'general')),true);
  assert.equal(JSON.stringify(payload),before);
 }
});
