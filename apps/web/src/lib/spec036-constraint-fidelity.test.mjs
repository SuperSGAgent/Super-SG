import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';

function load(fetch) {
  const testModule = { exports: {} };
  const code = ts.transpileModule(readFileSync(new URL('./search-api.ts', import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  vm.runInNewContext(code, { module: testModule, exports: testModule.exports, require: (name) => name === '@/lib/auth-client' ? { authorizedUserFetch: fetch } : {} });
  return testModule.exports;
}
const plain = (value) => JSON.parse(JSON.stringify(value));
const constraint = (kind, value, strength = 'hard') => ({ kind, value, strength, label: kind });
const listing = (eligibility = 'needs_confirmation') => ({
  listing_id: 'listing-1', observation_id: 'observation-1', is_active: true, is_latest_observation: true,
  title: 'Synthetic', description: null, source_name: 'test', source_url: null, address: 'Toa Payoh', property_type: 'hdb_block',
  monthly_rent_sgd: 2500, bedrooms: 2, availability_date: null, availability_text: null, max_occupants: 3,
  bathrooms: null, floor_area_sqft: null, furnished_status: 'furnished', media: [], field_statuses: {},
  screening: { overall_hard_outcome: eligibility === 'eligible' ? 'HARD_PASS' : 'UNKNOWN', decisions: [
    { criterion_id: 'mrt', kind: eligibility === 'eligible' ? 'SOFT' : 'HARD', type: 'transit.mrt', status: 'UNSUPPORTED', explanation: 'MRT 要求待确认：尚无可验证证据。' },
  ] }, eligibility, deterministic_score: 63.25, score_version: 'm05-score-v2', match_reasons: [], missing_fields: ['transit.mrt'],
});

test('initial and paginated requests preserve location strength and raw furnishing/transit requirements', async () => {
  const requests = [];
  const api = load(async (_path, options) => {
    requests.push(JSON.parse(options.body));
    return Response.json({ listings: [listing()], total: 2, next_cursor: requests.length === 1 ? 'cursor' : null });
  });
  const constraints = [constraint('area', '大巴窑', 'soft'), constraint('school', 'NUS', 'soft'), constraint('workplace', 'Paya Lebar'), constraint('furnishing', '没有家具'), constraint('mrt', '必须靠近 MRT'), constraint('commute', '30', 'soft')];
  const session = await api.runSearch(constraints);
  await api.loadMoreSearch(session);
  for (const request of requests) {
    assert.deepEqual(request.locations, ['Paya Lebar']);
    assert.deepEqual(request.soft_locations, ['大巴窑', 'NUS']);
    assert.deepEqual(request.criteria.map((x) => [x.type, x.target, x.kind]), [['furnishing_requirement', '没有家具', 'HARD'], ['transit.mrt', '必须靠近 MRT', 'HARD'], ['commute.max_minutes', '30', 'SOFT']]);
  }
  assert.equal(requests[1].cursor, 'cursor');
  assert.equal(session.evaluations[0].status, 'incomplete');
  assert.equal(session.evaluations[0].constraintEvals[0].kind, 'mrt');
  assert.match(session.evaluations[0].constraintEvals[0].detail, /MRT 要求待确认/);
  assert.deepEqual(plain(session.listings[0].missingFields), ['transit.mrt']);
});

test('soft unknowns cannot override backend eligible status or invent a score', () => {
  const api = load(() => assert.fail('projection must not fetch'));
  const projected = api.searchSessionFromBackend({ listings: [listing('eligible')] }, [], 'general');
  assert.equal(projected.evaluations[0].status, 'viable');
  assert.equal(projected.evaluations[0].constraintEvals[0].status, 'missing');
  assert.equal(projected.listings[0].recommendationScore, 63);
});

test('old snapshot restore is historical without fetching or modifying payload; v4 is current', () => {
  const api = load(() => assert.fail('restoring must not trigger matching'));
  for (const version of ['m05-score-v1', 'm05-score-v2', 'm05-score-v3', 'm05-score-v4']) {
    const recommendation = { binding: { score_version: version, task_id: 'task', preference_revision: 1 }, search_result: { listings: [listing()] }, confirmed_matches: [], needs_confirmation: [] };
    const before = JSON.stringify(recommendation);
    const session = api.searchSessionFromRecommendation(recommendation, [], 'general');
    assert.equal(api.isHistoricalSearchSession(session), version !== 'm05-score-v4');
    assert.equal(JSON.stringify(recommendation), before);
  }
  const legacy = api.searchSessionFromBackend({ listings: [{ ...listing(), score_version: 'm05-score-v1' }] }, [], 'general');
  assert.equal(api.isHistoricalSearchSession(legacy), true);
});

test('lease is sent unchanged on initial and paginated searches', async () => {
  const requests = [];
  const api = load(async (_path, options) => {
    requests.push(JSON.parse(options.body));
    return Response.json({ listings: [listing()], total: 2, next_cursor: requests.length === 1 ? 'next' : null });
  });
  const session = await api.runSearch([constraint('lease', '一年')]);
  await api.loadMoreSearch(session);
  for (const request of requests) assert.deepEqual(request.criteria.map((x) => [x.type, x.target, x.kind]), [['lease.term', '一年', 'HARD']]);
});

test('both UI surfaces gate current badges on version and expose backend explanations', () => {
  const intake = readFileSync(new URL('../components/rental-intake.tsx', import.meta.url), 'utf8');
  const results = readFileSync(new URL('../components/listing-results.tsx', import.meta.url), 'utf8');
  for (const source of [intake, results]) {
    assert.match(source, /isHistoricalSearchSession\(searchSession\)/);
    assert.match(source, /历史推荐 · 请重新匹配/);
    assert.match(source, /!historical && searchSession.recommendation|!historical && searchSession\?\.recommendation/);
  }
  assert.match(intake, /decision.explanation/);
  assert.match(intake, /onClick=\{\(\) => sendMessage\(undefined, "请按当前需求重新匹配并推荐房源"\)\}/);
  assert.match(results, /historical=\{historical\}/);
  assert.match(results, /ConstraintEvalRow key=\{e.label\}/);
});
