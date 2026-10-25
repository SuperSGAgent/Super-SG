import assert from 'node:assert/strict';
import test from 'node:test';
import { chatFailure } from './chat-errors.ts';
test('workflow time budget is not described as a revision conflict', async () => {
 const error = await chatFailure(Response.json({detail:{code:'WORKFLOW.BUDGET_EXHAUSTED'}},{status:409}));
 assert.match(error.message,/时限/); assert.doesNotMatch(error.message,/版本|其他页面/);
});
test('revision conflict and unknown codes remain distinguishable', async () => {
 assert.match((await chatFailure(Response.json({detail:{code:'PREFERENCE.REVISION_CONFLICT'}},{status:409}))).message,/其他页面/);
 assert.match((await chatFailure(Response.json({detail:{code:'UNKNOWN'}},{status:503}))).message,/503，UNKNOWN/);
 assert.match((await chatFailure(new Response('gateway',{status:502}))).message,/502/);
});
