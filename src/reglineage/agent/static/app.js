const reviewer = 'urn:li:corpuser:reglineage_probe_privacy_owner';
const params = new URLSearchParams(location.search);
const presenter = params.get('demo') === '1';
const tabOrder = ['intent', 'plan', 'execution', 'publication', 'trust'];
const sceneTitles = {intent:'Intent', plan:'Governance Plan', execution:'Protected Execution', publication:'Publication', trust:'Trust & MCP Handoff'};
const workflowLabels = ['Intent', 'Plan review', 'Protected run', 'Result review', 'Publish', 'Trust receipt'];
let sessionId = params.get('session') || localStorage.getItem('reglineage_session');
let current = null;
let activeTab = 'intent';
let handoff = null;
let status = null;
if (presenter) document.body.classList.add('presenter');

const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
const fact = (label, value, className='') => `<div class="fact"><small>${esc(label)}</small><b class="${className}">${esc(value)}</b></div>`;
const hash = value => value ? `<span class="hash"><code data-full="${esc(value)}">${esc(presenter ? `${value.slice(0,10)}…${value.slice(-6)}` : value)}</code><button class="copy" data-copy="${esc(value)}" type="button">Copy</button></span>` : '—';
const pills = values => (values || []).map(value => `<span class="pill ${esc(value)}">${esc(value)}</span>`).join('');
const empty = (title, body) => `<div class="empty-state"><span>—</span><h2>${esc(title)}</h2><p>${esc(body)}</p></div>`;

