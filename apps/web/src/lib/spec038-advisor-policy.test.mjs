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
const row=(id,group,price)=>({listing_id:id,observation_id:id+'-obs',is_active:true,is_latest_observation:true,title:id,source_name:'disposable',monthly_rent_sgd:price,bedrooms:null,media:[],field_statuses:{},screening:{overall_hard_outcome:'UNKNOWN',decisions:[]},eligibility:'needs_confirmation',deterministic_score:99,match_reasons:[],missing_fields:[],advisor_group:group});
function snapshot(action,rows){
 const card=r=>({listing:r,satisfied:['有依据的原因'],tradeoffs:['有依据的取舍'],unknowns:['可执行的下一步']});
 return {advisor:{policy_version:'advisor-policy-v5',action,summary:'建议'},binding:{task_id:'task',preference_revision:2,score_version:'m05-score-v4'},search_result:{listings:rows},confirmed_matches:action==='recommend'?rows.filter(r=>r.advisor_group==='primary').map(card):[],alternatives:action==='recommend'?rows.filter(r=>r.advisor_group==='alternative').map(card):[],preview:action==='preview'?rows.map(card):[],needs_confirmation:[]};
}
test('previews never acquire a main recommendation badge or invented monthly rent',()=>{
 const api=load(); const payload=snapshot('preview',[row('unknown','primary',null)]); const before=JSON.stringify(payload);
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.equal(session.listings[0].advisorGroup,'pending');
 assert.equal(session.listings[0].rentVerified,false);
 assert.equal(session.listings[0].recommendationScore,undefined);
 assert.deepEqual(Array.from(session.listings[0].recommendationReasons),['有依据的原因','有依据的取舍','可执行的下一步']);
 assert.equal(JSON.stringify(payload),before);
});
test('alternatives preserve backend order and identity independently of price',()=>{
 const api=load(); const payload=snapshot('recommend',[row('primary','primary',1500),row('alternative','alternative',500)]);
 const session=api.searchSessionFromRecommendation(payload,[],'general');
 assert.deepEqual(Array.from(session.listings,r=>r.id),['primary','alternative']);
 assert.equal(api.isHistoricalSearchSession(session),false);
 assert.equal(api.recommendationCandidates(payload).length,2);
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
