// Only explicit changes to access may overwrite the server's current permission.
export function credentialSaveBody(draft) {
 const fields=['name','kind','username','url','notes','pinned','public_key'];
 const body=Object.fromEntries(fields.map(k=>[k,draft[k]]));
 const initial=draft.manual_service_ids||[];
 const links=draft.service_ids||[];
 if(!draft.id||links.length!==initial.length||links.some(id=>!initial.includes(id))){
  body.service_ids=links;
  if(draft.id)body.expected_service_ids=initial;
 }
 if(!!draft.mcp_enabled!==!!draft.mcpInitial)body.mcp_enabled=!!draft.mcp_enabled;
 if(draft.secret)body.secret=draft.secret;
 if(draft.passphraseChanged)body.passphrase=draft.passphrase;
 return body;
}