async function api(path, options={}) {
  $('#error').textContent = '';
  const response = await fetch(path, {headers:{'Content-Type':'application/json'}, ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || response.statusText);
  return data;
}
function toast(message) { const node=$('#toast'); node.textContent=message; node.classList.add('show'); setTimeout(()=>node.classList.remove('show'), 1400); }
function preserveUrl() { const url=new URL(location.href); if(sessionId) url.searchParams.set('session',sessionId); if(presenter) url.searchParams.set('demo','1'); history.replaceState({},'',url); }

function sceneFor(state, trust) {
  if (trust) return 'trust';
  if (state === 'PUBLISHED') return 'publication';
  if (['RESULT_AWAITING_REVIEW','RESULT_APPROVED'].includes(state)) return 'execution';
  if (['PLAN_AWAITING_REVIEW','PLAN_APPROVED','APPROVAL_INVALIDATED'].includes(state)) return 'plan';
  return 'intent';
}
function progressFor(s) {
  const map={PLAN_AWAITING_REVIEW:1,PLAN_APPROVED:2,RESULT_AWAITING_REVIEW:3,RESULT_APPROVED:4,PUBLISHED:5,APPROVAL_INVALIDATED:1};
  return s.trust_receipt ? 6 : (map[s.state] ?? (s.analysis_intent ? 1 : 0));
}

function render(s, focusScene=true) {
  current=s; sessionId=s.session_id; localStorage.setItem('reglineage_session',sessionId); preserveUrl();
  $('#state-badge').textContent=s.state; $('#analysis-id').textContent=s.analysis_id || s.session_id;
  const progress=progressFor(s);
  $('#workflow').innerHTML=workflowLabels.map((label,index)=>`<li class="${index<progress?'done':index===progress?'current':''}"><span>${index<progress?'✓':index+1}</span>${esc(label)}</li>`).join('');
  if (focusScene) activeTab=sceneFor(s.state,s.trust_receipt);
  renderControls(s); renderTabs(); renderStage(); renderEvidence();
  if(s.state==='PUBLISHED') loadHandoff();
}

function renderControls(s) {
  const title=$('#next-title'), controls=$('#controls');
  if (s.state==='PLAN_AWAITING_REVIEW') { title.textContent='Approve the purpose-bound plan'; controls.innerHTML=reviewFields('plan')+'<button class="primary" data-action="approve-plan">Approve plan</button>'; }
  else if (s.state==='PLAN_APPROVED') { title.textContent='Run the fixed compiler'; controls.innerHTML='<p class="muted">Metadata, context, and permissions are rechecked before execution.</p><button class="warning primary" data-action="execute">Execute restricted analysis</button>'; }
  else if (s.state==='RESULT_AWAITING_REVIEW') { title.textContent='Approve the aggregate result'; controls.innerHTML=reviewFields('aggregate result')+'<button class="primary" data-action="approve-result">Approve result</button>'; }
  else if (s.state==='RESULT_APPROVED') { title.textContent='Publish approved evidence'; controls.innerHTML=`<label for="requester">Requester</label><input id="requester" value="${esc(reviewer)}"><label for="key">Idempotency key</label><input id="key" value="reglineage-video-demo"><button class="primary" data-action="publish">Publish to DataHub</button>`; }
  else if (s.state==='PUBLISHED' && !s.trust_receipt) { title.textContent='Issue a fresh trust receipt'; controls.innerHTML='<p class="muted">A separate graph read checks schema, lineage, and integrity anchors.</p><button class="primary" data-action="verify">Verify fresh DataHub state</button>'; }
  else if (s.state==='APPROVAL_INVALIDATED') { title.textContent='Restore the disposable baseline'; controls.innerHTML='<p class="notice">Fail-closed. This approval can never become current again.</p><button class="secondary" data-action="reset">Reset governance baseline</button>'; }
  else if (s.trust_receipt) { title.textContent='Evidence is ready'; controls.innerHTML='<p class="muted">RegLineage proof is complete. External MCP verification is a separate corroborating read.</p>'; }
  else { title.textContent='Start a governed analysis'; controls.innerHTML='<p class="muted">Submit the question above to discover governed context.</p>'; }
}
function reviewFields(kind) { return `<label for="reviewer">Reviewer</label><input id="reviewer" value="${esc(reviewer)}"><label for="rationale">Rationale</label><input id="rationale" value="Reviewed the governed ${esc(kind)} and its limitations.">`; }

function renderTabs() {
  $('#scene-title').textContent=sceneTitles[activeTab];
  document.querySelectorAll('[role="tab"]').forEach(button=>button.setAttribute('aria-selected',button.dataset.tab===activeTab));
}
function renderStage() {
  if (!current) return;
  const s=current;
  if(activeTab==='intent') $('#stage').innerHTML=renderIntent(s);
  if(activeTab==='plan') $('#stage').innerHTML=renderPlan(s);
  if(activeTab==='execution') $('#stage').innerHTML=renderExecution(s);
  if(activeTab==='publication') $('#stage').innerHTML=renderPublication(s);
  if(activeTab==='trust') $('#stage').innerHTML=renderTrust(s);
  bindDynamicActions();
}
function renderIntent(s) {
  const i=s.analysis_intent;
  if(!i) return empty('Purpose before data','Submit the question to interpret intent.');
  const unsupported=(s.unsupported_dimensions||[]);
  const unsupportedCard=unsupported.length
    ? `<article class="card"><div class="card-title"><h2>EXECUTION_TEMPLATE_UNSUPPORTED</h2><span class="pill template-unsupported">capability boundary</span></div><p class="notice"><b>${esc(unsupported.join(' · '))}</b> are not in the registered compiler. Governance permission is not misrepresented as an executable template.</p><p class="muted">Supported dimensions for <code>fitness_week_2_abandonment</code>: plan difficulty, workout frequency, subscription tier, recovery trend.</p></article>`
    : `<article class="card"><div class="card-title"><h2>Why these assets?</h2><span class="pill allowed">${s.assets.length} governed inputs</span></div><p>The agent may navigate discovery, but it cannot invent URNs, alter the registered template, approve, execute, or publish.</p></article>`;
  return `<article class="hero-card"><p class="eyebrow">Interpreted without execution authority</p><h2>${esc(i.approved_purpose)}</h2><p>${esc(s.messages.at(-1)?.sanitized_text || '')}</p></article><div class="grid three">${fact('Population',i.population)}${fact('Jurisdiction',i.jurisdiction)}${fact('Output class',i.requested_output_class)}${fact('Registered template',i.candidate_template||'None')}${fact('Dimensions',i.requested_dimensions.join(' · ')||'—')}${unsupported.length?fact('Unsupported in template',unsupported.join(' · ')):'<div class="fact"><small>Intent hash</small>'+hash(i.intent_hash)+'</div>'}</div>${unsupportedCard}`;
}
function renderPlan(s) {
  if(!s.plan) {
    const unsupported=(s.unsupported_dimensions||[]);
    if(unsupported.length) {
      return `<div class="empty-state"><span>✕</span><h2>EXECUTION_TEMPLATE_UNSUPPORTED</h2><p>${esc(unsupported.join(' · '))} are not executable in this MVP. Ask the supported week-two abandonment question instead.</p></div>`;
    }
    return empty('No governed plan','A registered template and approved context are required.');
  }
  const rows=s.field_matrix.map(row=>`<tr><td class="mono">${esc(row.field.split('#').at(-1))}</td><td>${pills(row.statuses)}</td><td>${esc(row.reason_codes.join(', '))}</td><td>${esc(row.transformation||'—')}</td></tr>`).join('');
  const challenge=s.state==='PLAN_APPROVED'?'<button class="secondary" data-action="drift">Wildcard: change scratch policy</button>':'';
  return `<article class="hero-card"><div class="card-title"><div><p class="eyebrow">Purpose-bound plan</p><h2>Permitted use, minimized output</h2></div>${challenge}</div><div class="grid three">${fact('Minimum cohort',s.plan.minimum_cohort_size)}${fact('Required reviewers',s.plan.required_reviewers.join(', '))}${fact('Expires',s.plan.expires_at)}</div><p><b>Output schema:</b> ${esc(s.plan.output_schema.join(' · '))}</p><p><b>Transformations:</b> ${esc(s.plan.transformations.join(' · '))}</p><p>Plan hash ${hash(s.plan.plan_hash)}</p></article><article class="card"><div class="card-title"><h2>Field decision matrix</h2><span class="pill denied">raw output denied</span></div><div style="overflow:auto"><table><thead><tr><th>Field</th><th>Decision</th><th>Reason</th><th>Transformation</th></tr></thead><tbody>${rows}</tbody></table></div></article>`;
}
function renderExecution(s) {
  if(!s.query_preview) return empty('Waiting for plan approval','The immutable query appears only after a human approves the plan.');
  const result=s.result?`<article class="card"><div class="card-title"><h2>Deterministic finding</h2><span class="pill allowed">aggregate only</span></div><div class="grid three">${fact('Finding',s.result.finding.metric_value,'metric')}${fact('Permission exclusions',s.execution.permission_exclusion_count)}${fact('Suppressed groups',s.result.suppression_count)}</div><p><b>Recommendation:</b> ${esc(s.result.finding.recommendation)}</p><p class="muted">${esc(s.result.limitations.join(' · '))}</p><p>Attestation ${hash(s.execution.attestation_hash)}</p></article>`:'<article class="card"><p class="muted">Approved, but not executed. The button in the left rail is the only execution path.</p></article>';
  return `<article class="hero-card"><div class="card-title"><div><p class="eyebrow">Fixed compiler · read only</p><h2>Protected DuckDB execution</h2></div><span class="pill secure-only">no arbitrary SQL</span></div><p>Query hash ${hash(s.query_preview.query_hash)}</p><pre>${esc(s.query_preview.sql)}</pre></article>${result}`;
}
function renderPublication(s) {
  const p=s.publication;
  if(!p) return empty('Nothing published','Result approval is a separate human boundary before DataHub publication.');
  const r=p.receipt, links=p.datahub_links||{};
  return `<article class="hero-card"><p class="eyebrow">Read-back verified publication</p><h2>DataHub graph and Context Document</h2><div class="grid three">${fact('Created / updated',`${r.created_urns.length} / ${r.updated_urns.length}`)}${fact('Lineage edges',r.verified_lineage_edges.length)}${fact('Duplicate',r.was_duplicate)}</div><p>Document ${hash(r.document_urn)}</p><p>Read-back fingerprint ${hash(r.read_back_fingerprint)}</p><div class="link-row">${Object.entries(links).map(([name,url])=>`<a class="deep-link" href="${esc(url)}" target="_blank" rel="noopener">Open ${esc(name.replace('_',' '))} ↗</a>`).join('')}</div></article><article class="card"><h2>Published evidence</h2><p>One DataFlow, one fixed DataJob, one aggregate Dataset, four source-to-job edges, one job-to-output edge, and one approved Context Document.</p></article>`;
}
function renderTrust(s) {
  const t=s.trust_receipt;
  const receipt=t?`<article class="hero-card receipt ${t.status==='VERIFIED'?'':'failed'}"><p class="eyebrow">Application authority</p><h2 class="${t.status==='VERIFIED'?'verified':''}">${esc(t.status)} · deterministic trust receipt</h2><div class="grid three">${fact('Sensitive fields released',t.raw_sensitive_fields_released)}${fact('Lineage edges',t.verified_lineage_edges.length)}${fact('Suppressed groups',t.suppressed_group_count)}</div><p><b>Exact output:</b> ${esc(t.output_schema.join(' · '))}</p><p>Receipt hash ${hash(t.receipt_hash)}</p>${t.failure_reasons.length?`<p class="error">${esc(t.failure_reasons.join(', '))}</p>`:''}</article>`:empty('Fresh verification not run','Publication read-back is complete; issue the separate trust receipt from the left rail.');
  const lineage=(s.field_lineage&&s.field_lineage.length)?`<article class="card"><div class="card-title"><div><p class="eyebrow">Field provenance</p><h2>Column lineage (dataset→dataset CLL)</h2></div><span class="pill allowed">${s.field_lineage.length} upstreams</span></div><p class="muted">Process lineage stays Job-mediated (five edges). Field lineage is published separately because DataHub SDK column lineage requires dataset→dataset edges.</p>${s.field_lineage.map(item=>`<div class="asset-row"><b class="mono">${esc(item.upstream_dataset_urn.split(',').at(-2)||item.upstream_dataset_urn)}</b><p>${Object.entries(item.column_lineage||{}).map(([out,ups])=>`<span class="pill transformed">${esc(out)} ← ${esc((ups||[]).join(', '))}</span>`).join(' ')}</p></div>`).join('')}</article>`:'';
  const mcp=s.state==='PUBLISHED'?`<article class="card mcp-card"><div class="card-title"><div><p class="eyebrow">Independent corroboration</p><h2>External read-only MCP verifier</h2></div><span class="pill secure-only">not app-connected</span></div><p>RegLineage cannot inspect the Codex MCP connection. Copy this handoff into a separately configured read-only MCP session.</p>${handoff?`<textarea id="mcp-prompt" readonly>${esc(handoff.generated_mcp_prompt)}</textarea><button class="copy" data-copy="${esc(handoff.generated_mcp_prompt)}">Copy verification prompt</button><p>Bundle ${hash(handoff.canonical_bundle_hash)}</p>`:'<p class="muted">Preparing safe evidence handoff…</p>'}</article>`:'';
  return receipt+lineage+mcp;
}

function renderEvidence() {
  if(!current) return;
  const s=current;
  const assets=`<article class="evidence-card"><h3>DataHub assets <span class="pill">${s.assets.length}</span></h3>${s.assets.map(a=>`<div class="asset-row"><b>${esc(a.name)}</b><p class="mono">${esc(a.urn)}</p><a href="${esc(a.datahub_url)}" target="_blank" rel="noopener">Open dataset ↗</a></div>`).join('')||'<p class="muted">Discovery not run.</p>'}</article>`;
  const contexts=`<article class="evidence-card"><h3>Approved context <span class="pill allowed">${s.approved_contexts.length}</span></h3>${s.approved_contexts.map(c=>`<div class="asset-row"><b>${esc(c.title)}</b><p>${pills([c.approval_status,c.context_kind])}</p><p>Snapshot ${hash(c.snapshot_hash)}</p><a href="${esc(c.datahub_url)}" target="_blank" rel="noopener">Open document ↗</a></div>`).join('')||'<p class="muted">No approved documents.</p>'}</article>`;
  const policy=s.plan?`<article class="evidence-card"><h3>Policy decisions</h3><p>${pills(['transformed','secure-only','denied'])}</p><p>${s.field_matrix.filter(r=>r.statuses.includes('denied')).length} prohibited output · ${s.plan.minimum_cohort_size} minimum cohort</p><p>Plan ${hash(s.plan.plan_hash)}</p></article>`:'';
  const lineage=s.publication?`<article class="evidence-card"><h3>Published lineage <span class="pill allowed">5 edges</span></h3><p>4 source Datasets → fixed DataJob → aggregate Dataset</p><div class="link-row">${Object.entries(s.publication.datahub_links||{}).map(([name,url])=>`<a class="deep-link" href="${esc(url)}" target="_blank" rel="noopener">${esc(name)}</a>`).join('')}</div></article>`:'';
  const mcp=s.state==='PUBLISHED'?'<article class="evidence-card mcp-card"><h3>MCP handoff <span class="pill secure-only">external</span></h3><p>Seven read-only discovery tools corroborate document, schema, lineage, and hashes. MCP never approves, executes, or publishes.</p><button class="copy" data-scene="trust">Open handoff</button></article>':'';
  $('#evidence').innerHTML=assets+contexts+policy+lineage+mcp;
  bindDynamicActions();
}

async function loadHandoff() {
  if(handoff || !sessionId) return;
  try { handoff=await api(`/api/sessions/${encodeURIComponent(sessionId)}/mcp-handoff`); if(activeTab==='trust') renderStage(); }
  catch(error) { console.warn('MCP handoff unavailable',error); }
}
async function act(path, body) {
  try { render(await api(`/api/sessions/${encodeURIComponent(sessionId)}/${path}`,{method:'POST',body:body?JSON.stringify(body):undefined})); }
  catch(error) { $('#error').textContent=error.message; }
}
async function dispatch(action) {
  if(action==='approve-plan') return act('plan-approval',{reviewer:$('#reviewer').value,rationale:$('#rationale').value});
  if(action==='execute') return act('execute');
  if(action==='approve-result') return act('result-approval',{reviewer:$('#reviewer').value,rationale:$('#rationale').value});
  if(action==='publish') return act('publish',{requester:$('#requester').value,idempotency_key:$('#key').value});
  if(action==='verify') return act('verify');
  const mutation={target_urn:'urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage_probe_customer_profiles,PROD)',field_path:'email',confirmation:'MUTATE REGLINEAGE DEMO GOVERNANCE'};
  if(action==='drift') return act('simulate-governance-drift',mutation);
  if(action==='reset') { try { await api('/api/demo/reset-governance',{method:'POST',body:JSON.stringify(mutation)}); toast('Baseline restored. Start a fresh plan.'); } catch(error) { $('#error').textContent=error.message; } }
}
function bindDynamicActions() {
  document.querySelectorAll('[data-action]').forEach(button=>button.onclick=()=>dispatch(button.dataset.action));
  document.querySelectorAll('[data-copy]').forEach(button=>button.onclick=async()=>{ await navigator.clipboard.writeText(button.dataset.copy); toast('Copied'); });
  document.querySelectorAll('[data-scene]').forEach(button=>button.onclick=()=>selectTab(button.dataset.scene));
}
function selectTab(tab) { activeTab=tab; renderTabs(); renderStage(); $('#stage').focus({preventScroll:true}); }

$('#start').onclick=async()=>{ try { handoff=null; render(await api('/api/sessions',{method:'POST',body:JSON.stringify({question:$('#question').value})})); } catch(error) { $('#error').textContent=error.message; } };
document.querySelectorAll('[role="tab"]').forEach((button,index)=>{ button.onclick=()=>selectTab(button.dataset.tab); button.onkeydown=event=>{ if(!['ArrowLeft','ArrowRight'].includes(event.key))return; event.preventDefault(); const next=(index+(event.key==='ArrowRight'?1:-1)+tabOrder.length)%tabOrder.length; document.querySelector(`[data-tab="${tabOrder[next]}"]`).focus(); selectTab(tabOrder[next]); }; });
$('#next-scene').onclick=()=>{ if(!current)return $('#question').focus(); const target=sceneFor(current.state,current.trust_receipt); if(activeTab!==target)return selectTab(target); const control=document.querySelector('[data-action]'); if(control) control.focus(); else selectTab(tabOrder[Math.min(tabOrder.indexOf(activeTab)+1,tabOrder.length-1)]); };
document.addEventListener('click',event=>{ const button=event.target.closest('[data-copy]'); if(button&&!button.onclick){ navigator.clipboard.writeText(button.dataset.copy).then(()=>toast('Copied')); } });

api('/api/system/status').then(data=>{ status=data; const badge=$('#mode-badge'); badge.textContent=`DataHub · ${data.mode}`; if(data.mode==='live')badge.classList.add('badge-live'); }).catch(()=>$('#mode-badge').textContent='DataHub · unavailable');
if(sessionId) api(`/api/sessions/${encodeURIComponent(sessionId)}`).then(render).catch(()=>{sessionId=null;localStorage.removeItem('reglineage_session');});
else { $('#workflow').innerHTML=workflowLabels.map((label,index)=>`<li class="${index===0?'current':''}"><span>${index+1}</span>${esc(label)}</li>`).join(''); }
