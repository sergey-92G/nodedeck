import {strict as assert} from 'node:assert';
import {test} from 'node:test';
import {credentialSaveBody} from '../ui-prototype/src/vaultSaveBody.js';

test('unchanged permissions do not overwrite another tab, including toggled-back drafts',()=>{
 for(const enabled of [false,true]) {
  const body=credentialSaveBody({name:'renamed',mcp_enabled:enabled,mcpInitial:enabled});
  assert.equal(Object.hasOwn(body,'mcp_enabled'),false);
  assert.equal(Object.hasOwn(body,'secret'),false);
 }
});
test('explicit enable and revoke are sent as booleans',()=>{
 for(const enabled of [false,true])
  assert.equal(credentialSaveBody({mcp_enabled:enabled,mcpInitial:!enabled}).mcp_enabled,enabled);
});
test('new credentials stay private unless explicitly enabled',()=>{
 assert.equal(Object.hasOwn(credentialSaveBody({name:'new'}),'mcp_enabled'),false);
 assert.equal(credentialSaveBody({name:'new',mcp_enabled:true}).mcp_enabled,true);
});
