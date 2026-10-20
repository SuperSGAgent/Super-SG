import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';

function load(file, require = () => ({})) {
  const testModule = { exports: {} };
  const code = ts.transpileModule(readFileSync(new URL(`./${file}.ts`, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  vm.runInNewContext(code, { module: testModule, exports: testModule.exports, require, process: { env: {} } });
  return testModule.exports;
}
const feedback = load('rental-feedback');
for (const status of ['rules', 'unparsed', 'control']) test(`${status} keeps the server warning without falsely attributing it to the model`, () => {
  const reply = '本轮 AI 解析未通过校验，已记录大巴窑。';
  assert.equal(feedback.formatRentalReply(reply, 'qwen-plus', status), reply);
});
test('valid model responses retain the model label', () => {
  assert.equal(feedback.formatRentalReply('已记录', 'qwen-plus', 'model'), '已记录\n\n— qwen-plus AI');
});
for (const status of ['model', 'rules', 'unparsed', 'control']) test(`client carries ${status} through authoritative response`, async () => {
  const payload = { reply: '确认信息', model: 'qwen-plus', profile: 'family', ready: false, constraints: [],
    preference_revision: 2, preference_state: { revision: 2 }, client_message_id: 'm-2',
    extraction_status: status, fallback_used: status !== 'model' };
  const api = load('search-api', (name) => name === '@/lib/auth-client'
    ? { authorizedUserFetch: async () => Response.json(payload) } : {});
  const response = await api.getRentalChatReply('message', 'task', 'm-2', 1);
  assert.equal(response.extractionStatus, status);
  assert.equal(response.reply, payload.reply);
});
test('component renders through shared feedback formatter and reload uses persisted reply', () => {
  const source = readFileSync(new URL('../components/rental-intake.tsx', import.meta.url), 'utf8');
  assert.match(source, /formatRentalReply\(response.reply, response.model, response.extractionStatus\)/);
  assert.match(source, /text: message.content/);
});
